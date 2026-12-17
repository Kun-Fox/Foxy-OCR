"""编辑截取：多选删框不删字、按数字切分。"""
import os
from pathlib import Path
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["FOXY_DATA"] = str(Path(__file__).resolve().parents[1] / "data" / "_test_multi")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import shutil  # noqa: E402

shutil.rmtree(os.environ["FOXY_DATA"], ignore_errors=True)

from foxy import db, pipeline  # noqa: E402
from offline_fixture import use_offline_ocr
use_offline_ocr()
from PySide6.QtWidgets import QApplication  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

ok_all = True


def check(name, cond):
    global ok_all
    print(("OK " if cond else "FAIL ") + name)
    ok_all = ok_all and bool(cond)


app = QApplication([])
b = db.add_book("t")
pid = pipeline.import_one(b, str(Path(__file__).resolve().parent / "fixtures" / "page1.png"), 1)
w = MainWindow()
w.load_page(pid)
page = db.load_page(pid)
n0 = len(page["chars"])
text0 = w.text.toPlainText().replace("\n", "")

w.act_multi.setChecked(True)
check("进入多选", w.image.multi_mode)
w.image.multi = {3, 4, 5}
n = w.drop_multi()
check("删掉 3 个框", n == 3)
check("文字也少了 3 个字", len(w.text.toPlainText().replace("\n", "")) == len(text0) - 3)
check("没有 nobox 残留", not any(c.get("st") == "nobox" for c in w.chars))
check("字数少 3", len(w.chars) == n0 - 3)

# 合成页不保证第 11 个框足够宽，分别覆盖过窄和正常切分。
from PySide6.QtWidgets import QInputDialog
QInputDialog.getInt = lambda *args: (3, True)
w.image.multi = {10}
before = len(w.chars)
w.chars[10]["x1"] = w.chars[10]["x0"] + 6
w.split_multi()
check("太窄的框不切分", len(w.chars) == before and "太窄" in w.status.text())
w.chars[10]["x1"] = w.chars[10]["x0"] + 90
w.split_multi()
check("切分后界面已同步", len(w.image.rects) == len(w.chars))
check("切分后多 2 个字", len(w.chars) == before + 2)
check("新字是 △ 且待确认", [c["t"] for c in w.chars[11:13]] == ["△", "△"]
      and all(c["st"] == "unknown" for c in w.chars[11:13]))
check("切出来的框横向依次排开", w.chars[10]["x0"] < w.chars[11]["x0"] < w.chars[12]["x0"])

print("ALL PASS" if ok_all else "FAILED")
sys.exit(0 if ok_all else 1)
