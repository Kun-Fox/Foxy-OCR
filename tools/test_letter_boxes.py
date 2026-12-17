"""倾斜行尾、短行、锁定正文下的英文拆框和撤销。"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["FOXY_DATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from PySide6.QtWidgets import QApplication, QInputDialog
from foxy import box_layout as bl, db, pipeline, review
from foxy.ui.main_window import MainWindow


def box(x, y):
    return [x, y, x+38, y+52, .8]


# 前行提前结束，后一行的最右字高于本行其余字，不能误归入前行。
short = [box(i*65, 55) for i in range(4)]
tilted = [box(i*65, 122-4*i) for i in range(10)]
assert bl.group_lines(list(reversed(tilted+short))) == [short, tilted]
assert bl.group_lines([]) == []
app = QApplication([])
db.set_setting("welcomed", "1")
pid = db.add_page(db.add_book("练习册"), 1, "a.jpg")
Image.new("RGB", (360, 280), "white").save(pipeline.page_image_path(pid))
chars = [dict(t=t, line=0, st="ok", x0=x, x1=r, y0=30, y1=80)
         for t, x, r in [("a", 10, 130), ("b", 150, 201), ("c", 210, 259),
                         ("甲", 0, 0), ("乙", 0, 0)]]
for c in chars[-2:]:
    c["yolo_missing"] = True
    c["y1"] = c["y0"]
db.save_page(pid, chars=chars, engine="YOLO")
w = MainWindow()
w.load_page(pid)
w.set_page_lock("text", True)
QInputDialog.getInt = lambda *args: (args[3], True)
menu = w.char_menu(0)
edit = next(a.menu() for a in menu.actions() if a.text() == "改框")
next(a for a in edit.actions() if "按字母" in a.text()).trigger()
assert w.text.isReadOnly() and w.text.toPlainText() == "abc甲乙"
assert [c["x0"] for c in w.chars] == [10, 50, 90, 150, 210]
assert len(review.load(w._box_path(pid), pipeline.page_image_path(pid))["boxes"]) == 5
w.undo()
assert w.chars == chars
w.redo()
assert w.chars[3]["x0"] == 150
w.set_page_lock("boxes", True)
w.split_letter_box(0)
assert w.chars[0]["x1"] == 50
grouped = [dict(chars[0], t="abc", en=True)]
letters, extra = bl.split_letters(grouped, [], 0, 3)
assert not extra and [c["t"] for c in letters] == list("abc")
assert bl.build_text(letters)[0] == "abc"
print("ALL PASS")
