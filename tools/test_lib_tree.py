"""字库左侧索引：按拼音首字母分组，点字只剩这个字的样本。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_libtree"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.library import LibraryDialog, _initial  # noqa: E402

app = QApplication([])
failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


b = db.add_book("字库索引")
p = db.add_page(b, 1, "x.jpg", src="x")
for i, ch in enumerate("阿波一"):
    for k in range(2 if ch == "一" else 1):
        db.add_char_image(ch, f"/tmp/{ch}{k}.png", p, i, source="manual", phash=f"{i}{k}".ljust(16, "0")[:16])

check("首字母归组", _initial("阿") == "A" and _initial("波") == "B" and _initial("一") == "Y")

d = LibraryDialog()
letters = {it.text(0).split("　")[0]: it for it in
           (d.tree.topLevelItem(i) for i in range(d.tree.topLevelItemCount()))}
check("有 A/B/Y 三个字母节点", {"A", "B", "Y"} <= set(letters))

y = letters["Y"]
check("Y 下只有「一」", y.childCount() == 1 and y.child(0).text(0).startswith("一"))
check("「一」显示 2 张", "2 张" in y.child(0).text(0))

# 点「一」→ 右侧只剩 2 张
d.tree.setCurrentItem(y.child(0))
check("点字后只显示该字样本", d.list.count() == 2)

# 点字母 A → 不加载任何图片（只当索引）
d.tree.setCurrentItem(letters["A"])
check("点字母不加载图片", d.list.count() == 0)
check("点字母给出提示", "具体的字" in d.tip.text())

# 回到「全部」→ 也不加载
d.tree.setCurrentItem(d.tree.topLevelItem(0))
check("全部不加载图片", d.list.count() == 0)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
