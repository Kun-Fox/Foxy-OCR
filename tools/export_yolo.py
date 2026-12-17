"""只读导出已锁字框。多页先按页划分，再切重叠小图；单页试验须显式指定。"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from foxy.yolo_export import export


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", type=Path, default=Path(os.getenv("FOXY_DATA", ROOT/"data")))
    ap.add_argument("--out", type=Path, default=ROOT/"data"/"yolo")
    ap.add_argument("--reviews", type=Path, help="从独立校对目录导出已确认的草稿")
    ap.add_argument("--book", default="")
    ap.add_argument("--val-ratio", type=float, default=0.15)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--pilot", help="只用指定页 ID 做单页试验，允许未锁页，不能当跨页验证")
    group.add_argument("--unverified", action="store_true", help="仅自测，包含未锁页")
    args = ap.parse_args()
    try:
        info = export(args.data_dir, args.out, args.book, args.val_ratio, args.pilot, args.unverified, args.reviews)
    except (ValueError, OSError, sqlite3.Error) as e:
        ap.error(str(e))
    print(f"导出 {info['pages']} 页，共 {info['boxes']} 个原框，跳过 {info['skipped']} 页 → {args.out}")
    if not info["verified"]:
        print("仅供试验，不能当正式验证集")


if __name__ == "__main__":
    main()
