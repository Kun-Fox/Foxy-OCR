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

w.set_page_lock("text", False)
w.set_page_lock("boxes", False)
assert not w.text.isReadOnly() and not w.image.boxes_locked
w.drop_box(0)
assert len(w.chars) == before - 1, "解锁后应该能删"
print("ALL PASS")
