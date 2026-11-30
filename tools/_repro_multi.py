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
p = db.pages_of(db.books()[0]["id"])[0]
w.load_page(p["id"])
app.processEvents()
orig = w.text.toPlainText()

# 1) 排齐：看中心是否一致
sel = [i for i, c in enumerate(w.chars) if not c.get("punct")][:12]
w.image.multi = set(sel)
w.align_multi()
cys = {(w.chars[i]["y0"] + w.chars[i]["y1"]) // 2 for i in sel}
print("排齐后中心一致:", len(cys) == 1, cys.pop())

# 2) 带 \r\n 的整段粘贴：走「按行重铺」分支
w.text.setPlainText(orig.replace("\n", "\r\n"))
w.apply_text_edit()
app.processEvents()
print("粘贴后字数", len(w.chars), "文字保留:", "".join(c["t"] for c in w.chars)[:10])

# 3) 无关长文：整段替换
w.text.setPlainText("测试" * 300)
w.apply_text_edit()
app.processEvents()
ys = [c["y0"] for c in w.chars]
print("整段替换后字数", len(w.chars), "y0 范围", min(ys), max(ys), "顶部框", sum(1 for y in ys if y < 50))
