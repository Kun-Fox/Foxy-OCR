import os
import sys
import traceback

sys.path.insert(0, ".")
os.environ["FOXY_DATA"] = r"D:\Documents\deepseek-harness\default-workspace\Foxy-OCR\data\_repro"

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
db.set_setting("welcomed", "1")
w = MainWindow()
w.show()
book = db.books()[0]
page = db.pages_of(book["id"])[0]
w.load_page(page["id"])
app.processEvents()
print("页", page["page_no"], "字", len(w.chars))
try:
    w.redo_boxes_only()
    print("重跑框 OK")
except Exception:
    traceback.print_exc()
