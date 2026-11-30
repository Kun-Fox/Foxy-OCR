"""冒烟测试：打开首页→入库一个字→检索→截图（真实窗口）。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402

from foxy import db, pipeline  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

SRC = r"D:\小说\日记\18\18001n.png"
OUT = Path(__file__).resolve().parent.parent / "data" / "smoke.png"

app = QApplication(sys.argv)
if not db.books():
    bid = db.add_book("第18本 高三寒假", seq=1, year=2023)
    pipeline.import_one(bid, SRC, 1, print)
else:
    bid = db.books()[0]["id"]
    if not db.pages_of(bid):
        pipeline.import_one(bid, SRC, 1, print)

w = MainWindow()
w.show()
pages = db.pages_of(bid)
w.load_page(pages[0]["id"])
idx = next((i for i, c in enumerate(w.chars) if c["t"].strip()), 0)
w.image.select(idx)
w.save_current_char()
w.lib_search.setText(w.chars[idx]["t"])
w.search_lib()
w.status.setText("已入库并检索")


def shot():
    w.grab().save(str(OUT))
    print("saved", OUT, "lib", w.lib_list.count())
    app.quit()


QTimer.singleShot(1200, shot)
app.exec()
