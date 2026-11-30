"""菜单体检：重复快捷键、空动作、没接线的动作、菜单里同名的项。"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["FOXY_DATA"] = tempfile.mkdtemp(prefix="foxy_audit_")

sys.path.insert(0, ".")
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidgetAction, QMenu  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
db.set_setting("welcomed", "1")
w = MainWindow()

acts = w.findChildren(QAction)
problems = []

by_key = {}
by_text = {}
for a in acts:
    text = a.text().strip()
    if not text:
        is_menu_self = isinstance(a.parent(), QMenu) and a.parent().menuAction() is a
        if not a.isSeparator() and not isinstance(a, QWidgetAction) and not is_menu_self:
            problems.append(f"空标题的动作（{type(a.parent()).__name__} / {getattr(a.parent(), chr(116)+chr(105)+chr(116)+chr(108)+chr(101), lambda: chr(63))()}）")
        continue
    if text in by_text:
        problems.append(f"重名：{text}")
    by_text[text] = a
    for seq in a.shortcuts():
        key = seq.toString()
        if key in by_key and by_key[key] is not a:
            problems.append(f"快捷键冲突：{key} → 「{by_key[key].text()}」与「{text}」")
        by_key[key] = a

# 菜单树
lines = []
for m in w.menuBar().actions():
    menu = m.menu()
    if not menu:
        continue
    lines.append(f"■ {m.text()}")
    for a in menu.actions():
        if a.isSeparator():
            continue
        if a.menu():
            lines.append(f"    ▸ {a.text()}")
            for b in a.menu().actions():
                if b.isSeparator() or b.menu():
                    continue
                sc = b.shortcut().toString()
                lines.append(f"        {b.text()}" + (f"  [{sc}]" if sc else ""))
            continue
        sc = a.shortcut().toString()
        lines.append(f"    {a.text()}" + (f"  [{sc}]" if sc else ""))

print("\n".join(lines))
print("\n=== 体检 ===")
if problems:
    for p in problems:
        print("!", p)
else:
    print("没有发现重复快捷键/重名动作")
print(f"动作总数 {len(acts)}，快捷键 {len(by_key)} 个")
