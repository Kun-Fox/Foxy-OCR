"""字框编辑用例。必须用自己的数据目录：这个用例会往页里加「喵」、还会合并字框，
以前没隔离，跑一次就把示例库改花了。"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["FOXY_DATA"] = str(ROOT / "data" / "_test_boxes")
shutil.rmtree(os.environ["FOXY_DATA"], ignore_errors=True)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui import main_window as mw  # noqa: E402

app = QApplication([])
book = db.add_book("框测试")
chars = [{"t": t, "x0": 100 * i, "y0": 100, "x1": 100 * i + 90, "y1": 190,
          "line": 0, "st": "ok"} for i, t in enumerate("一二三四五六")]
pid = db.add_page(book, 1, "x.png")
db.save_page(pid, chars=chars, lines=[{"y0": 100, "y1": 190, "x0": 0, "x1": 640}])
w = mw.MainWindow()
w.load_page(pid)
n0 = len(w.chars)

mw.QInputDialog.getText = lambda *a, **k: ("喵", True)
w.on_box_created(900, 300, 1000, 420)
assert len(w.chars) == n0 + 1, len(w.chars)
idx = [i for i, c in enumerate(w.chars) if c.get("t") == "喵"][0]
print("OK add_box", idx, w.chars[idx]["line"], w.chars[idx]["st"])

pair = next(i for i in range(1, len(w.chars))
            if not w.chars[i].get("punct") and not w.chars[i - 1].get("punct"))
before = len(w.chars)
w.merge_left(pair)
assert len(w.chars) == before - 1, len(w.chars)
print("OK merge", w.chars[pair - 1]["t"][-2:])

w.drop_box(pair - 1)
assert len(w.chars) == before - 2, len(w.chars)
print("OK drop", len(w.chars))

w.swap_chars(0, 1)
print("OK swap", w.chars[0]["t"], w.chars[1]["t"], w.chars[0]["st"])

w.mark_as_figure(2)
print("OK figure", w.chars[2]["st"])
w.save_now()
p = db.load_page(pid)
print("OK persist", len(p["chars"]), p["chars"][2]["st"])
print("ALL PASS")
