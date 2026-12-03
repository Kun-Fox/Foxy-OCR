"""复现：框编辑模式里点一下框，框会不会黏在鼠标上；Del 还有没有用。"""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys

sys.path.insert(0, ".")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
w = MainWindow()
w.show()
ps = db.pages_of(db.books()[0]["id"])
w.load_page(ps[0]["id"])
app.processEvents()

w.toggle_edit_mode(True)          # 进入框编辑模式
app.processEvents()
print("edit_mode", w.image.edit_mode, "drag", w.image.dragMode())

iv = w.image
iv.toggle_boxes(True)
app.processEvents()

# 选一个真实存在的框，取它在视口里的坐标
idx = next(i for i, c in enumerate(w.chars) if not c.get("punct") and c["x1"] - c["x0"] > 40)
r = iv.rects[idx].rect()
center = iv.mapFromScene(r.center())
print("hit idx", idx, "scene", r.center(), "view", center)

vp = iv.viewport()
from PySide6.QtTest import QTest  # noqa: E402

QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, center)
app.processEvents()
print("after press: _pressed", iv._pressed is not None, "_move", iv._move is not None, "_resize", iv._resize)

# 拖 30px
QTest.mouseMove(vp, center + QPoint(30, 0))
app.processEvents()
r2 = iv.rects[idx].rect()
print("after move: rect left", round(r2.left()), "pressed", iv._pressed is not None)

QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, center + QPoint(30, 0))
app.processEvents()
print("after release: _pressed", iv._pressed is not None, "rect left", round(iv.rects[idx].rect().left()))

# 松手以后只移动鼠标（不按键），框还会不会跟着跑
before = iv.rects[idx].rect().left()
QTest.mouseMove(vp, center + QPoint(120, 40))
app.processEvents()
print("hover move after release: rect left", round(iv.rects[idx].rect().left()), "变化", round(iv.rects[idx].rect().left() - before))

# Del
n0 = len([c for c in w.chars if c["t"].strip()])
iv.setFocus()
QTest.keyClick(w, Qt.Key_Delete)
app.processEvents()
print("Del 后字符数", len(w.chars), "（原", n0, "）", "st", w.chars[idx].get("st"))
