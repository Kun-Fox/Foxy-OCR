"""qwen4-max 与 qwen3.5-ocr 各再跑两次，看 CER 差距稳不稳。"""
from __future__ import annotations

import difflib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from foxy import layout, ocr  # noqa: E402

REF = Path(r"D:\小说\日记\ocr\18001.txt")
SRC = Path(r"D:\小说\日记\18\18001n.png")


def norm(s: str) -> str:
    out = []
    for line in s.splitlines():
        t = line.strip()
        if t.startswith("Date:") or t.startswith("Page:"):
            continue
        out.append(t)
    return "".join(ch for ch in "\n".join(out) if ch.strip())


def cer(ref: str, hyp: str) -> float:
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    same = sum(b.size for b in sm.get_matching_blocks())
    return 1.0 - same / max(1, len(ref))


ref = norm(REF.read_text(encoding="utf-8"))
color = layout.imread_color(str(SRC))
warped, _ = layout.detect_page(color)
import cv2  # noqa: E402

p = ROOT / "data" / "_prep" / "rep_model.jpg"
cv2.imwrite(str(p), warped, [cv2.IMWRITE_JPEG_QUALITY, 93])

for m in ("qwen3.5-ocr", "qwen4-max"):
    cs = []
    for _ in range(2):
        text = norm("\n".join(ocr.transcribe(str(p), model=m)))
        cs.append(cer(ref, text))
    print(f"{m:14s} " + " ".join(f"{c:.3f}" for c in cs) + f" 平均 {sum(cs)/len(cs):.3f}")
