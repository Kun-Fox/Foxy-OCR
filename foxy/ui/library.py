"""字库窗口：左边按字母/单字建索引，右边看图。

为什么不是一坨网格：字库要攒到几十万张，一屏铺满只会让人找不到东西。
左边像资源管理器的索引树，点字母看该字母下的字，点字看这个字的所有写法。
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

from .. import db

try:
    from pypinyin import lazy_pinyin
except Exception:  # noqa: BLE001
    lazy_pinyin = None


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
        self._rows: list = []

        # ---- 顶部：检索 + 排序 ----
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

        # ---- 左侧索引树 ----
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["索引"])
        self.tree.setColumnWidth(0, 200)
        self.tree.setMinimumWidth(200)
        self.tree.setMaximumWidth(320)

        # ---- 右侧缩略图 ----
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
        self.tree.currentItemChanged.connect(lambda *_: self._render_list())
        self.list.itemDoubleClicked.connect(self._jump)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.reload()

    # ---- 数据 ----
    def _mode(self) -> str:
        return {0: "char", 1: "pinyin", 2: "time"}[self.order.currentIndex()]

    def _sort(self, rows):
        mode = self._mode()
        if mode == "time":
            return sorted(rows, key=lambda r: r["created_at"] or "", reverse=True)
        if mode == "pinyin":
            return sorted(rows, key=lambda r: (_pinyin(r["ch"]), r["ch"]))
        return sorted(rows, key=lambda r: r["ch"])

    def _selection(self) -> tuple[str, str]:
        it = self.tree.currentItem()
        if it is None:
            return ("all", "")
        kind, val = it.data(0, Qt.UserRole) or ("all", "")
        return (kind, val or "")

    def reload(self) -> None:
        db.set_setting("lib_order", str(self.order.currentIndex()))
        kw = self.edit.text().strip()
        self._rows = self._sort(db.search_chars(kw) if kw else db.chars_with_phash())
        self._build_tree(kw)
        self._render_list()

    def _build_tree(self, kw: str) -> None:
        self.tree.blockSignals(True)
        keep = self._selection()
        self.tree.clear()
        if kw:
            # 搜索时不建索引，直接把命中的字列出来
            root = QTreeWidgetItem([f"检索「{kw}」：{len(self._rows)} 张"])
            root.setData(0, Qt.UserRole, ("all", ""))
            self.tree.addTopLevelItem(root)
            self.tree.setCurrentItem(root)
            self.tree.blockSignals(False)
            return

        cnt: dict[str, int] = {}
        for r in self._rows:
            cnt[r["ch"]] = cnt.get(r["ch"], 0) + 1
        total = QTreeWidgetItem([f"全部（{len(self._rows)} 张 / {len(cnt)} 字）"])
        total.setData(0, Qt.UserRole, ("all", ""))
        self.tree.addTopLevelItem(total)

        by_letter: dict[str, list[tuple[str, int]]] = {}
        for ch, n in cnt.items():
            by_letter.setdefault(_initial(ch), []).append((ch, n))
        for letter in sorted(by_letter):
            items = sorted(by_letter[letter], key=lambda x: (_pinyin(x[0]), x[0]))
            ln = QTreeWidgetItem([f"{letter}　{len(items)} 字 · {sum(n for _, n in items)} 张"])
            ln.setData(0, Qt.UserRole, ("letter", letter))
            self.tree.addTopLevelItem(ln)
            for ch, n in items:
                cnode = QTreeWidgetItem([f"{ch}　{n} 张"])
                cnode.setData(0, Qt.UserRole, ("char", ch))
                ln.addChild(cnode)

        self.tree.blockSignals(False)
        # 尽量保住原来的选择
        target = None
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if (it.data(0, Qt.UserRole) or ("",)) == keep:
                target = it
                break
            for j in range(it.childCount()):
                c = it.child(j)
                if (c.data(0, Qt.UserRole) or ("",)) == keep:
                    target = c
        self.tree.setCurrentItem(target or total)
        if target:
            target.setExpanded(True)

    def _render_list(self) -> None:
        self.list.clear()
        kind, val = self._selection()
        if kind == "char":
            rows = [r for r in self._rows if r["ch"] == val]
        elif kind == "letter":
            rows = [r for r in self._rows if _initial(r["ch"]) == val]
        else:
            rows = self._rows
        for r in rows:
            path = Path(r["crop_path"] or "")
            item = QListWidgetItem(QIcon(QPixmap(str(path))) if path.exists() else QIcon(), r["ch"])
            item.setToolTip(f"{r['ch']}  ·  {r['page_date'] or '无日期'}")
            item.setData(Qt.UserRole, (r["page_id"], r["char_idx"], r["id"]))
            self.list.addItem(item)
        where = {"char": f"「{val}」", "letter": f"{val} 开头"}.get(kind, "全部")
        self.tip.setText(f"{where}：{len(rows)} 张  ·  双击跳回原页；Delete 删除这张字图（不动正文）")

    # ---- 操作 ----
    def _jump(self, item: QListWidgetItem) -> None:
        pid, idx, _ = item.data(Qt.UserRole)
        if pid and self.on_jump:
            self.accept()
            self.on_jump(pid, idx)

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if not item:
            return
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        act_jump = menu.addAction("跳回这一页")
        act_del = menu.addAction("删除这张字图")
        chosen = menu.exec(self.list.mapToGlobal(pos))
        if chosen is act_jump:
            self._jump(item)
        elif chosen is act_del:
            self._delete(item)

    def _delete(self, item: QListWidgetItem) -> None:
        if QMessageBox.question(self, "删除字图", f"从字库里删掉「{item.text()}」的这张图？\n正文不会变。") != QMessageBox.Yes:
            return
        _, _, cid = item.data(Qt.UserRole)
        db.delete_char_image(cid)
        self.reload()

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.list.selectedItems():
            self._delete(self.list.selectedItems()[0])
            return
        super().keyPressEvent(ev)
