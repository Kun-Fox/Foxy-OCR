"""回归：Del 删字、去表头、拖框不黏鼠标。"""
import os
import shutil
import sys
import tempfile

tmp = tempfile.mkdtemp(prefix="foxy_del_")
os.environ["FOXY_DATA"] = tmp
sys.path.insert(0, ".")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
w = MainWindow()
w.show()

# 造一页：两行，第一行是表头
lines = ["Date: 2023.1.29 Page: 周日", "一记最后的一本"]
page = {
    "image": "",
    "width": 800,
    "height": 400,
    "lines": [],
}
text = lines
y = 20
chars = []
for li, t in enumerate(text):
    x = 40
    row = []
    for i, ch in enumerate(t):
        row.append({"t": ch, "x0": x, "x1": x + 30, "y0": y, "y1": y + 40})
        x += 34
    page["lines"].append({"y0": y, "y1": y + 40, "x0": 40, "x1": x, "text": t, "chars": row})
    y += 60

book = db.add_book("测试", "2023", "高三上")
pid = db.add_page(book, 1, "", src="")
pipeline.save_layout(pid, page, engine="test", date="2023-01-29")
w.load_page(pid)
w.chars = db.load_page(pid)["chars"]
w.refresh_view(select=0)

n0 = len(w.chars)
# 1) Del 删字
w.del_key()
assert len(w.chars) == n0 - 1, (len(w.chars), n0)
assert w.chars[0]["t"] == "a" or w.chars[0]["t"] != "D", w.chars[0]
print("OK del_char", n0, "->", len(w.chars))

# 2) 后面框位置不变（相对自己）
w.undo()
assert len(w.chars) == n0
before = [(c["x0"], c["y0"]) for c in w.chars[2:]]
w.del_key()
after = [(c["x0"], c["y0"]) for c in w.chars[1:]]
assert before == after, "后面的框被挪了"
print("OK 位置不变", len(before))

# 3) 去表头
w.undo()
w.strip_header()
assert not "".join(c["t"] for c in w.chars).startswith("Date"), "表头没删干净"
assert "".join(c["t"] for c in w.chars).startswith("一记"), "正文开头不对"
print("OK strip_header", len(w.chars))

# 4) 拖框不黏鼠标
w.load_page(pid)
w.chars = db.load_page(pid)["chars"]
w.refresh_view(select=0)
w.image.set_chars(w.chars)
w.image.show()
app.processEvents()
c = w.chars[0]
pt = w.image.mapFromScene((c["x0"] + c["x1"]) // 2, (c["y0"] + c["y1"]) // 2)
QTest.mousePress(w.image.viewport(), Qt.LeftButton, Qt.NoModifier, pt)
QTest.mouseMove(w.image.viewport(), pt + QPoint(40, 30))
QTest.mouseRelease(w.image.viewport(), Qt.LeftButton, Qt.NoModifier, pt + QPoint(40, 30))
app.processEvents()
assert w.image._pressed is None, w.image._pressed
r1 = w.chars[0]["x0"]
QTest.mouseMove(w.image.viewport(), pt + QPoint(90, 60))
app.processEvents()
assert w.chars[0]["x0"] == r1, "松手后还在跟手"
print("OK 不黏鼠标")

shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS")
