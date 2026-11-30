"""端到端走一遍真实使用流程：建本 → 导入 → 改字 → 标无法确认 → 确认 → 导出 → 备份。

用临时数据目录，不碰演示库。
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")

TMP = Path(tempfile.mkdtemp(prefix="foxy_e2e_"))
os.environ["FOXY_DATA"] = str(TMP)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

from foxy import db, pipeline  # noqa: E402
from foxy.export import write_docx, write_markdown  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

SRC = r"D:\小说\日记\18\18001n.png"

db.set_setting("welcomed", "1")   # 别让首次引导的模态框挡住脚本
w = MainWindow()
w.resize(1200, 800)
w.show()
app.processEvents()

# 1. 新建日记本
bid = db.add_book("第17本", 0, 2022, "高二下")
w.reload_tree()
print("1 建本 OK", bid is not None)

# 2. 导入一页
pid = pipeline.import_one(bid, SRC, 1)
w.reload_tree()
w.load_page(pid)
app.processEvents()
print("2 导入 OK", len(w.chars), "字", len(w.lines), "行")

# 3. 右栏改一个字（走真实路径：改文本 → 保存）
text = w.text.toPlainText()
i = text.find("最后")
if i < 0:
    i = 5
w.text.setPlainText(text[:i] + "罪" + text[i + 1:])
w.text.textChanged.emit()
app.processEvents()
w.save_now()
print("3 改字 OK", any(c.get("st") == "fixed" for c in w.chars))

# 4. 确认本页（先确认，再标待确认，否则会弹「还有 N 个字没确认」的确认框卡住脚本）
w.confirm_page()
page = db.load_page(pid)
print("4 确认 OK", page["status"])

# 5. 标一个无法确认（这一步会弹确认框，用定时器自动点掉）
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox
def _ok():
    for wdg in QApplication.topLevelWidgets():
        if isinstance(wdg, QMessageBox) and wdg.isVisible():
            wdg.accept()
w.image.select(3)
QTimer.singleShot(300, _ok)
w.mark_status("unknown")
w.save_now()
print("5 待确认 OK", sum(1 for c in w.chars if c.get("st") == "unknown"))

# 6. 导出
md = TMP / "out.md"
docx = TMP / "out.docx"
book = [b for b in db.books() if b["id"] == bid][0]
write_markdown(book, str(md), merge=True)
write_docx(book, str(docx), merge=True)
print("6 导出 OK", md.exists() and md.stat().st_size > 0, docx.exists() and docx.stat().st_size > 0)

# 7. 备份
zip_path = TMP.parent / (TMP.name + "_backup.zip")
w.backup_to(str(zip_path)) if hasattr(w, "backup_to") else None
print("7 备份路径", zip_path)

print("TMP", TMP)

