"""试验：按连通域给每个字定框（限制在字格 x 范围 + 带中心附近）。"""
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
n, lab, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)

out = img.copy()
miss = 0
for ln in p["lines"]:
    h = ln["y1"] - ln["y0"]
    mid = (ln["y0"] + ln["y1"]) / 2
    for c in p["chars"]:
        if c.get("line") != ln.get("index", 0):
            continue
    for c in [c for c in p["chars"] if ln["y0"] <= c["y0"] <= ln["y1"] and c["x0"] >= ln["x0"] - 5]:
        cx0, cx1 = c["x0"], c["x1"]
        best = None
        for i in range(1, n):
            bx, by, bw, bh, area = stats[i]
            if area < 20:
                continue
            cy = by + bh / 2
            if abs(cy - mid) > 0.45 * h:
                continue
            ov = min(cx1, bx + bw) - max(cx0, bx)
            if ov < 0.35 * (cx1 - cx0):
                continue
            if best is None or area > best[0]:
                best = (area, bx, by, bx + bw, by + bh)
        if not best:
            miss += 1
            continue
        _, bx0, by0, bx1, by1 = best
        cv2.rectangle(out, (bx0 - 2, by0 - 2), (bx1 + 2, by1 + 2), (0, 0, 255), 1)

cv2.imwrite("data/cc_dbg.png", out[200:1400, 300:1800])
print("miss", miss, "of", len(p["chars"]))
