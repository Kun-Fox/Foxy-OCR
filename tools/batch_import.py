"""命令行批量导入：不开界面，把一整个文件夹排进一本书里。

    python tools/batch_import.py "D:\\小说\\日记\\18" --book "第18本" --year 2023 --term 高三上

- 已导入过的照片（按源文件路径）会自动跳过，所以中断了直接重跑同一条命令即可。
- 每页约 6～8 秒（开着 Azure 行框），200 页大约 25 分钟。
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from foxy import db, pipeline  # noqa: E402

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def natural_key(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.stem)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--book", required=True, help="书名，例如 第18本")
    ap.add_argument("--year", type=int, default=None)
    ap.add_argument("--term", default="")
    ap.add_argument("--start", type=int, default=None, help="起始页号（默认接在这本后面）")
    ap.add_argument("--limit", type=int, default=0, help="只导前 N 张，0 表示全导")
    args = ap.parse_args()

    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"不是文件夹：{folder}")
        return 2
    files = sorted((p for p in folder.iterdir() if p.suffix.lower() in EXTS), key=natural_key)
    if args.limit:
        files = files[: args.limit]
    if not files:
        print("这个文件夹里没找到图片")
        return 2

    book = next((b for b in db.books() if b["title"] == args.book), None)
    book_id = book["id"] if book else db.add_book(args.book, year=args.year, term=args.term)
    no = args.start if args.start is not None else db.next_page_no(book_id)
    print(f"《{args.book}》共 {len(files)} 张，从第 {no} 页开始")

    done = skipped = failed = 0
    t0 = time.time()
    for i, src in enumerate(files, 1):
        if db.src_exists(book_id, str(src.resolve())):
            skipped += 1
            print(f"[{i}/{len(files)}] 跳过（已导入过） {src.name}")
            continue
        s = time.time()
        try:
            pid = pipeline.import_one(book_id, str(src), no)
            page = db.load_page(pid)
            print(f"[{i}/{len(files)}] {src.name} -> 第 {no} 页，"
                  f"{len(page['chars'])} 字 / {len(page['lines'])} 行，{time.time() - s:.1f}s")
            done += 1
            no += 1
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[{i}/{len(files)}] 失败 {src.name}：{e}")
    print(f"\n完成：新导入 {done} 页，跳过 {skipped} 页，失败 {failed} 页，"
          f"用时 {(time.time() - t0) / 60:.1f} 分钟")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
