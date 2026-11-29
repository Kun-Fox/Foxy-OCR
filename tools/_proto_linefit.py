"""试验：逐行找“墨量最大的竖向段”，把整行的字都对齐到这段上。"""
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

out = img.copy()
for ln in p["lines"]:
    x0, x1 = ln["x0"], ln["x1"]
    y0, y1 = ln["y0"], ln["y1"]
    h = y1 - y0
    lo = max(0, int(y0 - 0.5 * h))
    hi = min(H, int(y1 + 0.5 * h))
    prof = ink[lo:hi, x0:x1].sum(axis=1)
    if prof.max() == 0:
        continue
    th = max(3, prof.max() * 0.25)
    on = prof >= th
    best = None
    i = 0
    while i < len(on):
        if not on[i]:
            i += 1
            continue
        j = i
        gap = 0
        while j + 1 < len(on):
            if on[j + 1]:
                gap = 0
                j += 1
            elif gap < 2:
                gap += 1
                j += 1
            else:
                break
        s = prof[i:j + 1].sum()
        if best is None or s > best[0]:
            best = (s, i, j)
        i = j + 1
    if not best:
        continue
    _, a, b = best
    node_cy = lo + (a + b) / 2
    cur_cy = (y0 + y1) / 2
    dy = int(round(node_cy - cur_cy))
    if abs(dy) > 0.55 * h:
        continue
    cv2.rectangle(out, (x0, lo + a), (x1, lo + b), (0, 0, 255), 1)
    print(f"line dy={dy:+4d} 带高={h}")
cv2.imwrite("data/linefit_dbg.png", out[150:1400, 250:1850])
