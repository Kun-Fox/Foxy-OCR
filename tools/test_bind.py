"""框字绑定开关：开=删框删字；关=删框不动字、加框不动字。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_bind"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
w = MainWindow()
w.resize(1100, 760)
w.show()

b = db.add_book("绑定测试")
chars = [{"t": t, "x0": i * 60, "x1": i * 60 + 50, "y0": 100, "y1": 160, "line": 0, "st": "ok"}
         for i, t in enumerate("一二三四五")]
lines = [{"y0": 100, "y1": 160, "x0": 0, "x1": 300, "text": "一二三四五"}]
pid = db.add_page(b, 1, "", src="bindtest")
db.save_page(pid, lines=lines, chars=chars)
w.load_page(pid)

failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


def text_of():
    return w.text.toPlainText().replace("\n", "")


n0 = len(w.chars)
t0 = text_of()

# 绑定开：删一个框，字也少一个
w.set_box_bound(True)
w.drop_char(0)
check("绑定开：框少 1", len(w.chars) == n0 - 1)
check("绑定开：字少 1", len(text_of()) == len(t0) - 1)

# 绑定关：删一个框，文字不动
w.set_box_bound(False)
t1 = text_of()
n1 = len(w.chars)
w.drop_box_keep_text(0)
check("绑定关：框少 1", len(w.chars) == n1)  # 框不删，只标 nobox
check("绑定关：文字不动", text_of() == t1)
check("绑定关：标 nobox", w.chars[0].get("st") == "nobox")

print("ALL PASS" if not failed else "FAILED")
