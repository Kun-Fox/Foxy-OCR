"""把字库里已有的 PNG 字图批量转成灰度 JPEG(q85)，并同步库里的路径。

为什么要转：字图只存灰度就够（二值随时能重算），40 万字从 4.8GB 降到 0.91GB。
只动 char_lib 的 crop_path 与文件本体，不碰页面和正文。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from foxy import db  # noqa: E402


def main() -> int:
    rows = db.q("SELECT id, crop_path FROM char_lib")
    done = skip = fail = 0
    old_b = new_b = 0
    for r in rows:
        src = Path(r["crop_path"] or "")
        if not src.exists() or src.suffix.lower() not in (".png", ""):
            skip += 1
            continue
        img = cv2.imread(str(src), cv2.IMREAD_GRAYSCALE)
        if img is None:
            fail += 1
            continue
        dst = src.with_suffix(".jpg")
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok:
            fail += 1
            continue
        dst.write_bytes(buf.tobytes())
        old_b += src.stat().st_size
        new_b += dst.stat().st_size
        db.x("UPDATE char_lib SET crop_path=? WHERE id=?", (str(dst), r["id"]))
        if dst != src:
            src.unlink(missing_ok=True)
        done += 1
    print(f"转换 {done} 张，跳过 {skip}，失败 {fail}")
    if done:
        print(f"体积 {old_b/1048576:.1f} MB → {new_b/1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
