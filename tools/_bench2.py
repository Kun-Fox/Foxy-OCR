"""比较几种字图描述子（同样用「同字不同位置」当正样本）。"""
from __future__ import annotations

import sys

import cv2
import numpy as np

sys.path.insert(0, ".")
from foxy import db, pipeline  # noqa: E402


def bbox_bw(img: np.ndarray) -> np.ndarray | None:
    if img.size == 0:
        return None
    _, bw = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ys, xs = np.nonzero(bw)
    if len(xs) < 25:
        return None
    return bw[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def pad_square(bw: np.ndarray, size: int) -> np.ndarray:
    h, w = bw.shape
    s = min((size - 4) / max(h, w), 1.0)
    bw = cv2.resize(bw, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((size, size), np.uint8)
    y0 = (size - bw.shape[0]) // 2
    x0 = (size - bw.shape[1]) // 2
    canvas[y0:y0 + bw.shape[0], x0:x0 + bw.shape[1]] = bw
    return canvas


def unit(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.float32).ravel()
    v -= v.mean()
    n = float(np.linalg.norm(v))
    return v / n if n else v


def d_density(bw, n=16):
    return unit(pad_square(bw, 64).reshape(n, 64 // n, n, 64 // n).mean(axis=(1, 3)))


def d_hog(bw):
    """手写梯度方向直方图：3x3 格 x 8 方向。"""
    img = pad_square(bw, 32).astype(np.float32)
    gx = cv2.Sobel(img, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(img, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    ang = (np.arctan2(gy, gx) + np.pi) % (2 * np.pi)
    bins = np.minimum((ang / (2 * np.pi) * 8).astype(int), 7)
    feats = []
    for by in range(0, 32, 11):
        for bx in range(0, 32, 11):
            cell = np.zeros(8, np.float32)
            m = mag[by:by + 11, bx:bx + 11]
            b = bins[by:by + 11, bx:bx + 11]
            np.add.at(cell, b.ravel(), m.ravel())
            feats.append(cell)
    return unit(np.concatenate(feats))


def d_gray(bw):
    return unit(pad_square(bw, 24).astype(np.float32))


def d_mix(bw):
    a = d_density(bw, 16)
    b = d_hog(bw)
    h, w = bw.shape
    extra = np.array([h / max(1, w)], np.float32)
    a = a / max(1e-6, np.linalg.norm(a))
    b = b / max(1e-6, np.linalg.norm(b))
    return unit(np.concatenate([a, b, extra]))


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
            bw = bbox_bw(cv2.cvtColor(seg, cv2.COLOR_BGR2GRAY))
            if bw is None:
                continue
            items.append((t, bw))
    print("样本", len(items))
    half = len(items) // 2
    lib, qry = items[:half], items[half:]
    for name, fn in (("密度16", d_density), ("HOG", d_hog), ("灰度24", d_gray), ("混合", d_mix)):
        M = np.stack([fn(b) for _, b in lib])
        Q = np.stack([fn(b) for _, b in qry])
        chars = [t for t, _ in lib]
        sims = Q @ M.T
        hit = top1 = top5 = 0
        for i, (t, _) in enumerate(qry):
            hit += 1
            order = np.argsort(-sims[i])[:5]
            if chars[order[0]] == t:
                top1 += 1
            if any(chars[j] == t for j in order):
                top5 += 1
        print(f"{name}: top1 {top1 / hit:.1%}  top5 {top5 / hit:.1%}")


if __name__ == "__main__":
    main()
