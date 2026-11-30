"""对比几种图像预处理对 OCR 字错率（CER）的影响。

只读不动库：拿第 1 页的渲染图，做多种增强，分别送 qwen3.5-ocr，再和人工稿比 CER。
"""
from __future__ import annotations

import difflib
import sys
import time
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


def save(name: str, img: np.ndarray) -> str:
    p = TMP / f"{name}.jpg"
    cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 93])
    return str(p)


def variants(gray: np.ndarray) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    g = gray
    out["gray"] = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)

    # 1) 只抬对比度（线性拉伸 1%~99%）
    lo, hi = np.percentile(g, [1, 99])
    stretched = np.clip((g.astype(np.float32) - lo) * (255.0 / max(1e-3, hi - lo)), 0, 255)
    out["stretch"] = cv2.cvtColor(stretched.astype(np.uint8), cv2.COLOR_GRAY2BGR)

    # 2) CLAHE 局部对比度
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    out["clahe"] = cv2.cvtColor(clahe.apply(g), cv2.COLOR_GRAY2BGR)

    # 3) 去噪（保边）+ 轻度锐化
    den = cv2.fastNlMeansDenoising(g, None, 7, 7, 21)
    blur = cv2.GaussianBlur(den, (0, 0), 1.2)
    sharp = cv2.addWeighted(den, 1.6, blur, -0.6, 0)
    out["denoise_sharp"] = cv2.cvtColor(sharp, cv2.COLOR_GRAY2BGR)

    # 4) 自适应二值化（去纸纹与阴影）
    binimg = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv2.THRESH_BINARY, 41, 15)
    out["adaptive_bin"] = cv2.cvtColor(binimg, cv2.COLOR_GRAY2BGR)

    # 5) 去背景光照（大核形态学开运算做背景，再相除）
    bg = cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((45, 45), np.uint8))
    flat = cv2.divide(g, bg, scale=255)
    out["flat_field"] = cv2.cvtColor(flat, cv2.COLOR_GRAY2BGR)
    return out


def main() -> None:
    ref = norm(REF.read_text(encoding="utf-8"))
    color = layout.imread_color(str(SRC))
    warped, ok = layout.detect_page(color)
    gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
    print("参考字数", len(ref), "页面", gray.shape[::-1])

    results = []
    for name, img in variants(gray).items():
        path = save(name, img)
        t = time.time()
        try:
            text = norm(chr(10).join(ocr.transcribe(path)))
        except Exception as e:  # noqa: BLE001
            print(f"{name:14s} 失败 {e}")
            continue
        dt = time.time() - t
        results.append((cer(ref, text), name, dt, len(text)))
        print(f"{name:14s} CER {results[-1][0]:.3f}  {dt:4.1f}s  {len(text)}字")

    results.sort()
    print("\n按 CER 排序：")
    for c, n, dt, ln in results:
        print(f"  {n:14s} {c:.3f}  {ln}字  {dt:.1f}s")


if __name__ == "__main__":
    main()
