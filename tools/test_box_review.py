"""草稿编辑、锁、按页导出和逐行匹配的离线回归。"""
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QApplication, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from foxy import review
from foxy.ui.box_review import BoxReview
from export_yolo import export

app = QApplication([])
QMessageBox.question = lambda *args: QMessageBox.Yes
with tempfile.TemporaryDirectory() as t:
    folder = Path(t)
    (folder/"cache").mkdir()
    review.save(folder/"pages.json", [[1, "a"], [2, "b"]])
    pages = []
    for n, pid in enumerate("ab", 1):
        image = folder/"cache"/f"{pid}.jpg"
        Image.new("RGB", (300,400), "white" if n == 1 else "gray").save(image)
        pages.append((n,pid,image))
        review.save(folder/f"{pid}.json", review.draft(image, [[12,10,70,40,.6]]))
    d = BoxReview(folder,pages)
    d.view.select(0)
    d.split()
    assert len(d.boxes) == 2
    d.undo(False)
    assert len(d.boxes) == 1
    d.toggle_confirmed()
    d.remove(0)
    assert len(d.boxes) == 1
    d.select_page(1)
    try:
        export(folder, folder/"out", reviews=folder)
        raise AssertionError("未确认的页混入训练集")
    except ValueError:
        pass
    d.toggle_confirmed()
    d.guard.unlock()
    meta = export(folder, folder/"out", reviews=folder)
    assert meta["boxes"] == 2 and meta["train"][0]["id"] != meta["val"][0]["id"]
    chars = [dict(t="甲", st="fixed", orig="乙", line=0, x0=11), dict(t="。", punct=True)]
    mapped = review.map_confirmed(chars, d.boxes)
    assert mapped[0]["x0"] == 12 and chars[0]["x0"] == 11
    assert mapped[0]["orig"] == "乙" and mapped[1] == chars[1]
    try:
        review.map_confirmed(chars, d.boxes*2)
        raise AssertionError("数量不匹配")
    except ValueError:
        pass
    try:
        review.load(folder/"a.json",pages[1][2])
        raise AssertionError("页图指纹不匹配")
    except ValueError:
        pass
print("ALL PASS")
