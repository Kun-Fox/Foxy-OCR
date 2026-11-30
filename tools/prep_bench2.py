"""再试三种更“重”的做法：原彩图、上下切两半分别识别、放大 1.5 倍。"""
from __future__ import annotations

import difflib
import sys
from pathlib import Path

import cv2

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
h, w = warped.shape[:2]

cases = {}
cases["color"] = warped
big = cv2.resize(warped, (int(w * 1.5), int(h * 1.5)), interpolation=cv2.INTER_CUBIC)
cases["x1.5"] = big

for name, img in cases.items():
    p = TMP / f"c_{name}.jpg"
    cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 93])
    text = norm("\n".join(ocr.transcribe(str(p))))
    print(f"{name:10s} CER {cer(ref, text):.3f}  {len(text)}字")

# 上下两半各自识别再拼
half = h // 2
parts = []
for i, crop in enumerate((warped[:half + 60], warped[half - 60:])):
    p = TMP / f"c_half{i}.jpg"
    cv2.imwrite(str(p), crop, [cv2.IMWRITE_JPEG_QUALITY, 93])
    parts.append("\n".join(ocr.transcribe(str(p))))
text = norm("\n".join(parts))
print(f"{'halves':10s} CER {cer(ref, text):.3f}  {len(text)}字")
