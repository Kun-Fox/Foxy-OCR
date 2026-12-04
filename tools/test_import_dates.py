"""导入后自动按页序补日期：目录不再散到「未标日期」。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_import_dates"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


w = MainWindow()
b = db.add_book("日期测试", 2023, "高三下")
p1 = db.add_page(b, 1, "a.jpg", src="a")
db.x("UPDATE pages SET date=? WHERE id=?", ("2023-01-29", p1))
db.add_page(b, 2, "b.jpg", src="b")
db.add_page(b, 3, "c.jpg", src="c")
w._import_done(3, 0, [], b)
dates = [p["date"] for p in db.pages_of(b)]
check("空白日期补成上一页", dates[1] == "2023-01-29" and dates[2] == "2023-01-29")

# 树里不应再出现「未标日期」
texts = []


def walk(it):
    for i in range(it.childCount()):
        c = it.child(i)
        texts.append(c.text(0))
        walk(c)


for i in range(w.tree.topLevelItemCount()):
    top = w.tree.topLevelItem(i)
    texts.append(top.text(0))
    walk(top)
check("目录里没有未标日期", not any("未标日期" in t for t in texts))

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
