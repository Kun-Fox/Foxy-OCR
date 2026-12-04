"""字库窗口：把一个字的历次截图摊开看，按字/拼音/时间排。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
)

from .. import db

try:
    from pypinyin import lazy_pinyin
except Exception:  # noqa: BLE001
    lazy_pinyin = None


def _key(ch: str, mode: str) -> str:
    if mode == "pinyin" and lazy_pinyin:
        return "".join(lazy_pinyin(ch))
    if mode == "time":
        return ""
    return ch


class LibraryDialog(QDialog):
    """双击一条跳回原页；删除只删这一张字图，不动页面上的字。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("字库")
        self.resize(880, 640)
        self.on_jump = None

        top = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("输入一个字或几个字，回车检索")
        self.order = QComboBox()
        self.order.addItems(["按字", "按拼音(A-Z)", "按时间"])
        # 默认按拼音 a-z：中文按 Unicode 排看着是乱序
        saved = db.get_setting("lib_order", "1")
        self.order.setCurrentIndex(int(saved) if saved.isdigit() else 1)
        btn_find = QPushButton("检索")
        top.addWidget(self.edit, 1)
        top.addWidget(self.order)
        top.addWidget(btn_find)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(96, 96))
        self.list.setGridSize(QSize(118, 132))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setSpacing(6)

        self.tip = QLabel("双击跳回原页；Delete 删除这张字图（不动正文）")
        self.tip.setStyleSheet("color:#8b93a3")

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.tip)

        btn_find.clicked.connect(self.reload)
        self.edit.returnPressed.connect(self.reload)
        self.order.currentIndexChanged.connect(self.reload)
        self.list.itemDoubleClicked.connect(self._jump)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.reload()

    # ---- 数据 ----
    def _mode(self) -> str:
        return {0: "char", 1: "pinyin", 2: "time"}[self.order.currentIndex()]

    def _rows(self):
        kw = self.edit.text().strip()
        rows = db.search_chars(kw) if kw else db.chars_with_phash()
        mode = self._mode()
        if mode == "time":
            rows = sorted(rows, key=lambda r: r["created_at"] or "", reverse=True)
        else:
            rows = sorted(rows, key=lambda r: (_key(r["ch"], mode), r["ch"]))
        return rows

    def reload(self) -> None:
        self.list.clear()
        db.set_setting("lib_order", str(self.order.currentIndex()))
        rows = self._rows()
        mode = self._mode()
        last_initial = None
        for r in rows:
            if mode == "pinyin" and not self.edit.text().strip():
                py = _key(r["ch"], "pinyin")
                ini = py[:1].upper() if py else "#"
                if not ini.isalpha():
                    ini = "#"
                if ini != last_initial:
                    last_initial = ini
                    head = QListWidgetItem(ini)
                    head.setFlags(Qt.NoItemFlags)
                    head.setForeground(Qt.gray)
                    head.setSizeHint(QSize(40, 24))
                    self.list.addItem(head)
            path = Path(r["crop_path"] or "")
            item = QListWidgetItem(QIcon(QPixmap(str(path))) if path.exists() else QIcon(), r["ch"])
            item.setToolTip(f"{r['ch']}  ·  {r["page_date"] or "无日期"}")
            item.setData(Qt.UserRole, (r["page_id"], r["char_idx"], r["id"]))
            self.list.addItem(item)
        self.tip.setText(f"{len(rows)} 张  ·  双击跳回原页；Delete 删除这张字图（不动正文）")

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
