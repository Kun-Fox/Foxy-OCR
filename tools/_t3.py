import os
import sys

sys.path.insert(0, ".")
os.environ["FOXY_DATA"] = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\data\_t3"

import shutil  # noqa: E402
from pathlib import Path  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

src = Path(r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\data\_repro")
dst = Path(r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\data\_t3")
if dst.exists():
    shutil.rmtree(dst)
shutil.copytree(src, dst)

app = QApplication([])
db.set_setting("welcomed", "1")
w = MainWindow()
w.show()
p = db.pages_of(db.books()[0]["id"])[0]
w.load_page(p["id"])
app.processEvents()

n0 = len(w.chars)
print("初始字数", n0)

# 1) 删一个字：框应保留
w.text.setPlainText(w.text.toPlainText()[:5] + w.text.toPlainText()[6:])
w.apply_text_edit()
app.processEvents()
print("删 1 字后字符数", len(w.chars), "(应不变)", "空字数", sum(1 for c in w.chars if c["t"] == ""))

# 2) Ctrl+A 删光：文字空、框还在
w.text.setPlainText("")
w.apply_text_edit()
app.processEvents()
print("清空后字符数", len(w.chars), "框数", len(w.chars))

# 3) 粘贴一段新文字：框应铺在行里，而不是堆在 (0,0)
w.text.setPlainText("第一行测试文字\n第二行也测试一下\n第三行结束")
w.apply_text_edit()
app.processEvents()
ys = [c["y0"] for c in w.chars]
print("粘贴后字数", len(w.chars), "y0", min(ys), max(ys), "顶部框", sum(1 for y in ys if y < 50))

# 4) 重跑框：分行与每行字数不变
w.load_page(p["id"])
app.processEvents()
before = [(c["line"], c["t"]) for c in w.chars]
pipeline.relayout(p["id"])
after = db.load_page(p["id"])["chars"]
same = [(c["line"], c["t"]) for c in after] == before
print("重跑框后行/字结构不变:", same)
