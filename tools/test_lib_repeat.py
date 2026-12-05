"""同一页重复入库不应翻倍；「清掉本页样本」能把这一页的字图删干净。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_libdup"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


pipeline.crop_char = lambda *a, **k: True
_seq = {"n": 0}


def dh(*a, **k):
    _seq["n"] += 1
    return "ffffffffffffffff" if _seq["n"] % 2 else "0000000000000000"


pipeline.dhash = dh

w = MainWindow()
b = db.add_book("重复入库")
chars = [{"t": "一", "x0": 100, "x1": 160, "y0": 200, "y1": 260, "line": 0, "st": "fixed"},
         {"t": "一", "x0": 200, "x1": 260, "y0": 200, "y1": 260, "line": 0, "st": "fixed"}]
db.save_page(db.add_page(b, 1, "x.jpg", src="x"), lines=[], chars=chars)
w.load_page(db.pages_of(b)[0]["id"])

w._store_page_chars(all_chars=True)
first = len(db.search_chars("一"))
check("首次入库 2 张（两种写法）", first == 2)

w._store_page_chars(all_chars=True)
second = len(db.search_chars("一"))
check("再入一次不翻倍", second == first)

n = db.clear_page_chars(w.cur_page["id"])
check("清掉本页样本", n == first and len(db.search_chars("一")) == 0)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
