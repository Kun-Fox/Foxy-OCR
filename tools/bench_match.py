"""比较两种字图检索：dHash 汉明距离 vs 归一化后的余弦相似度。

不依赖人工标注：同一本书里同一个字出现在不同位置，就当作一对「应该匹配上」的样本。
"""
from __future__ import annotations

import sys

import cv2
import numpy as np

sys.path.insert(0, ".")
from foxy import db, pipeline  # noqa: E402

SIZE = 32


def norm(img: np.ndarray) -> np.ndarray | None:
    if img.size == 0:
        return None
    _, bw = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ys, xs = np.nonzero(bw)
    if len(xs) < 25:
        return None
    bw = bw[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = bw.shape
    s = min((SIZE - 4) / max(h, w), 1.0)
    bw = cv2.resize(bw, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((SIZE, SIZE), np.uint8)
    y0 = (SIZE - bw.shape[0]) // 2
    x0 = (SIZE - bw.shape[1]) // 2
    canvas[y0:y0 + bw.shape[0], x0:x0 + bw.shape[1]] = bw
    v = canvas.astype(np.float32).ravel()
    v -= v.mean()
    n = float(np.linalg.norm(v))
    return v / n if n else None


def dhash(img: np.ndarray) -> int:
    small = cv2.resize(img, (9, 8), interpolation=cv2.INTER_AREA)
    diff = small[:, 1:] > small[:, :-1]
    v = 0
    for b in diff.ravel():
        v = (v << 1) | int(b)
    return v


def main() -> None:
    book = db.books()[0]
    items = []
    for p in db.pages_of(book["id"]):
        page = db.load_page(p["id"])
        img = cv2.imread("data/cache/%s.jpg" % p["id"], cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        for c in page["chars"]:
            t = c.get("t") or ""
            if len(t) != 1 or not ("\u4e00" <= t <= "\u9fff"):
                continue
            seg = img[c["y0"]:c["y1"], c["x0"]:c["x1"]]
            if seg.size == 0:
                continue
            seg = pipeline._trim_ink(cv2.cvtColor(seg, cv2.COLOR_GRAY2BGR))
            seg = cv2.cvtColor(seg, cv2.COLOR_BGR2GRAY)
            v = norm(seg)
            if v is None:
                continue
            items.append((t, v, dhash(seg)))
    print("样本", len(items))
    half = len(items) // 2
    lib, qry = items[:half], items[half:]
    M = np.stack([v for _, v, _ in lib])
    hashes = [h for _, _, h in lib]
    chars = [t for t, _, _ in lib]
    sims = np.stack([v for _, v, _ in qry]) @ M.T          # 余弦
    pop = {}
    for t in chars:
        pop[t] = pop.get(t, 0) + 1
    top1_cos = top5_cos = top1_h = 0
    hit = 0
    for i, (t, v, h) in enumerate(qry):
        if pop.get(t, 0) < 1:
            continue
        hit += 1
        order = np.argsort(-sims[i])[:5]
        if chars[order[0]] == t:
            top1_cos += 1
        if any(chars[j] == t for j in order):
            top5_cos += 1
        dh = np.array([bin(h ^ hh).count("1") for hh in hashes])
        best = int(np.argmin(dh))
        if chars[best] == t:
            top1_h += 1
    print(f"可查样本 {hit}")
    print(f"余弦 top1 {top1_cos / hit:.1%}  top5 {top5_cos / hit:.1%}")
    print(f"dHash top1 {top1_h / hit:.1%}")


if __name__ == "__main__":
    main()
