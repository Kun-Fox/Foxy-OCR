"""同一页重复跑几次，看三种预处理的 CER 是否稳定。"""
from __future__ import annotations

import difflib
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from foxy import layout, ocr  # noqa: E402

REF = Path(r"D:\小说\日记\ocr\18001.txt")
SRC = Path(r"D:\小说\日记\18\18001n.png")
TMP = ROOT / "data" / "_prep"
TMP.mkdir(parents=True, exist_ok=True)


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
g = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)

lo, hi = np.percentile(g, [1, 99])
stretch = np.clip((g.astype(np.float32) - lo) * (255.0 / max(1e-3, hi - lo)), 0, 255).astype(np.uint8)
binimg = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 15)

cases = {"gray": g, "stretch": stretch, "adaptive_bin": binimg}
for name, img in cases.items():
    path = TMP / f"rep_{name}.jpg"
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 93])
    cs = []
    for _ in range(3):
        text = norm("\n".join(ocr.transcribe(str(path))))
        cs.append(cer(ref, text))
    print(f"{name:14s} " + " ".join(f"{c:.3f}" for c in cs) + f"  平均 {sum(cs)/3:.3f}")
