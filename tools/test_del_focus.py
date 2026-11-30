"""Del 的归属：焦点在右边文本框时不动框；焦点在图片区时把框去掉、字留着。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, ".")
tmp = os.path.join(tempfile.gettempdir(), "foxy_del_test")
shutil.rmtree(tmp, ignore_errors=True)
os.environ["FOXY_DATA"] = tmp

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402


def boxes(chars):
    return sum(1 for c in chars if c["x1"] - c["x0"] > 1 and not c.get("punct"))


app = QApplication([])
db.set_setting("welcomed", "1")
b = db.add_book("测试")
pid = pipeline.import_one(b, r"D:\小说\日记\18\18001n.png", 1)
w = MainWindow()
w.show()
w.load_page(pid)
app.processEvents()

n0 = len(w.chars)
b0 = boxes(w.chars)
t0 = "".join(c["t"] for c in w.chars)

w.text.setFocus()
app.processEvents()
w.del_key()
app.processEvents()
print("文本焦点：框数", b0, "->", boxes(w.chars), "字数", n0, "->", len(w.chars))
ok1 = boxes(w.chars) == b0 and len(w.chars) == n0

w.image.setFocus()
app.processEvents()
w.refresh_view(0, 3)
w.del_key()
app.processEvents()
n1, b1 = len(w.chars), boxes(w.chars)
t1 = "".join(c["t"] for c in w.chars)
print("图片焦点：框数", b0, "->", b1, "字数", n0, "->", n1)
print("文字未变:", t0 == t1, "| 被删的框标为 nobox:",
      any(c.get("st") == "nobox" for c in w.chars))
ok2 = b1 == b0 - 1 and n1 == n0 and t0 == t1

print("ALL PASS" if ok1 and ok2 else "FAIL")
w.close()
