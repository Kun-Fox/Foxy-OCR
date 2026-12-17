"""未标日期续页跟随前页，筛选和跨年情况下不修改元数据。"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["FOXY_DATA"] = tempfile.mkdtemp(prefix="foxy_tree_")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from foxy import db
from foxy.ui.main_window import MainWindow

app = QApplication([])
book = db.add_book("测试", year=2023, term="上学期")
ids = []
for n, date in enumerate(["2023-12-31", "", "", "2024-01-01", ""], 1):
    pid = db.add_page(book, n, "")
    db.save_page(pid, date=date, status="done" if date else "pending")
    ids.append(pid)
other = db.add_book("另一本", year=2024, term="上学期")
first = db.add_page(other, 1, "")
w = MainWindow()


def get(pid):
    return w._find_item(w.tree.invisibleRootItem(), ("page", pid))


def day(pid):
    return get(pid).parent().data(0, Qt.UserRole)


assert day(ids[1]) == ("day", "2023-12-31")
assert get(ids[1]).parent().indexOfChild(get(ids[1])) == 1
assert day(ids[2]) == day(ids[1]) and day(ids[4]) == ("day", "2024-01-01")
assert day(first)[0] == "undated"
w.toggle_only_pending(True)
assert not get(ids[0]) and day(ids[1]) == ("day", "2023-12-31")
w.tree_filter.setText("20240101")
w.reload_tree()
assert not get(ids[1]) and day(ids[4]) == ("day", "2024-01-01")
assert all(db.page(pid)["date"] == "" for pid in [ids[1], ids[2], ids[4], first])
print("ALL PASS")
