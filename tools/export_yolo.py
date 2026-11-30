"""导出 YOLO 字框数据集：每页一张图 + 一个 .txt（class x_center y_center w h，归一化）。

默认只导「确定截取框」过的页（pages.boxes_locked=1）——没锁的页说明你还没确认，
拿它训练等于把自动切分的错误当标准答案，会污染模型。想强行导全部加 --unverified。

用法：
    python tools/export_yolo.py                     # 只导已确认的页
    python tools/export_yolo.py --unverified        # 全部页（仅供自测，别拿去训正式模型）
    python tools/export_yolo.py --book 18 --out data/yolo
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from foxy import db, pipeline  # noqa: E402

SKIP_ST = {"unknown", "deleted", "nobox", "figure"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "yolo"))
    ap.add_argument("--book", default="")
    ap.add_argument("--val-ratio", type=float, default=0.15)
    ap.add_argument("--unverified", action="store_true",
                    help="连没「确定截取框」的页也导（会混进自动切分的错误，别用于正式训练）")
    args = ap.parse_args()

    out = Path(args.out)
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    books = db.books()
    if args.book:
        books = [b for b in books if args.book in (b["title"] or "")]

    pages: list[tuple[Path, list[dict]]] = []
    skipped = 0
    for b in books:
        for p in db.pages_of(b["id"]):
            page = db.load_page(p["id"])
            if not page.get("boxes_locked") and not args.unverified:
                skipped += 1
                continue
            img = pipeline.page_image_path(p["id"])
            if not img.exists():
                continue
            chars = [c for c in page["chars"]
                     if not c.get("punct") and c.get("st", "ok") not in SKIP_ST
                     and c["x1"] - c["x0"] > 2 and c["y1"] - c["y0"] > 2]
            if chars:
                pages.append((img, chars))

    if not pages:
        print(f"没有可导出的页（跳过了 {skipped} 页未确认的）。")
        print("先检查页面，满意后点「页面 → 确定截取框（锁定）」，再导。")
        return

    n_val = max(1, int(len(pages) * args.val_ratio)) if len(pages) > 3 else 0
    total = 0
    for i, (img, chars) in enumerate(pages):
        split = "val" if i < n_val else "train"
        shutil.copy2(img, out / "images" / split / f"{img.stem}.jpg")
        w, h = _size(img)
        lines = []
        for c in chars:
            bw = (c["x1"] - c["x0"]) / w
            bh = (c["y1"] - c["y0"]) / h
            if bw <= 0 or bh <= 0:
                continue
            cx = (c["x0"] + c["x1"]) / 2 / w
            cy = (c["y0"] + c["y1"]) / 2 / h
            lines.append(f"0 {_c(cx):.6f} {_c(cy):.6f} {min(bw,1):.6f} {min(bh,1):.6f}")
        (out / "labels" / split / f"{img.stem}.txt").write_text("\n".join(lines), encoding="utf-8")
        total += len(lines)

    (out / "data.yaml").write_text(
        f"path: {out.as_posix()}\ntrain: images/train\nval: images/val\n\nnames:\n  0: char\n",
        encoding="utf-8")
    (out / "meta.json").write_text(json.dumps({
        "verified": not args.unverified,
        "pages": len(pages),
        "boxes": total,
        "skipped_unlocked": skipped,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"导出 {len(pages)} 页、{total} 个框 → {out}"
          + ("" if args.unverified else f"（跳过 {skipped} 页未确认）"))
    print(f"训练：D:\\yolo_env\\Scripts\\python.exe tools\\train_chars.py --data {out / 'data.yaml'}")


def _c(v: float) -> float:
    return min(max(v, 0.0), 1.0)


def _size(p: Path) -> tuple[int, int]:
    import cv2
    import numpy as np

    im = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    h, w = im.shape[:2]
    return w, h


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    main()
