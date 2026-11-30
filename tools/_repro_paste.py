import os
import sys

sys.path.insert(0, ".")
os.environ["FOXY_DATA"] = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\data\_repro"

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
db.set_setting("welcomed", "1")
w = MainWindow()
w.show()
page = db.pages_of(db.books()[0]["id"])[0]
w.load_page(page["id"])
app.processEvents()

old = w.text.toPlainText()
print("原字数", len(old))
# 模拟「整段粘贴替换」：把全文换成一份改过的版本（多处改动 + 长度变化）
new = old.replace("啊", "阿").replace("小说", "小説") + "\n补一句测试用的话。"
w.text.setPlainText(new)
w.apply_text_edit()
app.processEvents()

ys = [c["y0"] for c in w.chars]
xs = [c["x0"] for c in w.chars]
print("字数", len(w.chars), "y0 范围", min(ys), max(ys), "x0 范围", min(xs), max(xs))
top = sum(1 for y in ys if y < 50)
print("跑到页面顶部的框:", top)
print("文本一致:", "".join(c["t"] for c in w.chars) == new.replace("\n", ""))
