"""工作区真实交互。校对状态跟随切页，右键绘制和快捷键使用同一工具。"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["FOXY_DATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from foxy import db, pipeline
from foxy.ui.workspace import apply_theme
from foxy.ui.main_window import MainWindow

app = QApplication([])
apply_theme()
db.set_setting("welcomed", "1")
db.set_setting("auto_next", "1")
db.set_setting("box_char_bound", "0")
bid = db.add_book("翻页测试")
ids = []
for n in (1, 2, 3):
    pid = db.add_page(bid, n, f"{n}.jpg")
    ids.append(pid)
    Image.new("RGB", (400, 560), "white").save(pipeline.page_image_path(pid))
    db.save_page(pid, chars=[dict(t="甲", x0=30, y0=30, x1=90, y1=90, st="ok", line=0)],
                 status="done" if n == 2 else "pending", engine="YOLO")
w = MainWindow()
w.resize(1024, 700)
w.show()
w.load_page(ids[0])
QTest.qWait(120)
assert w.finish.isVisible() and not w.finish.property("complete")
w.resize(768, 700)
QTest.qWait(70)
assert w.finish.isVisible()
w.resize(1024, 700)
QTest.qWait(70)
w.finish.click()
assert w.cur_page["id"] == ids[2] and w.page_label.text() == "待校对"
assert not w.finish.property("complete") and w.finish.text() == "完成本页校对"
assert w.tree.currentItem().data(0, Qt.UserRole)[1] == ids[2]
w.step_page(-1)
assert w.page_label.text() == "已完成" and w.finish.property("complete")
assert w.finish.text() == "取消完成"
w.tree.setCurrentItem(w._find_item(w.tree.invisibleRootItem(), ("page", ids[2])))
assert not w.finish.property("complete") and w.page_number.text() == "第 3 页"
w.act_multi.trigger()
assert w.image.multi_mode
QTest.qWait(100)
view = w.image.viewport()
pos = w.image.mapFromScene(215, 160)
chosen = []


def choose_draw():
    menu = app.activePopupWidget()
    if menu:
        chosen.append(menu.actions()[0])
        QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(menu.actions()[0]).center())
        menu.close()


QTimer.singleShot(100, choose_draw)
app.sendEvent(view, QContextMenuEvent(QContextMenuEvent.Mouse, pos, view.mapToGlobal(pos)))
assert chosen == [w.act_draw] and w.image.add_mode and not w.image.multi_mode
assert w.char_menu(0).actions()[0] == w.act_draw
QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, pos)
QTest.mouseMove(view, pos + QPoint(42, 40))
QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, pos + QPoint(42, 40))
assert len(w.chars) == 2 and w.text.toPlainText() == "甲"
QTest.keyClick(view, Qt.Key_Escape)
assert not w.image.add_mode and not w.act_draw.isChecked()
w.set_page_lock("boxes", True)
assert not w.act_draw.isEnabled()
w.load_page(ids[0])
assert w.act_draw.isEnabled() and w.finish.property("complete")
w.close()
print("ALL PASS")
