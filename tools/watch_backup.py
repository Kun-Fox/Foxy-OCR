"""盯着正在编辑的库，定时用 SQLite 备份接口存一份，防止改框的成果丢。

用法：
    python tools/watch_backup.py --src <data/foxy.db> --dst <备份目录> [--every 120] [--keep 60]

用 sqlite3 的 backup() 而不是直接拷文件：应用开着 WAL，裸拷可能拿到半截状态。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path


def snapshot(src: Path, dst_dir: Path, tag: str = "auto") -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = dst_dir / f"foxy-{ts}-{tag}.db"
    with sqlite3.connect(str(src)) as s, sqlite3.connect(str(dst)) as d:
        s.backup(d)
    return dst


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    ap.add_argument("--every", type=int, default=120)
    ap.add_argument("--keep", type=int, default=60)
    args = ap.parse_args()

    src = Path(args.src)
    dst = Path(args.dst)
    last = None
    print(f"盯着 {src}，每 {args.every}s 存一份到 {dst}", flush=True)
    while True:
        try:
            if src.exists():
                p = snapshot(src, dst)
                size = p.stat().st_size
                mtime = src.stat().st_mtime
                if mtime != last:
                    print(f"{datetime.now():%H:%M:%S} 已存 {p.name} ({size//1024} KB，源有更新)", flush=True)
                    last = mtime
                files = sorted(dst.glob("foxy-*.db"))
                for old in files[:-args.keep]:
                    old.unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            print("备份失败：", e, flush=True)
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
