"""试验：以现有框为起点，只在框的横向范围内找“竖向连通的笔迹段”，据此收紧上下界。"""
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
fixed = 0
for c in p["chars"]:
    x0, x1 = c["x0"], c["x1"]
    y0, y1 = c["y0"], c["y1"]
    h = y1 - y0
    lo = max(0, int(y0 - 0.45 * h))
    hi = min(H, int(y1 + 0.45 * h))
    if x1 <= x0 or hi - lo < 6:
        continue
    rows = ink[lo:hi, x0:x1].sum(axis=1)
    if rows.max() == 0:
        continue
    th = max(2, rows.max() * 0.18)
    on = rows >= th
    # 找连续段（允许 3 行断口），取墨量最大的一段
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
            elif gap < 3:
                gap += 1
                j += 1
            else:
                break
        seg = rows[i:j + 1].sum()
        if best is None or seg > best[0]:
            best = (seg, i, j)
        i = j + 1
    if not best:
        continue
    _, a, b = best
    ny0 = max(0, lo + a - 3)
    ny1 = min(H, lo + b + 4)
    if ny1 - ny0 >= 8 and ny1 - ny0 <= 1.6 * h:
        cv2.rectangle(out, (x0, ny0), (x1, ny1), (0, 0, 255), 1)
        fixed += 1
print("收紧", fixed, "/", len(p["chars"]))
cv2.imwrite("data/tight_dbg.png", out[500:1000, 350:1500])
