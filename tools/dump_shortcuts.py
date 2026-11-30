"""把菜单里带快捷键的动作导成 docs/快捷键.md（保证文档和代码不脱节）。"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("FOXY_DATA", os.path.join(os.path.dirname(__file__), "..", "data", "_keys"))

sys.path.insert(0, ".")
from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
db.set_setting("welcomed", "1")
w = MainWindow()

lines = ["# 快捷键（从程序里直接导出，不会和代码脱节）", ""]
total = 0
for top in w.menuBar().actions():
    menu = top.menu()
    if not menu:
        continue
    rows = []
    for a in menu.actions():
        key = a.shortcut().toString()
        if key and a.text():
            rows.append((a.text().replace("&", ""), key))
            total += 1
        sub = a.menu()
        if sub:
            for b in sub.actions():
                k2 = b.shortcut().toString()
                if k2 and b.text():
                    rows.append((f"{a.text()} → {b.text()}".replace("&", ""), k2))
                    total += 1
    if rows:
        lines.append(f"## {top.text().replace('&', '')}")
        lines.append("")
        lines.append("| 动作 | 快捷键 |")
        lines.append("|------|--------|")
        for name, key in rows:
            lines.append(f"| {name} | `{key}` |")
        lines.append("")

lines.append("## 鼠标")
lines.append("")
lines.append("| 操作 | 作用 |")
lines.append("|------|------|")
lines.append("| 滚轮 | 缩放图片（Shift+滚轮 横向滚动） |")
lines.append("| 中键拖动 | 平移画面 |")
lines.append("| 拖框内部 | 移动字框（多选时整组移动） |")
lines.append("| 拖框四角 | 改字框大小 |")
lines.append("| 右键框 | 改字 / 改框 / 标注 / 字库 四个子菜单 |")
lines.append("")

out = os.path.join(os.path.dirname(__file__), "..", "docs", "快捷键.md")
with open(out, "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines))
print("wrote", out, "shortcuts", total)
