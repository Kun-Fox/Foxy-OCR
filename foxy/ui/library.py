"""字库窗口：左边按字母/单字建索引，右边按需加载（不预加载全部图片）。

为什么不是一坨网格：字库要攒到几十万张，一屏铺满只会让人找不到东西。
左边的字数是 SQL 数出来的，不碰图片；右边只在选中某个字/字母时才取那一页的图。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSplitter, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import db, pipeline

try:
    from pypinyin import lazy_pinyin
except Exception:  # noqa: BLE001
    lazy_pinyin = None

PAGE = 120          # 一次往网格里塞多少张
LOAD_MORE = "更多"


def _pinyin(ch: str) -> str:
    if lazy_pinyin:
        try:
            return "".join(lazy_pinyin(ch))
        except Exception:  # noqa: BLE001
            return ""
    return ""


def _initial(ch: str) -> str:
    py = _pinyin(ch)
    if not py:
        return "#"
    c = py[0].upper()
    return c if "A" <= c <= "Z" else "#"


class LibraryDialog(QDialog):
    """双击一条跳回原页；Delete 只删这一张字图，不动页面上的字。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("字库")
        self.resize(980, 660)
        self.on_jump = None
        self._counts: dict[str, int] = {}
        self._offset = 0
        self._sel: tuple[str, str] = ("all", "")
        self._more = False

        top = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("输入一个字或几个字，回车检索")
        self.order = QComboBox()
        self.order.addItems(["按字", "按拼音(A-Z)", "按时间"])
        saved = db.get_setting("lib_order", "1")
        self.order.setCurrentIndex(int(saved) if saved.isdigit() else 1)
        btn_find = QPushButton("检索")
        top.addWidget(self.edit, 1)
        top.addWidget(self.order)
        top.addWidget(btn_find)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["索引"])
        self.tree.setColumnWidth(0, 200)
        self.tree.setMinimumWidth(200)
        self.tree.setMaximumWidth(320)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(96, 96))
        self.list.setGridSize(QSize(116, 130))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setSpacing(6)
        self.list.setMovement(QListWidget.Static)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("按字索引"))
        lv.addWidget(self.tree, 1)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(left)
        split.addWidget(self.list)
        split.setStretchFactor(1, 1)

        self.tip = QLabel("双击跳回原页；Delete 删除这张字图（不动正文）")
        self.tip.setStyleSheet("color:#8b93a3")

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(split, 1)
        layout.addWidget(self.tip)

        btn_find.clicked.connect(self.reload)
        self.edit.returnPressed.connect(self.reload)
        self.order.currentIndexChanged.connect(self.reload)
        self.tree.currentItemChanged.connect(lambda *_: self._select_changed())
        self.list.itemDoubleClicked.connect(self._jump)
        self.list.itemClicked.connect(lambda it: self._load_more() if it.text() == LOAD_MORE else None)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.reload()

    # ---- 索引 ----
    def reload(self) -> None:
        db.set_setting("lib_order", str(self.order.currentIndex()))
        kw = self.edit.text().strip()
        self._counts = {r["ch"]: r["n"] for r in db.char_counts()}
        self._counts.pop("△", None)
        self.pending = list(db.pending_chars())
        if kw:
            self._counts = {k: v for k, v in self._counts.items() if k in kw}
        self._build_tree(kw)
        self._select_changed()

    def _build_tree(self, kw: str) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        total = sum(self._counts.values())
        root = QTreeWidgetItem([f"全部（{total} 张 / {len(self._counts)} 字）"])
        root.setData(0, Qt.UserRole, ("all", ""))
        self.tree.addTopLevelItem(root)
        pending = QTreeWidgetItem([f"△ 待识别（{len(self.pending)} 字）"])
        pending.setData(0, Qt.UserRole, ("pending", "△"))
        self.tree.addTopLevelItem(pending)

        by_letter: dict[str, list[str]] = {}
        for ch in self._counts:
            by_letter.setdefault(_initial(ch), []).append(ch)
        for letter in sorted(by_letter):
            chars = sorted(by_letter[letter], key=lambda c: (_pinyin(c), c))
            n = sum(self._counts[c] for c in chars)
            ln = QTreeWidgetItem([f"{letter}　{len(chars)} 字 · {n} 张"])
            ln.setData(0, Qt.UserRole, ("letter", letter))
            self.tree.addTopLevelItem(ln)
            for ch in chars:
                cnode = QTreeWidgetItem([f"{ch}　{self._counts[ch]} 张"])
                cnode.setData(0, Qt.UserRole, ("char", ch))
                ln.addChild(cnode)

        self.tree.blockSignals(False)
        self.tree.setCurrentItem(pending if kw == "△" else root)

    def _select_changed(self) -> None:
        it = self.tree.currentItem()
        self._sel = tuple(it.data(0, Qt.UserRole)) if it else ("all", "")
        self._offset = 0
        # 「全部」「字母」只是索引，不进网格：没点具体某个字之前一张图都不解码。
        if self._sel[0] == "pending":
            self.list.clear()
            self._more = False
            self._render_pending()
            return
        if self._sel[0] != "char":
            self.list.clear()
            self._more = False
            self.tip.setText("左边选一个具体的字，这里显示它所有的写法")
            return
        self._render_list(reset=True)

    # ---- 列表（按页取图）----
    def _fetch(self, limit: int, offset: int):
        kind, val = self._sel
        if kind == "char":
            return db.chars_of(val, limit, offset)
        if kind == "letter":
            chars = [c for c in self._counts if _initial(c) == val]
            return db.chars_in(chars, limit, offset)
        return db.chars_page(limit, offset)

    def _render_list(self, reset: bool = False) -> None:
        if reset:
            self.list.clear()
            self._offset = 0
            self._more = False
        rows = self._fetch(PAGE, self._offset)
        if self._more and self.list.count():
            self.list.takeItem(self.list.count() - 1)   # 去掉旧的「更多」
            self._more = False
        for r in rows:
            path = Path(r["crop_path"] or "")
            item = QListWidgetItem(QIcon(QPixmap(str(path))) if path.exists() else QIcon(), r["ch"])
            item.setToolTip(f"{r['ch']}  ·  {r['page_date'] or '无日期'}")
            item.setData(Qt.UserRole, (r["page_id"], r["char_idx"], r["id"]))
            self.list.addItem(item)
        self._offset += len(rows)
        if len(rows) == PAGE:
            more = QListWidgetItem(LOAD_MORE)
            more.setToolTip("按页取图：只加载点到的部分，几十万张也不会卡")
            self.list.addItem(more)
            self._more = True
        self._update_tip()

    def _render_pending(self):
        if self._more:
            self.list.takeItem(self.list.count() - 1)
        last = None
        for pid, number, idx, c in self.pending[self._offset:self._offset + PAGE]:
            if last != pid:
                image = QPixmap(str(pipeline.page_image_path(pid)))
                last = pid
            x, y = c["x0"], c["y0"]
            w, h = c["x1"] - x, c["y1"] - y
            good = not image.isNull() and w >= 3 and h >= 3 and not c.get("yolo_missing")
            icon = QIcon(image.copy(x, y, w, h)) if good else QIcon()
            label = f"第 {number} 页" + ("" if good else " · 缺框")
            item = QListWidgetItem(icon, label)
            item.setToolTip(f"第 {number} 页 · 第 {idx+1} 字，双击回到原文")
            item.setData(Qt.UserRole, (pid, idx, None))
            self.list.addItem(item)
            self._offset += 1
        self._more = self._offset < len(self.pending)
        if self._more:
            self.list.addItem(LOAD_MORE)
        self.tip.setText(f"待识别 {len(self.pending)} 字 · 双击回原页比对，改成正确的字后自动移出")

    def _load_more(self) -> None:
        if self._more:
            if self._sel[0] == "pending":
                self._render_pending()
            else:
                self._render_list(reset=False)

    def _update_tip(self) -> None:
        kind, val = self._sel
        where = {"char": f"「{val}」", "letter": f"{val} 开头"}.get(kind, "全部")
        self.tip.setText(f"{where}：已显示 {self._offset} 张  ·  双击跳回原页；Delete 删除这张字图（不动正文）")

    # ---- 操作 ----
    def _jump(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.UserRole)
        if not data:
            return
        pid, idx, _ = data
        if pid and self.on_jump:
            self.accept()
            self.on_jump(pid, idx)

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if not item or item.text() == LOAD_MORE:
            return
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        act_jump = menu.addAction("跳回这一页")
        act_del = menu.addAction("删除这张字图") if self._sel[0] != "pending" else None
        chosen = menu.exec(self.list.mapToGlobal(pos))
        if chosen is act_jump:
            self._jump(item)
        elif act_del and chosen is act_del:
            self._delete(item)

    def _delete(self, item: QListWidgetItem) -> None:
        if self._sel[0] == "pending":
            return
        if QMessageBox.question(self, "删除字图", f"从字库里删掉「{item.text()}」的这张图？\n正文不会变。") != QMessageBox.Yes:
            return
        data = item.data(Qt.UserRole) or (None, None, None)
        db.delete_char_image(data[2])
        self.reload()

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.list.selectedItems():
            it = self.list.selectedItems()[0]
            if it.text() != LOAD_MORE:
                self._delete(it)
            return
        super().keyPressEvent(ev)
