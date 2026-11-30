"""对照人工校对稿算字错率（CER），用来衡量 OCR/提示词改动有没有变好。

用法：
    python tools/cer.py                     # 用 data/_cer 里现成的导入结果
    python tools/cer.py --import            # 先重新导入第 1 页再算
"""
from __future__ import annotations

import argparse
import difflib
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "data" / "_cer"
if "--import" in sys.argv:
    # 一定要在 import foxy 之前清空：config 导入时会把 cache 目录建好
    shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("FOXY_DATA", str(TMP))
sys.path.insert(0, str(ROOT))

from foxy import db, pipeline, textbuild  # noqa: E402

REF = Path(r"D:\小说\日记\ocr\18001.txt")
SRC = Path(r"D:\小说\日记\18\18001n.png")


def norm(s: str) -> str:
    """只留汉字与标点，去掉空白和页眉，避免格式差异干扰。"""
    out = []
    for line in s.splitlines():
        t = line.strip()
        if t.startswith("Date:") or t.startswith("Page:"):
            continue
        out.append(t)
    s = "\n".join(out)
    return "".join(ch for ch in s if ch.strip())


def cer(ref: str, hyp: str) -> tuple[int, int, float]:
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    same = sum(b.size for b in sm.get_matching_blocks())
    err = max(len(ref), len(hyp)) - same
    return err, len(ref), err / max(1, len(ref))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--import", dest="do_import", action="store_true")
    args = ap.parse_args()

    if args.do_import:
        book = db.add_book("CER", "2023")
        pipeline.import_one(book, str(SRC), 1)
    books = db.books()
    if not books:
        print("没有导入结果，先加 --import")
        return 2
    pages = db.pages_of(books[0]["id"])
    page = db.load_page(pages[0]["id"])
    chars = [c for c in page["chars"]]
    hyp, _, _ = textbuild.build_text(chars)
    ref = norm(REF.read_text(encoding="utf-8"))
    hyp = norm(hyp)
    err, total, rate = cer(ref, hyp)
    print(f"参考 {total} 字，错误 {err} 字，CER {rate:.1%}")
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    shown = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        print(f"  {tag}: 原「{ref[i1:i2]}」→ 识别「{hyp[j1:j2]}」")
        shown += 1
        if shown >= 12:
            print("  …")
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
