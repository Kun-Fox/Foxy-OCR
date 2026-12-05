"""字图入库格式：必须是灰度 JPEG(q85)，不是彩色 PNG。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "foxy_test_charjpeg"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["FOXY_DATA"] = str(TMP)
sys.path.insert(0, str(BASE))

from foxy import pipeline  # noqa: E402

failed = []


def check(name, cond):
    print(("OK   " if cond else "FAIL ") + name)
    if not cond:
        failed.append(name)


src = BASE / "tools" / "fixtures" / "page1.png"
out_dir = Path(TMP) / "chars"
out_dir.mkdir(parents=True, exist_ok=True)
ch = {"t": "记", "x0": 260, "x1": 340, "y0": 300, "y1": 400, "line": 0}

got = pipeline.crop_char(str(src), ch, str(out_dir / "demo.png"))
check("返回值是 jpg 路径", got.lower().endswith(".jpg"))
check("文件真的存在", Path(got).exists())
check("没有留下 png", not (out_dir / "demo.png").exists())

import cv2  # noqa: E402

img = cv2.imread(got, cv2.IMREAD_UNCHANGED)
check("存的是单通道灰度", img is not None and img.ndim == 2)
size = Path(got).stat().st_size
check(f"体积够小（{size} B < 20 KB）", size < 20 * 1024)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
