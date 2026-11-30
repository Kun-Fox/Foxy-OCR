"""造一本 N 页的书，量左栏 reload_tree / 筛选的耗时（只写临时目录，不碰用户 data）。"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "dist" / "FoxyOCR" / "data"
tmp = Path(tempfile.mkdtemp(prefix="foxy_big_"))
shutil.copytree(SRC, tmp / "data")
os.environ["FOXY_DATA"] = str(tmp / "data")
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300

app = QApplication([])
src_book = db.books()[0]
src_pages = db.pages_of(src_book["id"])
book_id = db.add_book(f"大书 {N} 页", "2023年", "测试")
for i in range(N):
    pg = db.load_page(src_pages[i % len(src_pages)]["id"])
    pid = db.add_page(book_id, i + 1, pg["image_path"])
    db.save_page(pid, lines=pg["lines"], chars=pg["chars"],
                 engine=pg["engine"], date=pg["date"])

w = MainWindow()
w.show()
t0 = time.time()
w.reload_tree()
app.processEvents()
t1 = time.time()
print(f"页数 {N}  reload_tree {int((t1 - t0) * 1000)} ms")

w.tree_filter.setText("01.29")
t0 = time.time()
w._on_filter_changed("01.29")
for _ in range(5):
    app.processEvents()
t1 = time.time()
print(f"筛选耗时 {int((t1 - t0) * 1000)} ms")

t0 = time.time()
w.load_page(db.pages_of(book_id)[N // 2]["id"])
app.processEvents()
t1 = time.time()
print(f"打开中间页耗时 {int((t1 - t0) * 1000)} ms")

w.close()
app.quit()
shutil.rmtree(tmp, ignore_errors=True)
