"""「确定文本 / 确定截取框」：锁定后不能改、换页再回来还记得。"""
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ["FOXY_DATA"] = str(HERE.parent / "data" / "_test_locks")
shutil.rmtree(os.environ["FOXY_DATA"], ignore_errors=True)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(HERE.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
w = MainWindow()
book = db.add_book("锁定测试")
pid = db.add_page(book, 1, "x.png")
db.save_page(pid, chars=[{"t": "测", "x0": 10, "y0": 10, "x1": 60, "y1": 60, "line": 0, "st": "ok"}],
             lines=[{"y0": 10, "y1": 60, "x0": 10, "x1": 60}])
w.load_page(pid)

assert not w.text.isReadOnly()
w.set_page_lock("text", True)
assert w.text.isReadOnly(), "确定文本后应只读"
w.set_page_lock("boxes", True)
assert w.image.boxes_locked, "确定截取框后应锁定"

# 换页再回来，锁要还在
w.load_page(pid)
assert w.text.isReadOnly() and w.image.boxes_locked
assert w.act_lock_text.isChecked() and w.act_lock_boxes.isChecked()

# 锁定期间删框要被拦下来
before = len(w.chars)
w.drop_box(0)
assert len(w.chars) == before, "锁定后不该能删框"

w.nudge_boxes(3, 0)
w.drop_box_keep_text(0)
w.drop_char(0)
w.mark_as_figure(0)
assert w.chars[0]["x0"] == 10 and w.chars[0]["t"] == "测" and w.chars[0]["st"] == "ok"
w.set_page_lock("boxes", False)
w.drop_char(0)
assert len(w.chars) == 1
menu = w.char_menu(0)
box_menu = next(a.menu() for a in menu.actions() if a.text().startswith("改框"))
next(a for a in box_menu.actions() if "删除此框" in a.text()).trigger()
w.save_now()
assert w.chars[0]["st"] == "nobox" and w.chars[0]["t"] == "测"
assert w.chars[0]["x1"] == w.chars[0]["x0"]
w.undo()
assert w.chars[0]["x1"] == 60
w.set_page_lock("text", False)
w.set_page_lock("boxes", False)
assert not w.text.isReadOnly() and not w.image.boxes_locked
w.drop_box(0)
assert len(w.chars) == before - 1, "解锁后应该能删"
# 从菜单走到推理、独立确认、实际映射、撤销。用假模型，不联网。
from PIL import Image
from PySide6.QtWidgets import QFileDialog, QMessageBox
from foxy import chardet, pipeline
from foxy.ui.box_review import BoxReview

w.undo()
assert w.chars[0]["t"] == "测"
Image.new("RGB", (120,120)).save(pipeline.page_image_path(pid))
QFileDialog.getOpenFileName = lambda *args: ("dummy.pt", "")
QMessageBox.question = lambda *args: QMessageBox.Yes
def fail_on_warning(*args):
    raise AssertionError(args[-1])
QMessageBox.warning = fail_on_warning
chardet.detect = lambda *args, **kwargs: [[24, 22, 66, 66, .8]]
BoxReview.exec = lambda dlg: (dlg.toggle_confirmed(), BoxReview.Accepted)[1]
w.pick_char_model()
assert db.load_page(pid)["chars"][0]["x0"] == 24
assert w.text.toPlainText() == "测"
assert w.image.boxes_locked
w.confirm_main_boxes()
assert not w.image.boxes_locked
w.undo()
assert db.load_page(pid)["chars"][0]["x0"] == 10
print("ALL PASS")
