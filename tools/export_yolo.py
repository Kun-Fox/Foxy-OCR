"""导出 YOLO 字框数据集：每页一张图 + 一个 .txt（class x_center y_center w h，归一化）。

用法：
    python tools/export_yolo.py                 # 导所有书的页
    python tools/export_yolo.py --book 18       # 只导某一本（按书名）
    python tools/export_yolo.py --out data/yolo
只导出有正常字框的字（跳过标点、跳过零尺寸框），图片用 data/cache 里渲染过的页图。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from foxy import db, pipeline  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "yolo"))
    ap.add_argument("--book", default="")
    ap.add_argument("--val-ratio", type=float, default=0.15)
    args = ap.parse_args()

    out = Path(args.out)
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    books = db.books()
    if args.book:
        books = [b for b in books if args.book in (b["title"] or "")]
    pages: list[tuple[Path, list[dict]]] = []
    for b in books:
        for p in db.pages_of(b["id"]):
            page = db.load_page(p["id"])
            img = pipeline.page_image_path(p["id"])
            if not img.exists():
                continue
            chars = [c for c in page["chars"]
                     if not c.get("punct") and c["x1"] - c["x0"] > 2 and c["y1"] - c["y0"] > 2]
            if chars:
                pages.append((img, chars))
    if not pages:
        print("没有可导出的页")
        return

    n_val = max(1, int(len(pages) * args.val_ratio)) if len(pages) > 3 else 0
    total_boxes = 0
    for i, (img, chars) in enumerate(pages):
        split = "val" if i < n_val else "train"
        name = out / "images" / split / f"{img.stem}.jpg"
        shutil.copy2(img, name)
        w, h = _size(img)
        lines = []
        for c in chars:
            cx = (c["x0"] + c["x1"]) / 2 / w
            cy = (c["y0"] + c["y1"]) / 2 / h
            bw = (c["x1"] - c["x0"]) / w
            bh = (c["y1"] - c["y0"]) / h
            if bw <= 0 or bh <= 0:
                continue
            lines.append(f"0 {min(max(cx,0),1):.6f} {min(max(cy,0),1):.6f} {min(bw,1):.6f} {min(bh,1):.6f}")
        (out / "labels" / split / f"{img.stem}.txt").write_text("\n".join(lines), encoding="utf-8")
        total_boxes += len(lines)

    (out / "data.yaml").write_text(
        f"path: {out.as_posix()}\ntrain: images/train\nval: images/val\n\n"
        "names:\n  0: char\n", encoding="utf-8")
    print(f"导出 {len(pages)} 页、{total_boxes} 个框 → {out}")
    print(f"训练：python tools/train_chars.py --data {out / 'data.yaml'}")


def _size(p: Path) -> tuple[int, int]:
    import cv2
    import numpy as np

    im = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    h, w = im.shape[:2]
    return w, h


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    main()
