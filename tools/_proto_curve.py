"""试验：按列墨迹重心拟合行曲线，再给每个字定上下界。"""
import sys

import cv2
import numpy as np

sys.path.insert(0, ".")
from foxy import db, layout  # noqa: E402

pid = db.pages_of(db.books()[0]["id"])[0]["id"]
p = db.load_page(pid)
img = cv2.imread("data/cache/%s.jpg" % pid)
gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
ink = layout.drop_rules(layout._ink(gray))
H, W = ink.shape


def curve(y0, y1):
    h = y1 - y0
    lo = max(0, y0 - int(0.15 * h))
    hi = min(H, y1 + int(0.15 * h))
    seg = ink[lo:hi]
    cy = np.full(W, np.nan)
    for x in range(W):
        rows = np.nonzero(seg[:, x])[0]
        if len(rows) >= 1:
            cy[x] = lo + rows.mean()
    # 只保留靠近带中心的列（远离的是隔壁行的笔画）
    mid = (y0 + y1) / 2
    cy[np.abs(cy - mid) > 0.55 * h] = np.nan
    ok = ~np.isnan(cy)
    if ok.sum() < 10:
        return np.full(W, mid)
    xs = np.arange(W)
    cy = np.interp(xs, xs[ok], cy[ok])
    k = 31
    pad = np.pad(cy, k, mode="edge")
    cy = np.array([np.median(pad[i:i + 2 * k + 1]) for i in range(W)])
    return cy


out = img.copy()
for ln in p["lines"]:
    y0, y1, x0, x1 = ln["y0"], ln["y1"], ln["x0"], ln["x1"]
    h = y1 - y0
    cy = curve(y0, y1)
    pt = np.array([[int(x), int(cy[x])] for x in range(x0, x1, 4)], np.int32)
    cv2.polylines(out, [pt], False, (255, 0, 255), 2)
    for c in [c for c in p["chars"] if c.get("line") == p["lines"].index(ln)]:
        cx0, cx1 = c["x0"], c["x1"]
        if cx1 <= cx0:
            continue
        mid = float(np.median(cy[cx0:cx1]))
        rows = np.nonzero(ink[max(0, int(mid - 0.5 * h)):min(H, int(mid + 0.5 * h)), cx0:cx1])[0]
        if len(rows) < 5:
            continue
        lo = max(0, int(mid - 0.5 * h)) + int(np.percentile(rows, 8))
        hi = max(0, int(mid - 0.5 * h)) + int(np.percentile(rows, 92))
        cv2.rectangle(out, (cx0, lo), (cx1, hi), (0, 220, 0), 1)

cv2.imwrite("data/curve_dbg.png", out[200:1400, 300:1800])
print("ok", len(p["chars"]))
