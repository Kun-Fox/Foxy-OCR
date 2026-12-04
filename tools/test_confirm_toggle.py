"""完成本页校对是个开关：再点一次要能退回「未完成」。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_confirm"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
db.set_setting("auto_next", "0")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
w = MainWindow()
w.resize(1100, 760)
w.show()

b = db.add_book("确认开关")
chars = [{"t": "一", "x0": 100, "x1": 160, "y0": 200, "y1": 260, "line": 0, "st": "ok"}]
lines = [{"y0": 200, "y1": 260, "x0": 0, "x1": 600, "text": "一"}]
pid = db.add_page(b, 1, "", src="confirmtest")
db.save_page(pid, lines=lines, chars=chars)
w.load_page(pid)

failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


check("初始是未完成", db.load_page(pid)["status"] != "done")
w.confirm_page()
check("确认后变成已完成", db.load_page(pid)["status"] == "done")
check("按钮文字跟着变", w.act_confirm.text().startswith("取消"))
w.confirm_page()
check("再点一次退回未完成", db.load_page(pid)["status"] != "done")
check("按钮文字变回来", w.act_confirm.text() == "完成本页校对")

# 框编辑默认就是开的，开关已隐藏
check("框编辑默认开启", w.edit_mode is True and w.image.edit_mode is True)

# 整页入库：全部字（含 fixed）都能进
from foxy import pipeline  # noqa: E402

pipeline.crop_char = lambda *a, **k: True          # 没有真图，切图这步打桩
pipeline.dhash = lambda *a, **k: "e" * 16
w.load_page(pid)
w.chars[0]["st"] = "fixed"
w._store_page_chars(all_chars=True)
check("整页入库把改过的字也存了", len(db.search_chars("一")) >= 1)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
