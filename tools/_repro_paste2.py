import os
import sys

sys.path.insert(0, ".")
os.environ["FOXY_DATA"] = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\data\_repro"

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
db.set_setting("welcomed", "1")


def run(label, new_text):
    w = MainWindow()
    w.show()
    page = db.pages_of(db.books()[0]["id"])[0]
    w.load_page(page["id"])
    app.processEvents()
    w.text.setPlainText(new_text)
    w.apply_text_edit()
    app.processEvents()
    ys = [c["y0"] for c in w.chars]
    xs = [c["x0"] for c in w.chars]
    top = sum(1 for y in ys if y < 50)
    print(f"{label}: 字数 {len(w.chars)} y0[{min(ys)},{max(ys)}] x0[{min(xs)},{max(xs)}] 顶部={top}")
    w.close()


orig = None
w0 = MainWindow()
w0.show()
p0 = db.pages_of(db.books()[0]["id"])[0]
w0.load_page(p0["id"])
orig = w0.text.toPlainText()
w0.close()

run("无关长文", "测试" * 300)
run("短替换", "短")
run("CRLF 粘贴", orig.replace("\n", "\r\n"))
run("同文加长", orig + "尾巴" * 40)
