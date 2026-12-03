"""用 Azure 的行/字框直接造版面：框=Azure 的几何，文字=我们自己的。"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import azlayout, config, layout

PUNCT = layout.PUNCT_SET


def rows_of(image_path: str) -> list[dict]:
    """Azure 逐行逐字，去掉标点和碎框，按 y 排序。"""
    got = azlayout.line_chars(str(image_path), config.KEYS_PATH) or []
    rows = []
    for ln in got:
        cs = [(c, b) for c, b in (ln.get("chars") or [])
              if str(c).strip() and str(c) not in PUNCT and b[2] - b[0] >= 3]
        if len(cs) < 2:
            continue
        joined = "".join(c for c, _b in cs)
        low = joined.lower()
        if "date" in low or "page" in low or __import__("re").search(r"\d{4}\s*[.．]", joined):
            continue
        ys = [b[1] for _c, b in cs]
        ye = [b[3] for _c, b in cs]
        xs = [b[0] for _c, b in cs] + [b[2] for _c, b in cs]
        rows.append({"y0": float(min(ys)), "y1": float(max(ye)),
                     "x0": float(min(xs)), "x1": float(max(xs)),
                     "chars": cs})
    rows.sort(key=lambda r: r["y0"])
    if rows:
        import cv2

        img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        h = img.shape[0] if img is not None else 4000
        top = h * 0.10
        rows = [r for r in rows if r["y1"] >= top]
    return rows


def _match(chunks: list[str], rows: list[dict]) -> list[int | None] | None:
    """按「字数接近 + 顺序」把文字行单调对齐到 Azure 行。"""
    n, m = len(chunks), len(rows)
    if n == 0 or m == 0 or m < max(3, n // 3):
        return None
    INF = 1e18
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for j in range(m):
        dp[0][j + 1] = dp[0][j] + 0.6
        back[0][j + 1] = (0, j, "row")
    for i in range(n):
        dp[i + 1][0] = dp[i][0] + 2.0
        back[i + 1][0] = (i, 0, "chunk")
    for i in range(n):
        for j in range(m):
            li = max(1, len(chunks[i]))
            lj = max(1, len(rows[j]["chars"]))
            cost = abs(li - lj) / max(li, lj) * 2.0
            v = dp[i][j] + cost
            if v < dp[i + 1][j + 1]:
                dp[i + 1][j + 1] = v
                back[i + 1][j + 1] = (i, j, "pair")
            v = dp[i][j + 1] + 0.6
            if v < dp[i + 1][j + 1]:
                dp[i + 1][j + 1] = v
                back[i + 1][j + 1] = (i, j + 1, "row")
            v = dp[i + 1][j] + 2.0
            if v < dp[i + 1][j + 1]:
                dp[i + 1][j + 1] = v
                back[i + 1][j + 1] = (i + 1, j, "chunk")
    match: list = [None] * n
    i, j = n, m
    while i > 0 or j > 0:
        st = back[i][j]
        if st is None:
            return None
        pi, pj, act = st
        if act == "pair":
            match[pi] = pj
        i, j = pi, pj
    if sum(1 for x in match if x is not None) < max(3, n // 2):
        return None
    return match


def layout_from_azure(image_path: str, chunks: list[str], width: int) -> dict | None:
    rows = rows_of(image_path)
    match = _match(chunks, rows)
    if not match:
        return None
    lines = []
    for k, (txt, ri) in enumerate(zip(chunks, match)):
        if ri is None:
            prev = match[k - 1] if k else None
            nxt = match[k + 1] if k + 1 < len(match) else None
            if prev is not None and nxt is not None:
                g0, g1 = rows[prev]["y1"], rows[nxt]["y0"]
                span = max(8.0, g1 - g0)
                y0, y1 = g0 + span * 0.12, g1 - span * 0.12
            elif prev is not None:
                y0, y1 = rows[prev]["y0"], rows[prev]["y1"]
            elif nxt is not None:
                y0, y1 = rows[nxt]["y0"], rows[nxt]["y1"]
            else:
                return None
            ref = rows[prev] if prev is not None else rows[nxt]
            xa, xb = ref["x0"], ref["x1"]
            step = max(4.0, (xb - xa) / max(1, len(txt)))
            cs = [(ch, (int(xa + i * step), y0, int(xa + (i + 1) * step), y1))
                  for i, ch in enumerate(txt)]
            row = {"y0": y0, "y1": y1}
        else:
            row = rows[int(ri)]
            cs = row["chars"]
        n = len(txt)
        if n <= 0:
            continue
        centers = [(b[0] + b[2]) / 2.0 for _c, b in cs]
        m = len(centers)
        cuts = []
        for k in range(n + 1):
            pos = (k / n) * (m - 1)
            i0 = int(np.floor(pos))
            if i0 >= m - 1:
                x = cs[-1][1][2]
            else:
                frac = pos - i0
                x = centers[i0] * (1 - frac) + centers[i0 + 1] * frac
            cuts.append(x)
        cuts[0] = min(cuts[0], cs[0][1][0])
        cuts[-1] = max(cuts[-1], cs[-1][1][2])
        for k in range(1, n):
            if cuts[k] - cuts[k - 1] < 4:
                cuts[k] = cuts[k - 1] + 4
        y0, y1 = int(row["y0"]), int(row["y1"])
        chars = []
        for k, ch in enumerate(txt):
            c = {"t": ch, "x0": int(round(cuts[k])), "x1": int(round(cuts[k + 1])),
                 "y0": y0, "y1": y1}
            if ch in PUNCT:
                c["punct"] = True
                c["x1"] = c["x0"]
            chars.append(c)
        lines.append({"y0": y0, "y1": y1,
                      "x0": int(cs[0][1][0]), "x1": int(cs[-1][1][2]),
                      "text": txt, "chars": chars})
    if not lines:
        return None
    return {"lines": lines, "width": width, "height": 0}
