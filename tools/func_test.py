"""功能回归：标注、入库、检索、跳转、确认。用独立数据目录，不污染正式库。"""
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["FOXY_DATA"] = str(Path(__file__).resolve().parent.parent / "data" / "_test")
if Path(os.environ["FOXY_DATA"]).exists():
    shutil.rmtree(os.environ["FOXY_DATA"], ignore_errors=True)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402
from foxy import db, pipeline  # noqa: E402
from offline_fixture import use_offline_ocr
use_offline_ocr()
from foxy.ui.main_window import MainWindow  # noqa: E402

SRC = str(Path(__file__).resolve().parent / "fixtures" / "page1.png")
SRC2 = str(Path(__file__).resolve().parent / "fixtures" / "page2.png")

app = QApplication(sys.argv)
bid = db.add_book("测试本", seq=1)
if not db.pages_of(bid):
    pipeline.import_one(bid, SRC, 1, print)

w = MainWindow()
w.show()
pid = db.pages_of(bid)[0]["id"]
w.load_page(pid)

# 1. 标记无法确认
w.image.select(3)
w.mark_status("unknown")
assert w.chars[3]["t"] == "△", w.chars[3]
assert w.chars[3]["st"] == "unknown"
assert db.one("SELECT COUNT(*) c FROM char_lib WHERE ch='△'")["c"] >= 1
print("OK 标注无法确认")

# 2. 入库
w.image.select(5)
before = db.one("SELECT COUNT(*) c FROM char_lib")["c"]
w.save_current_char()
after = db.one("SELECT COUNT(*) c FROM char_lib")["c"]
assert after == before + 1, (before, after)
print("OK 入库")

# 3. 保存并重载
w.save_now()
p = db.load_page(pid)
assert p["chars"][3]["t"] == "△" and p["chars"][3]["st"] == "unknown"
print("OK 持久化")

# 4. 检索
ch = w.chars[6]["t"]
w.lib_search.setText(ch)
w.search_lib()
print("OK 检索", ch, w.lib_list.count(), "张")

# 5. 导入第二页并跳转
if len(db.pages_of(bid)) < 2:
    pipeline.import_one(bid, SRC2, 2, print)
pages = db.pages_of(bid)
pid2 = pages[1]["id"]
w.jump_to(pid2, 2)
assert w.cur_page["id"] == pid2
print("OK 跳转", w.cur_page["page_no"])

# 6. 返回
w.go_back()
assert w.cur_page["id"] == pid
print("OK 返回")

# 7. 翻页
w.step_page(1)
assert w.cur_page["id"] == pid2
print("OK 翻页")

# 8. 确认页面
w.confirm_page()
assert db.load_page(pid2)["status"] == "done"
print("OK 确认")

# 9. 文本编辑同步：改一个字
w.load_page(pid)
pos = w.cur_positions[10]
w.text.set_cursor_pos(pos)
cur = w.text.textCursor()
cur.movePosition(cur.MoveOperation.Right, cur.MoveMode.KeepAnchor)
cur.insertText("测")
w.save_now()
p = db.load_page(pid)
assert p["chars"][10]["t"] == "测" and p["chars"][10]["st"] == "fixed", p["chars"][10]
print("OK 改字", p["chars"][10])

print("ALL PASS")
