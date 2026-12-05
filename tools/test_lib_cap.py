"""入库上限：按笔画递增（默认）与固定 3 张。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_libcap"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.strokes import strokes_of  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


# 公式：≤5 画 = 3；之后每多 2 画 +1，不设硬顶
check("一(1画) 上限 3", MainWindow._lib_cap("一") == 3)
check("了(2画) 上限 3", MainWindow._lib_cap("了") == 3)
check("啊(10画) 上限 5", MainWindow._lib_cap("啊") == 5)
check("繁(17画) 上限 9", MainWindow._lib_cap("繁") == 9)
check("生僻字(无笔画) 退回 3", MainWindow._lib_cap("\U0002A6B2") == 3)

db.set_setting("lib_cap_mode", "flat")
check("固定模式 一律 3", MainWindow._lib_cap("繁") == 3)
db.set_setting("lib_cap_mode", "stroke")

pipeline.crop_char = lambda *a, **k: True
_counter = {"n": 0}


# 造一批「两两汉明距离 >= 16」的假 phash，否则会被判成同一写法
_CODES = ["0f0f0f0f0f0f0f0f", "f0f0f0f0f0f0f0f0", "00ffff00ff00ff00",
          "ff0000ff00ff00ff", "3333cccc3333cccc", "cccc3333cccc3333",
          "5555aaaa5555aaaa", "aaaa5555aaaa5555", "0ff00ff00ff00ff0",
          "f00ff00ff00ff00f", "3c3cc3c33c3cc3c3", "c3c33c3cc3c33c3c"]


def _dhash_uniq(*a, **k):
    code = _CODES[_counter["n"] % len(_CODES)]
    _counter["n"] += 1
    return code


pipeline.dhash = _dhash_uniq

w = MainWindow()
b = db.add_book("上限测试")
chars = []
for i in range(6):                      # 6 个「了」(2 画) → 上限 3
    chars.append({"t": "了", "x0": 100 + i * 70, "x1": 160 + i * 70,
                  "y0": 200, "y1": 260, "line": 0, "st": "fixed"})
for i in range(6):                      # 6 个「繁」(17 画) → 上限 9，全留
    chars.append({"t": "繁", "x0": 100 + i * 70, "x1": 160 + i * 70,
                  "y0": 300, "y1": 380, "line": 1, "st": "fixed"})
db.save_page(db.add_page(b, 1, "", src="x"), lines=[], chars=chars)
w.load_page(db.pages_of(b)[0]["id"])
w._store_page_chars(all_chars=True)

n_liao = len(db.search_chars("了"))
n_fan = len(db.search_chars("繁"))
check(f"「了」只留 3 张（实际 {n_liao}）", n_liao == 3)
check(f"「繁」6 张全留（实际 {n_fan}）", n_fan == 6)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
