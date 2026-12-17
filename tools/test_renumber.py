"""实际点击后立即 Del，按当前位置重编，覆盖手工补框、移位、空框、锁及撤销。"""
import os
from pathlib import Path
import sys
import tempfile

os.environ["FOXY_DATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from foxy import box_layout, db, pipeline
from foxy.ui.main_window import MainWindow

app = QApplication([])
db.set_setting("welcomed", "1")
w = MainWindow()
w.show()
pid = db.add_page(db.add_book("编号测试"), 1, "page.jpg")
Image.new("RGB", (300, 360), "white").save(pipeline.page_image_path(pid))
chars = [dict(t=t, x0=x, y0=y, x1=x+36, y1=y+40, line=0, st="ok", punct=t=="，")
         for t, x, y in [("甲", 15, 50), ("，", 60, 50), ("乙", 120, 114), ("丙", 92, 46)]]
db.save_page(pid, chars=chars, lines=[], engine="YOLO")
w.load_page(pid)
w.set_box_bound(False)
w.set_page_lock("text", True)
w.text.setFocus()
QTest.qWait(120)


def click(item):
    w.image.centerOn(item)
    app.processEvents()
    pos = w.image.mapFromScene(item.rect().center())
    QTest.mouseClick(w.image.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
    app.processEvents()


click(w.image.rects[0])
assert w.image.hasFocus() and w.image.current == 0 and w.text.textCursor().selectedText() == "甲"
QTest.keyClick(app.focusWidget(), Qt.Key_Delete)
assert w.chars[0]["st"] == "nobox" and w.text.toPlainText() == "甲，乙丙"
w.on_box_created(15, 55, 55, 88)
w.save_now()
before = db.load_page(pid)
assert any(c["st"] == "notxt" for c in before["chars"])
w.pair_btn.click()
assert w.text.toPlainText() == "甲，乙丙"
assert [c["x0"] for c in w.chars if not c.get("punct")] == [15, 92, 120]
assert [r.data(5) for r in w.image.rects] == [1, None, 2, 3]
assert w.chars[0]["st"] == "ok"
w.undo()
assert db.load_page(pid)["chars"] == before["chars"]
w.redo()
assert w.chars[0]["st"] == "ok"
w.image.rects[0].setRect(160, 50, 36, 40)
w.on_box_changed(0, 160, 50, 196, 90)
w.pair_btn.click()
assert [c["x0"] for c in w.chars if not c.get("punct")] == [92, 160, 120]
w.set_page_lock("boxes", True)
assert not w.pair_btn.isEnabled()
w.set_page_lock("boxes", False)
w.orphans.append(dict(x0=208, y0=113, x1=244, y1=153, yolo_extra=True))
w.image.refresh_extras(w.orphans)
w.dirty = True
w.save_now()


def delete_extra():
    menu = app.activePopupWidget()
    if menu:
        QTest.keyClick(menu, Qt.Key_Delete)
        if menu.isVisible():
            menu.close()


QTimer.singleShot(100, delete_extra)
click(w.image.extra_items[0])
QTest.qWait(150)
assert not w.image.extra_items and w.text.toPlainText() == "甲，乙丙"
w.set_page_lock("text", False)
w.text.setFocus()
w.text.set_cursor_pos(0)
QTest.keyClick(w.text, Qt.Key_Delete)
assert w.text.toPlainText() == "，乙丙"
assert len(box_layout.boxes_of(w.chars, w.orphans)) == 3
print("ALL PASS")
