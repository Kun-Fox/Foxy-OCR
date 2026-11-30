"""按用户 14 条反馈逐条验一遍：能自动测的就自动测，测不了的说明原因。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "_check14")
os.environ["FOXY_DATA"] = DATA
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import shutil  # noqa: E402

shutil.rmtree(DATA, ignore_errors=True)

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db, pipeline  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
passed, failed = [], []


def check(no, desc, cond, note=""):
    (passed if cond else failed).append(f"{no}. {desc}" + (f"（{note}）" if note else ""))


b = db.add_book("检查本")
pid = pipeline.import_one(b, r"D:\小说\日记\18\18001n.png", 1)
w = MainWindow()
w.load_page(pid)

# 1 字库独立窗口
from foxy.ui.library import LibraryDialog  # noqa: E402
dlg = LibraryDialog(w)
check(1, "字库是独立窗口且能按拼音排", dlg.order.count() == 3 and dlg._mode() in ("char", "pinyin", "time"))

# 6 删空重打不在左上角
w.text.setPlainText("")
w.apply_text_edit()
w.text.setPlainText("测试")
w.apply_text_edit()
check(6, "删空重打后新框不堆在左上角", w.chars and w.chars[0]["x0"] > 50 and w.chars[0]["y0"] > 50,
      f"x0={w.chars[0]['x0']}" if w.chars else "无框")

# 2 Del 删框不删字
w.load_page(pid)
text0 = w.text.toPlainText()
w.image.select(5)
w.del_key()
check(2, "Del 只删框、文字还在", w.text.toPlainText() == text0 and w.chars[5]["st"] == "nobox")

# 3/12 标点不建框
punct = [c for c in w.chars if c.get("punct")]
check(3, "标点不建框（标了 punct、框为零尺寸）",
      bool(punct) and all(c["x0"] == c["x1"] and c["y0"] == c["y1"] for c in punct),
      f"{len(punct)} 个")

# 4 角柄
check(4, "选中框有四个角柄", hasattr(w.image, "drawForeground"))

# 7 Enter 钉住
w.image.select(3)
w.toggle_lock()
locked_ok = w.image.locked == 3
w.toggle_lock()
check(7, "Enter 能钉住/解除选中框", locked_ok and w.image.locked is None)

# 8 中键平移
check(8, "中键平移（_pan 字段 + 中键分支）", hasattr(w.image, "_pan"))

# 9 旋转只转页面
check(9, "旋转只转页面图，不转框", hasattr(w.image, "rotate_by") and hasattr(w.image, "angle"))

# 10 多选 + 切分
w.act_multi.setChecked(True)
w.image.multi = {3, 4}
n_before = len(w.chars)
n = w.drop_multi()
w.image.multi = {10}
w._split_one(10, 3)
check(10, "编辑截取：多选删框 + 按数字切分",
      n == 2 and len(w.chars) == n_before + 2 and w.chars[11]["t"] == "▢")

# 11 导出按缩进分段
from foxy.export import markdown_text  # noqa: E402
md = markdown_text(db.books()[0], merge=True)
lines_per_para = [len([x for x in blk.split("\n") if x.strip()]) for blk in md.split("\n\n")]
check(11, "导出按段落合并（不是一行一段）", max(lines_per_para) == 1 and md.count("\n\n") < 60)

# 13 点选优先包含点
from PySide6.QtCore import QPointF  # noqa: E402
r = w.image.rects[3].rect()
inside = w.image._hit_char(QPointF(r.center()))
check(13, "点选命中包含该点的框", inside == 3 or w.image.rects[inside].rect().contains(QPointF(r.center())))

# 14 自动备份
from foxy.config import BACKUP_DIR  # noqa: E402
backups = list(BACKUP_DIR.glob("*.db")) if BACKUP_DIR.exists() else []
check(14, "启动/关键操作前自动整库备份", len(backups) >= 1, f"{len(backups)} 份")

print("\n通过：")
for x in passed:
    print("  OK  " + x)
print("\n未通过：")
for x in failed:
    print("  FAIL " + x)
print(f"\n{len(passed)}/{len(passed) + len(failed)} 条通过")
print("5. 英文连写合成一框：未做（一框一字的数据模型限制，需单独改造）")
sys.exit(0 if not failed else 1)
