"""框黏鼠标 + 统计条：没有按键时不跟手；统计按字表算（标点不计）。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_drag"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
w = MainWindow()
w.resize(1100, 760)
w.show()

b = db.add_book("拖拽测试")
chars = []
for i, t in enumerate("一二三，四五"):
    c = {"t": t, "x0": 100 + i * 70, "x1": 160 + i * 70, "y0": 200, "y1": 260,
         "line": 0, "st": "ok"}
    if t == "，":
        c["punct"] = True
        c["x1"] = c["x0"]
    chars.append(c)
lines = [{"y0": 200, "y1": 260, "x0": 0, "x1": 600, "text": "一二三，四五"}]
pid = db.add_page(b, 1, "", src="dragtest")
db.save_page(pid, lines=lines, chars=chars)
w.load_page(pid)

failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


# 1) 统计：标点不算字
w._update_page_stats()
st = w.page_stats.text()
check("统计里没有把逗号算成字", "字 5" in st)
check("统计显示框 5", "框 5" in st)

# 2) 没按键的移动不能拖框
iv = w.image
idx = 0
r0 = iv.rects[idx].rect()
iv._pressed = (idx, QPointF(r0.center()), r0)
pos = iv.mapFromScene(r0.center() + QPoint(60, 40))
ev = QMouseEvent(QMouseEvent.Type.MouseMove, pos, iv.viewport().mapToGlobal(pos),
                 Qt.NoButton, Qt.NoButton, Qt.NoModifier)
iv.mouseMoveEvent(ev)
r1 = iv.rects[idx].rect()
check("没有按键时框不跟手", r1 == r0)
check("没有按键时清掉拖拽态", iv._pressed is None)

# 3) 删掉一个字后统计立刻变（定时器之外，手动调一次）
n_before = w.chars
w.drop_box_keep_text(0)  # 只撤框、字还在（绑定关的语义）
w._update_page_stats()
check("删框后框数-1", "框 4" in w.page_stats.text())
check("删框后字数不变", "字 5" in w.page_stats.text())

print("ALL PASS" if not failed else "FAILED")
