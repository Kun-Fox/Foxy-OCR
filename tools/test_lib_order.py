"""字库：默认 A-Z 拼音序；同页同字按「字形」去重（不同写法要留）。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_liborder"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.library import LibraryDialog  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


lv = LibraryDialog()
check("字库默认按拼音 A-Z", "拼音" in lv.order.currentText())
check("默认排序已持久化", db.get_setting("lib_order", "1") == str(lv.order.currentIndex()))

pipeline.crop_char = lambda *a, **k: True
_counter = {"n": 0}


def _dhash_uniq(*a, **k):
    _counter["n"] += 1
    return "ffffffffffffffff" if _counter["n"] % 2 else "0000000000000000"


pipeline.dhash = _dhash_uniq

w = MainWindow()
b = db.add_book("字库存量")
chars = []
for i, t in enumerate("一一二"):
    chars.append({"t": t, "x0": 100 + i * 70, "x1": 160 + i * 70,
                  "y0": 200, "y1": 260, "line": 0, "st": "fixed"})
db.save_page(db.add_page(b, 1, "", src="x"), lines=[], chars=chars)
pid = db.pages_of(b)[0]["id"]
w.load_page(pid)

# 每个框的 dHash 都不一样 = 三种不同写法 → 都该留
w._store_page_chars(all_chars=True)
check("同字不同写法都入库", len(db.search_chars("一")) == 2)

# 全页复用同一个 dHash = 同一写法 → 只留一张
pipeline.dhash = lambda *a, **k: "1234567890abcdef"
db2 = db.add_book("字库存量2")
chars2 = []
for i, t in enumerate("一一一"):
    chars2.append({"t": t, "x0": 100 + i * 70, "x1": 160 + i * 70,
                   "y0": 200, "y1": 260, "line": 0, "st": "fixed"})
db.save_page(db.add_page(db2, 1, "", src="x"), lines=[], chars=chars2)
w.load_page(db.pages_of(db2)[0]["id"])
w._store_page_chars(all_chars=True)
check("同一写法只存一张", len(db.search_chars("一")) == 3)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
