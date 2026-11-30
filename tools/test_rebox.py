"""右键改字、按框重建文本这两条交互的回归测试（不需要真的点鼠标）。"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FOXY_DATA", tempfile.mkdtemp(prefix="foxy_rebox_"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from PySide6.QtWidgets import QApplication, QInputDialog  # noqa: E402

from foxy import db, pipeline  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402


def build_page(app):
    b = db.add_book("交互测试")
    pid = db.add_page(b, 1, "x")
    img = np.full((300, 400, 3), 245, np.uint8)
    cv2.rectangle(img, (40, 40), (90, 90), (0, 0, 0), -1)
    cv2.rectangle(img, (110, 40), (160, 90), (0, 0, 0), -1)
    p = pipeline.page_image_path(pid)
    p.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(p), img)
    chars = [
        {"t": "甲", "x0": 40, "y0": 40, "x1": 90, "y1": 90, "line": 0, "st": "ok"},
        {"t": "乙", "x0": 110, "y0": 40, "x1": 160, "y1": 90, "line": 0, "st": "ok"},
    ]
    db.save_page(pid, chars=chars, lines=[{"x0": 40, "y0": 40, "x1": 160, "y1": 90}])
    w = MainWindow()
    w.load_page(pid)
    return w, pid


def main() -> int:
    app = QApplication([])
    w, pid = build_page(app)
    ok = True

    # 1) 右键改字 → 字改了、标成 fixed、右栏跟着变
    QInputDialog.getText = staticmethod(lambda *a, **k: ("丙", True))
    w.edit_char_at(0)
    c = w.chars[0]
    if c["t"] != "丙" or c.get("st") != "fixed":
        print("FAIL 改字没生效", c); ok = False
    if "丙" not in w.text.toPlainText():
        print("FAIL 右栏没同步", w.text.toPlainText()); ok = False

    # 2) 空框 → 重建文本补 ▢
    w.chars[1]["t"] = ""
    w.rebuild_text_from_boxes()
    if "▢" not in w.text.toPlainText():
        print("FAIL 没补占位符", w.text.toPlainText()); ok = False
    if len(w.chars) != 2:
        print("FAIL 框数量变了"); ok = False

    # 3) 重建后落库
    p = db.load_page(pid)
    if "".join(x["t"] for x in p["chars"]) != w.text.toPlainText().replace("\n", ""):
        print("FAIL 落库文本不一致"); ok = False

    print("ALL PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
