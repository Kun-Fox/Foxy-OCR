"""重跑框失败保护、文字锁、未配字框、训练确认与取消。"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["FOXY_DATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from PySide6.QtWidgets import QApplication, QMessageBox
from foxy import box_layout, chardet, db, pipeline, review
from foxy.ui.main_window import MainWindow

app = QApplication([])
db.set_setting("welcomed", "1")
w = MainWindow()
pid = db.add_page(db.add_book("检测测试"), 1, "x.png")
image = pipeline.page_image_path(pid)
Image.new("RGB", (300, 400), "white").save(image)
chars = [dict(t=t, punct=t == "，", line=0, st="ok",
              x0=i*50, y0=10, x1=i*50+40, y1=50) for i, t in enumerate("甲，乙")]
db.save_page(pid, chars=chars, lines=[dict(x0=0, y0=10, x1=140, y1=50)])
w.load_page(pid)
w.set_page_lock("text", True)
model = image.with_suffix(".pt")
model.touch()
db.set_setting("char_model", str(model))
errors = []
QMessageBox.warning = lambda *args: errors.append(args[-1])
QMessageBox.question = lambda *args: QMessageBox.Yes
before = db.load_page(pid)
chardet.detect = lambda *args, **kwargs: []
w.redo_yolo()
assert len(errors) == 1 and db.load_page(pid) == before
assert not w._box_path(pid).exists()

boxes = [[10, 20, 50, 60, .95], [60, 20, 95, 60, .35], [110, 20, 155, 60, .91]]
chardet.detect = lambda *args, **kwargs: boxes
w.redo_yolo()
assert len(errors) == 1, errors
assert w.text.isReadOnly() and w.text.toPlainText() == "甲，乙"
assert box_layout.same_geometry(box_layout.boxes_of(w.chars, w.orphans), boxes)
assert sum(r.isVisible() for r in w.image.rects + w.image.extra_items) == 3
w.confirm_main_boxes()
assert w.image.boxes_locked and review.load(w._box_path(pid), image)["confirmed"]
w.confirm_main_boxes()
assert not w.image.boxes_locked and not review.load(w._box_path(pid), image)["confirmed"]
cs, extra = box_layout.place(w.chars, w.orphans, boxes[:1])
assert sum(bool(c.get("yolo_missing")) for c in cs) == 1 and not extra
assert box_layout.same_geometry(box_layout.boxes_of(cs, extra), boxes[:1])
w.undo()
assert db.load_page(pid)["chars"] == before["chars"]
# 严格顺序不受分数、标点或文本换行影响。紫框就地补字，不开校框器。
from foxy.ui.library import LibraryDialog
w.set_page_lock("text", False)
w.redo_yolo()
assert [c["x0"] for c in w.chars if not c.get("punct")] == [10, 60]
assert w.image.rects[2].data(1) == "ok"
w.resolve_extra(0, "△")
assert not w.image.extra_items and w.chars[-1]["x0"] == 110
assert w.text.toPlainText() == "甲，乙△"
d = LibraryDialog()
d.tree.setCurrentItem(d.tree.topLevelItem(1))
assert d.list.count() == 1 and not d.list.item(0).icon().isNull()
d.on_jump = w.jump_to
d._jump(d.list.item(0))
assert w.current_idx() == 3
w.text.setPlainText("甲，乙丙")
w.save_now()
assert not list(db.pending_chars())
w.image.select(2)
w.mark_status("unknown")
w.save_now()
assert len(list(db.pending_chars())) == 1
w.undo()
assert not list(db.pending_chars())
w.text.setPlainText("甲，△乙丙")
w.save_now()
assert len(list(db.pending_chars())) == 1
assert box_layout.same_geometry(box_layout.boxes_of(w.chars, w.orphans), boxes)
assert w.chars[-1].get("yolo_missing")
w.set_page_lock("text", True)
w.on_box_created(51, 20, 57, 60)
w.save_now()
assert not any(c.get("yolo_missing") for c in w.chars)
assert w.text.toPlainText() == "甲，△乙丙"
assert [c["x0"] for c in w.chars if not c.get("punct")] == [10, 51, 60, 110]
for bad, msg in (([0, 5, 20, 7, -1], "过小"), ([-1, 0, 40, 20, -1], "超出")):
    try:
        review.validate([bad], 300, 400)
    except ValueError as exc:
        assert msg in str(exc)
    else:
        raise AssertionError(bad)
print("ALL PASS")
