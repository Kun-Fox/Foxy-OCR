"""A/B：原图 vs 增强图，看哪一种给 qwen 的识别错误率更低。"""
import sys

import cv2
import numpy as np

sys.path.insert(0, ".")
from foxy import ocr  # noqa: E402

GT = r"D:\小说\日记\ocr\18001.txt"
SRC = sys.argv[1]  # 第 1 页的缓存图，已裁正


def read_gt() -> str:
    with open(GT, encoding="utf-8") as f:
        return "".join(f.read().split())


def lev(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def enhance(path: str, out: str, mode: str) -> None:
    im = cv2.imread(path)
    if mode == "clahe":
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        g = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)
        res = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    else:  # shadow：用闭运算估背景再相除，压掉光照不均
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
        bg = cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((31, 31), np.uint8))
        norm = np.clip(g / np.maximum(bg, 1) * 235, 0, 255).astype(np.uint8)
        norm = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8)).apply(norm)
        res = cv2.cvtColor(norm, cv2.COLOR_GRAY2BGR)
    cv2.imwrite(out, res)


gt = read_gt()
for mode in ("origin", "clahe", "shadow"):
    if mode != "origin":
        enhance(SRC, f"data/ab_{mode}.jpg", mode)
        src = f"data/ab_{mode}.jpg"
    else:
        src = SRC
    lines = ocr.transcribe(src)
    got = "".join("".join(lines).split())
    d = lev(gt, got)
    print(f"{mode:7s} 行数 {len(lines):2d} 字数 {len(got):3d} CER {d / len(gt):.3f}")
    with open(f"data/ab_{mode}.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
