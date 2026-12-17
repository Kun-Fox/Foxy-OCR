"""独立字框校对窗口。只保存坐标，不写入正文或原库。"""
from __future__ import annotations

from PySide6.QtCore import QLockFile, Qt, QTimer
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
)

from .. import review
from .image_view import ImageView


class BoxReview(QDialog):
    def __init__(self, folder, pages, parent=None, start=0):
        super().__init__(parent)
        self.setWindowTitle("Foxy-OCR  ·  校框")
        self.resize(1160, 900)
        self.folder, self.pages = folder, pages
        self.guard = QLockFile(str(folder / ".review.lock"))
        self.guard.setStaleLockTime(0)
        if not self.guard.tryLock(0):
            raise RuntimeError("草稿目录已打开或不可写")
        self.index = -1
        self.history = []
        self.future = []
        self.changed = set()
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.view = ImageView()
        self.view.show_boxes = True
        self.view.edit_mode = True
        self.view.boxChanged.connect(self.change)
        self.view.boxCreated.connect(self.add)
        self.view.contextRequested.connect(lambda i, _: self.remove(i))
        self.picker = QComboBox()
        self.picker.addItems([f"第 {n} 页" for n, _, _ in pages])
        self.picker.activated.connect(self.select_page)
        toolbar.addWidget(self.picker)

        def button(name, slot, key=None):
            btn = QPushButton(name)
            btn.setAutoDefault(False)
            btn.clicked.connect(lambda: slot())
            toolbar.addWidget(btn)
            if key:
                QShortcut(key, self, activated=slot)
            return btn

        button("上一页", lambda: self.select_page(self.index-1), "PgUp")
        button("下一页", lambda: self.select_page(self.index+1), "PgDown")
        toolbar.addSpacing(14)
        self.draw = button("补框  A", lambda: None)
        QShortcut("A", self, activated=self.draw.toggle)
        self.draw.setCheckable(True)
        self.draw.toggled.connect(self.draw_mode)
        button("切成两框  S", self.split, "S")
        button("删框  Del", self.remove, "Del")
        button("撤销", lambda: self.undo(False), "Ctrl+Z")
        button("重做", lambda: self.undo(True), "Ctrl+Y")
        button("适应整页", self.view.fit_width, "F")
        toolbar.addStretch()
        self.confirm = button("确认本页", self.toggle_confirmed)
        self.confirm.setStyleSheet("background:#126858;color:white;padding:7px 14px;border-radius:4px")
        layout.addWidget(QLabel("滚轮缩放   ·   中键平移   ·   拖框移动，拖边缩放   ·   右键删框   ·   橙框置信度较低，绿框也需检查   ·   蓝框已手调"))
        layout.addWidget(self.view, 1)
        self.status = QLabel()
        layout.addWidget(self.status)
        self.apply_btn = None
        self.train_btn = None
        if parent is not None:
            actions = QHBoxLayout()
            actions.addStretch()
            self.train_btn = QPushButton("训练 YOLO…")
            self.train_btn.setAutoDefault(False)
            self.train_btn.clicked.connect(parent.train_boxes)
            actions.addWidget(self.train_btn)
            self.apply_btn = QPushButton("应用本页坐标到正文…")
            self.apply_btn.setAutoDefault(False)
            self.apply_btn.clicked.connect(self.accept)
            actions.addWidget(self.apply_btn)
            close = QPushButton("返回校对")
            close.setAutoDefault(False)
            close.clicked.connect(self.reject)
            actions.addWidget(close)
            layout.addLayout(actions)
        self.select_page(start)
        QTimer.singleShot(0, self.view.fit_width)

    def select_page(self, index):
        if not 0 <= index < len(self.pages) or index == self.index:
            return
        _, pid, image = self.pages[index]
        path = self.folder / f"{pid}.json"
        try:
            record = review.load(path, image)
        except Exception as e:
            if self.index == -1:
                raise
            self.picker.setCurrentIndex(self.index)
            QMessageBox.warning(self, "无法打开草稿", str(e))
            return
        self.index, self.path, self.record = index, path, record
        self.picker.setCurrentIndex(index)
        self.history.clear()
        self.future.clear()
        self.draw.setChecked(False)
        self.view.set_page(str(image), [])
        self.refresh()

    @property
    def boxes(self):
        return self.record["boxes"]

    def refresh(self, select=-1):
        locked = self.record["confirmed"]
        self.view.boxes_locked = locked
        if self.apply_btn is not None:
            self.apply_btn.setEnabled(locked)
            self.train_btn.setEnabled(locked or getattr(self.parent(), "_training", None) is not None)
        self.draw.setEnabled(not locked)
        self.confirm.setText("解锁本页" if locked else "确认本页用于训练")
        chars = [dict(x0=x, y0=y, x1=r, y1=b, t="",
                      st="fixed" if score < 0 else "unknown" if score < .55 else "ok")
                 for x, y, r, b, score in self.boxes]
        self.view.set_chars(chars)
        if 0 <= select < len(chars):
            self.view.select(select)
        label = "已确认，已锁定" if locked else "待核对"
        n = self.pages[self.index][0]
        self.picker.setItemText(self.index, f"第 {n} 页" + ("  ✓" if locked else ""))
        low = sum(0 <= b[4] < .55 for b in self.boxes)
        self.status.setText(f"第 {n} 页    |    {len(chars)} 框    ·    {low} 个低分框    |    {label}    ·    自动保存 · 已启用 YOLO 的页面返回时同步字框，不改正文")

    def persist(self, **changes):
        updated = {**self.record, **changes}
        try:
            review.save(self.path, updated)
        except OSError as exc:
            self.refresh()
            QMessageBox.critical(self, "保存失败，已还原", str(exc))
            return False
        self.changed.add(self.index)
        self.record = updated
        return True

    def commit(self, boxes, select=-1):
        if self.record["confirmed"] or boxes == self.boxes:
            return
        old = self.boxes
        if self.persist(boxes=boxes):
            self.history = self.history[-79:] + [old]
            self.future.clear()
            self.refresh(select)

    def undo(self, redo):
        src, dst = (self.future, self.history) if redo else (self.history, self.future)
        if self.record["confirmed"] or not src:
            return
        old = self.boxes
        if self.persist(boxes=src[-1]):
            src.pop()
            dst.append(old)
            self.refresh()

    def toggle_confirmed(self):
        lock = not self.record["confirmed"]
        if lock:
            try:
                review.validate(self.boxes, self.view._pic_rect.width(), self.view._pic_rect.height())
            except ValueError as e:
                QMessageBox.warning(self, "请先检查", str(e))
                return
            if QMessageBox.question(self, "确认训练标注",
                    "已逐行检查漏字、标点和连笔，允许将本页纳入训练集？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self.draw.setChecked(False)
        if self.persist(confirmed=lock):
            self.refresh()

    def draw_mode(self, on):
        self.view.add_mode = on
        self.view.viewport().setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)

    def bounded(self, x, y, r, b):
        w, h = int(self.view._pic_rect.width()), int(self.view._pic_rect.height())
        x, y = max(0, min(w-3, x)), max(0, min(h-3, y))
        return [x, y, min(w, max(x+3, r)), min(h, max(y+3, b)), -1]

    def change(self, i, x, y, r, b):
        boxes = self.boxes.copy()
        if boxes[i][:4] == [x,y,r,b]:
            return
        boxes[i] = self.bounded(x,y,r,b)
        self.commit(boxes, i)

    def add(self, x, y, r, b):
        self.draw.setChecked(False)
        self.commit(self.boxes + [self.bounded(x,y,r,b)], len(self.boxes))

    def remove(self, i=None):
        i = self.view.current if i is None else i
        if 0 <= i < len(self.boxes):
            self.commit(self.boxes[:i] + self.boxes[i+1:])

    def split(self):
        i = self.view.current
        if i < 0:
            return
        x, y, r, b, _ = self.boxes[i]
        mid = (x+r)//2
        if mid-x >= 3:
            parts = [[x,y,mid,b,-1], [mid,y,r,b,-1]]
            self.commit(self.boxes[:i] + parts + self.boxes[i+1:], i)
