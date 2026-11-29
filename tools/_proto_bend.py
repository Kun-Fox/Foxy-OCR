"""试验：用页面上的印刷横线拟合整页的弯曲，再把每个字框按 x 位置整体上抬/下压。"""
import sys

import cv2
import numpy as np

sys.path.insert(0, ".")
from foxy import db, layout  # noqa: E402

pid = db.pages_of(db.books()[0]["id"])[0]["id"]
p = db.load_page(pid)
img = cv2.imread("data/cache/%s.jpg" % pid)
gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
H, W = gray.shape

edges = cv2.Canny(gray, 60, 160)
lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=35,
                        minLineLength=int(0.10 * W), maxLineGap=60)
pts = []
if lines is not None:
    for l in np.asarray(lines).reshape(-1, 4):
        x1, y1, x2, y2 = [int(v) for v in l]
        if abs(x2 - x1) < 0.08 * W:
            continue
        k = (y2 - y1) / max(1, x2 - x1)
        if abs(k) > 0.05:      # 印刷横线几乎是水平的，手写横画斜率更大
            continue
        for t in np.linspace(0, 1, 12):
            pts.append((x1 + (x2 - x1) * t, y1 + (y2 - y1) * t))
print("横线点", len(pts))

if len(pts) >= 60:
    arr = np.array(pts, np.float64)
    xs, ys = arr[:, 0], arr[:, 1]
    A = np.vstack([np.ones_like(xs), xs, xs * xs]).T
    coef, *_ = np.linalg.lstsq(A, ys, rcond=None)
    print("拟合系数", np.round(coef, 6))

    def curve(x):
        return coef[0] + coef[1] * x + coef[2] * x * x

    mid = W / 2
    out = img.copy()
    for x in range(0, W, 6):
        cv2.circle(out, (x, int(curve(x))), 2, (255, 0, 255), -1)
    for ln in p["lines"]:
        for c in [c for c in p["chars"] if c.get("line") == p["lines"].index(ln)]:
            cx = (c["x0"] + c["x1"]) / 2
            dy = int(round(curve(cx) - curve(mid)))
            cv2.rectangle(out, (c["x0"], c["y0"] + dy), (c["x1"], c["y1"] + dy), (0, 220, 0), 1)
    cv2.imwrite("data/bend_dbg.png", out[150:1400, 250:1850])
    print("写好了")
