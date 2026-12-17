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
w.set_page_lock("boxes", False)
menu = w.char_menu(1)
edit = next(a.menu() for a in menu.actions() if a.text() == "改框")
next(a for a in edit.actions() if "整词一框" in a.text()).trigger()
assert [c["t"] for c in w.chars] == ["abc", "甲", "乙"]
assert [w.char_at_pos(i) for i in range(5)] == [0, 0, 0, 1, 2]
assert w.text.toPlainText() == "abc甲乙" and w.text.isReadOnly()
assert w.chars[0]["x1"] == 130 and w.chars[1]["x0"] == 150
assert len(review.load(w._box_path(pid), pipeline.page_image_path(pid))["boxes"]) == 3
assert db.load_page(pid)["chars"][0]["t"] == "abc"
w.undo()
assert len(w.chars) == 5
w.redo()
w.pair_in_order()
assert len(w.chars) == 3
w.set_page_lock("text", False)
w.text.setPlainText("abcd丙乙")
w.apply_text_edit()
assert [c["t"] for c in w.chars] == ["abcd", "丙", "乙"]
w.set_page_lock("boxes", True)
w.text.setPlainText("ab丙乙")
w.apply_text_edit()
assert w.cur_positions == [0, 2, 3] and w.chars[0]["t"] == "ab"
w.text.setPlainText("ab丙乙丁")
w.apply_text_edit()
assert w.text.toPlainText() == "ab丙乙"
merged, spare = bl.merge_word(chars, [], 1, 1)
assert not spare and [c["x0"] for c in merged] == [10, 150, 210]
assert merged[0]["t"] == "abc"
from foxy.textbuild import edit_units
assert edit_units([], "甲cat dog\n乙")[0] == ["甲", "cat", " ", "dog", "乙"]
assert edit_units(chars, "abc甲丁")[0] == list("abc甲丁")
assert bl.word_span([dict(c, line=i) for i, c in enumerate(chars)], 0) is None
print("ALL PASS")
