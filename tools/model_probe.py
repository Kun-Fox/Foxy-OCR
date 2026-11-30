"""把同一张图丢给几个候选模型，比 CER；顺便看哪个能跑。"""
from __future__ import annotations

import difflib
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from foxy import layout, ocr  # noqa: E402

REF = Path(r"D:\小说\日记\ocr\18001.txt")
SRC = Path(r"D:\小说\日记\18\18001n.png")
TMP = ROOT / "data" / "_prep"

MODELS = ["qwen3.5-ocr", "vanchin/deepseek-ocr", "qwen3.8-max", "qwen4-max", "qwen3-vl-plus"]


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
p = TMP / "model_probe.jpg"
import cv2  # noqa: E402

cv2.imwrite(str(p), warped, [cv2.IMWRITE_JPEG_QUALITY, 93])

for m in MODELS:
    t = time.time()
    try:
        text = norm("\n".join(ocr.transcribe(str(p), model=m)))
        print(f"{m:22s} CER {cer(ref, text):.3f} {len(text):3d}字 {time.time()-t:5.1f}s")
    except Exception as e:  # noqa: BLE001
        print(f"{m:22s} 失败 {str(e)[:90]}  {time.time()-t:.1f}s")
