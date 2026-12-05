"""入库上限：默认不设上限；另有按笔画递增、固定 3 张两档。"""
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
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
failed = []

_CODES = ["0f0f0f0f0f0f0f0f", "f0f0f0f0f0f0f0f0", "00ffff00ff00ff00",
          "ff0000ff00ff00ff", "3333cccc3333cccc", "cccc3333cccc3333",
          "5555aaaa5555aaaa", "aaaa5555aaaa5555", "0ff00ff00ff00ff0",
          "f00ff00ff00ff00f", "3c3cc3c33c3cc3c3", "c3c33c3cc3c33c3c"]
_counter = {"n": 0}


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


def _dhash_uniq(*a, **k):
    code = _CODES[_counter["n"] % len(_CODES)]
    _counter["n"] += 1
    return code


# 公式
db.set_setting("lib_cap_mode", "stroke")
check("stroke: 一(1画)=3", MainWindow._lib_cap("一") == 3)
check("stroke: 啊(10画)=5", MainWindow._lib_cap("啊") == 5)
check("stroke: 繁(17画)=9", MainWindow._lib_cap("繁") == 9)
db.set_setting("lib_cap_mode", "flat")
check("flat: 繁=3", MainWindow._lib_cap("繁") == 3)
db.set_setting("lib_cap_mode", "open")
check("open: 繁无上限", MainWindow._lib_cap("繁") > 1000)

pipeline.crop_char = lambda *a, **k: True
pipeline.dhash = _dhash_uniq
w = MainWindow()


def _ingest(mode: str, n_each: int = 6) -> tuple[int, int]:
    b = db.add_book(f"上限-{mode}-{_counter['n']}")
    chars = []
    for i in range(n_each):
        chars.append({"t": "了", "x0": 100 + i * 70, "x1": 160 + i * 70,
                      "y0": 200, "y1": 260, "line": 0, "st": "fixed"})
    for i in range(n_each):
        chars.append({"t": "繁", "x0": 100 + i * 70, "x1": 160 + i * 70,
                      "y0": 300, "y1": 380, "line": 1, "st": "fixed"})
    pid = db.add_page(b, 1, "", src="x")
    db.save_page(pid, lines=[], chars=chars)
    db.set_setting("lib_cap_mode", mode)
    w.load_page(pid)
    w._store_page_chars(all_chars=True)
    got = [r["ch"] for r in db.char_rows_of_page(pid)]
    return got.count("了"), got.count("繁")


n_liao, n_fan = _ingest("flat")
check(f"flat: 了 3 / 繁 3（实际 {n_liao}/{n_fan}）", (n_liao, n_fan) == (3, 3))

n_liao, n_fan = _ingest("stroke")
check(f"stroke: 了 3 / 繁 6（实际 {n_liao}/{n_fan}）", (n_liao, n_fan) == (3, 6))

n_liao, n_fan = _ingest("open")
check(f"open: 了 6 / 繁 6（实际 {n_liao}/{n_fan}）", (n_liao, n_fan) == (6, 6))

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
