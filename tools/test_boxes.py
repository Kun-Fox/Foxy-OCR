import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui import main_window as mw  # noqa: E402

app = QApplication([])
w = mw.MainWindow()
pid = db.pages_of(db.books()[0]["id"])[0]["id"]
w.load_page(pid)
n0 = len(w.chars)

mw.QInputDialog.getText = lambda *a, **k: ("喵", True)
w.on_box_created(900, 300, 1000, 420)
assert len(w.chars) == n0 + 1, len(w.chars)
idx = [i for i, c in enumerate(w.chars) if c.get("t") == "喵"][0]
print("OK add_box", idx, w.chars[idx]["line"], w.chars[idx]["st"])

# 合并要挑一对都不是标点的字：标点没有框，按新规则不参与合并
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
