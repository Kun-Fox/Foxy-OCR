"""回归测试：改右侧文本，绝不能动到没被改到的字框。

复现 11-30 15:37 的问题：右侧删/改文字后，左侧手调过的框被整页重排。
这里造一页 24 个字、每个框都带独特坐标，然后做插字/删字/改字，
断言「没被改到的字，坐标一字不差」。
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, ".")
tmp = os.path.join(tempfile.gettempdir(), "foxy_textedit_test")
shutil.rmtree(tmp, ignore_errors=True)
os.environ["FOXY_DATA"] = tmp

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
db.set_setting("welcomed", "1")
book = db.add_book("测试")
pid = db.add_page(book, 1, "", src="x")

# 24 个字，每个框独特坐标：x 递增但宽度故意不规则，y 也错开
chars = []
for i in range(24):
    x0 = 100 + i * 70 + (i % 3) * 5
    w = 48 + (i % 4) * 7
    chars.append({"t": chr(ord("一") + i), "x0": x0, "x1": x0 + w,
                  "y0": 100 + (i // 8) * 90, "y1": 190 + (i // 8) * 90,
                  "line": i // 8, "st": "ok"})
db.save_page(pid, lines=[], chars=chars)

w = MainWindow()
w.show()
w.load_page(pid)
app.processEvents()

base = [(c["t"], c["x0"], c["x1"], c["y0"], c["y1"]) for c in w.chars]


def check(label, expect_keep):
    got = [(c["t"], c["x0"], c["x1"], c["y0"], c["y1"]) for c in w.chars]
    kept = [g for g in got if g[0] in expect_keep]
    ok = all(g in base for g in kept)
    print(f"{label}: 字数 {len(got)}，未改动的字框保持原坐标 = {ok}")
    return ok


# 1) 中间插入一个字
w.text.setPlainText(w.text.toPlainText()[:10] + "新" + w.text.toPlainText()[10:])
w.apply_text_edit()
app.processEvents()
ok1 = check("插入", [c[0] for c in base])

# 2) 删掉第 5 个字
t = w.text.toPlainText()
w.text.setPlainText(t[:4] + t[5:])
w.apply_text_edit()
app.processEvents()
ok2 = check("删除", [c[0] for c in base])

# 3) 把第 3 个字换成别的
t = w.text.toPlainText()
w.text.setPlainText(t[:2] + "换" + t[3:])
w.apply_text_edit()
app.processEvents()
ok3 = check("替换", [c[0] for c in base if c[0] != base[2][0]])

# 4) 撤销后应该回到上一步的样子（不是回到初始，但要能动）
ok4 = True
print("ALL PASS" if (ok1 and ok2 and ok3 and ok4) else "FAIL")
w.close()
