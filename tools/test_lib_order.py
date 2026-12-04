"""字库：默认 A-Z 拼音序；同页同字是否存多张由设置决定。"""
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
check("字库默认按拼音 A-Z", "拼音" in lv.order.currentText(), )
check("_mode() 是 pinyin", lv._mode() == "pinyin")

pipeline.crop_char = lambda *a, **k: True
pipeline.dhash = lambda *a, **k: "f" * 16

w = MainWindow()
b = db.add_book("字库存量")
chars = []
for i, t in enumerate("一一二"):
    chars.append({"t": t, "x0": 100 + i * 70, "x1": 160 + i * 70,
                  "y0": 200, "y1": 260, "line": 0, "st": "fixed"})
db.save_page(db.add_page(b, 1, "", src="x"), lines=[], chars=chars)
pid = db.pages_of(b)[0]["id"]
w.load_page(pid)

db.set_setting("store_all_chars", "0")
w._store_page_chars(all_chars=True)
n_dedup = len(db.search_chars("一"))
check("默认同页同字只存一张", n_dedup == 1, )

db.set_setting("store_all_chars", "1")
w._store_page_chars(all_chars=True)
n_all = len(db.search_chars("一"))
check("打开开关后同字存多张", n_all == 3, )

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
