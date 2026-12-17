"""右键菜单结构：改字 / 改框 / 标注 / 字库 四个子菜单都在，且改字不会被误当成改框。"""
import os
import shutil
from pathlib import Path
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="foxy_menu_")
os.environ["FOXY_DATA"] = TMP
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, ".")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from foxy import db, pipeline  # noqa: E402
from offline_fixture import use_offline_ocr
use_offline_ocr()

app = QApplication([])
bid = db.add_book("测试本", 0, 2023, "测试")
pid = pipeline.import_one(bid, str(Path(__file__).resolve().parent / "fixtures" / "page1.png"), 1)

from foxy.ui.main_window import MainWindow  # noqa: E402

db.set_setting("welcomed", "1")
w = MainWindow()
w.load_page(pid)

m = w.char_menu(5)
subs = {a.text(): a.menu() for a in m.actions() if a.menu()}
assert "改字（会改右边的文本）" in subs, list(subs)
assert "改框（不动文本）" in subs, list(subs)
assert "标注" in subs, list(subs)
assert "字库" in subs, list(subs)

text_items = [a.text() for a in subs["改字（会改右边的文本）"].actions()]
box_items = [a.text() for a in subs["改框（不动文本）"].actions()]
assert any("这个字是" in t for t in text_items), text_items
assert any("删除此框" in t for t in box_items), box_items
# 改字里不该出现「删除此框」，改框里不该出现「这个字是」
assert not any("删除此框" in t for t in text_items)
assert not any("这个字是" in t for t in box_items)

print("ALL PASS")
shutil.rmtree(TMP, ignore_errors=True)
