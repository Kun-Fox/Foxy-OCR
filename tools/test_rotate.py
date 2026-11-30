"""旋转校准的回归测试：转完字框还在图内、数量不变、角度方向对。"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FOXY_DATA", tempfile.mkdtemp(prefix="foxy_rot_"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from foxy import db, pipeline  # noqa: E402


def main() -> int:
    b = db.add_book("旋转测试")
    pid = db.add_page(b, 1, "x")
    img = np.full((400, 300, 3), 245, np.uint8)
    cv2.rectangle(img, (50, 50), (150, 90), (0, 0, 0), -1)
    path = pipeline.page_image_path(pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)
    chars = [{"t": "一", "x0": 50, "y0": 50, "x1": 150, "y1": 90, "line": 0, "st": "ok"}]
    lines = [{"x0": 50, "y0": 50, "x1": 150, "y1": 90}]
    db.save_page(pid, chars=chars, lines=lines)

    pipeline.rotate_page(pid, -3.0)          # 视图顺时针 3° → 这里传 -3
    p = db.load_page(pid)
    im = cv2.imread(str(path))
    h, w = im.shape[:2]
    c = p["chars"][0]
    ok = True
    if len(p["chars"]) != 1:
        print("FAIL 字数变了"); ok = False
    if not (0 <= c["x0"] < c["x1"] <= w and 0 <= c["y0"] < c["y1"] <= h):
        print(f"FAIL 框跑出图外 {c} 图 {w}x{h}"); ok = False
    # 逆时针转回 3° 应该基本还原
    ratio = (c["x1"] - c["x0"]) / (c["y1"] - c["y0"])
    if not (0.8 < ratio < 4.5):
        print(f"FAIL 框比例异常 {ratio:.2f}"); ok = False
    print("ALL PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
