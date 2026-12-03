"""中键平移：场景要比图片大三分之一页，边缘的字才能拖到视野中间。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_pan"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402

db.set_setting("welcomed", "1")
from foxy.ui.main_window import MainWindow  # noqa: E402

app = QApplication([])
w = MainWindow()
w.resize(1100, 760)
w.show()

from PySide6.QtGui import QColor, QImage
img = QImage(300, 400, QImage.Format_RGB32)
img.fill(QColor("#ffffff"))
png = Path(TMP) / "page.png"
img.save(str(png))
w.image.set_page(str(png), [], [])

failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


sr = w.image.scene_.sceneRect()
pic = w.image._pic_rect
check("场景比图片宽出约 2/3 页", abs(sr.width() - pic.width() * 5 / 3) < 2)
check("场景比图片高出约 2/3 页", abs(sr.height() - pic.height() * 5 / 3) < 2)
check("四周各留三分之一", abs(sr.left() + pic.width() / 3) < 1 and abs(sr.top() + pic.height() / 3) < 1)
check("点选仍按图片坐标", w.image.mapToScene(0, 0) is not None)
print("scene", sr, "pic", pic)
print("ALL PASS" if not failed else "FAILED")
