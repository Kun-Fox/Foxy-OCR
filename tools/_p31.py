"""把 Azure 的逐字框接进「只重建框」：按行做单调对齐，标点/碎框过滤。"""
from __future__ import annotations

from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent / "foxy" / "pipeline.py"
SRC = PIPE.read_text(encoding="utf-8")

if "_azure_refs_for" in SRC:
    print("已经打过补丁")
    raise SystemExit(0)

HELPERS = '''
PUNCT_ONLY = set("，。、；：？！…—～·「」『』（）《》〈〉【】“”‘’\"'()[]{}<>!?.,;:")


def _azure_refs_for(cache_path, gray, chunks: list[str]) -> list[dict] | None:
    """取 Azure 的逐字框，按行做单调对齐后配到我们这 n 行上。

    - 只借位置，不借文字：标点、碎框一律丢掉（框由我们自己的文字决定）。
    - 行数对不上时用动态规划做单调对齐，跳过多余的 Azure 行，而不是硬按最近的配。
    """
    n = len(chunks)
    if n <= 0:
        return None
    try:
        from . import azlayout, config
        az = azlayout.line_chars(str(cache_path), config.KEYS_PATH) or []
    except Exception:  # noqa: BLE001
        return None
    if len(az) < max(3, n // 3):
        return None

    # 清掉标点与碎框，算出每行的纵向中心
    rows = []
    for ln in az:
        cs = [(c, b) for c, b in (ln.get("chars") or [])
              if str(c).strip() and str(c) not in PUNCT_ONLY]
        if len(cs) < 2:
            continue
        ys = [b[1] for _c, b in cs]
        ye = [b[3] for _c, b in cs]
        rows.append({"y": (min(ys) + max(ye)) / 2.0, "chars": cs})
    if len(rows) < max(3, n // 3):
        return None

    try:
        ink = layout.strip_rules(gray, layout._ink(gray))
        bands = layout.uniform_bands(ink, n)
    except Exception:  # noqa: BLE001
        return None
    mids = [(y0 + y1) / 2.0 for y0, y1 in bands]
    band_h = max(12.0, float(sum(y1 - y0 for y0, y1 in bands)) / n)

    INF = 1e9
    m = len(rows)
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            cur = dp[i][j]
            if cur >= INF:
                continue
            if i < n and j < m:
                d = abs(rows[j]["y"] - mids[i])
                cost = cur + (d if d < band_h * 1.2 else d + band_h * 3)
                if cost < dp[i + 1][j + 1]:
                    dp[i + 1][j + 1] = cost
                    back[i + 1][j + 1] = (i, j, True)
            if j < m:
                cost = cur + band_h * 0.35          # 跳过一条多余的 Azure 行
                if cost < dp[i][j + 1]:
                    dp[i][j + 1] = cost
                    back[i][j + 1] = (i, j, False)
            if i < n:
                cost = cur + band_h * 1.5           # 我们的行没有对应（退回均分）
                if cost < dp[i + 1][j]:
                    dp[i + 1][j] = cost
                    back[i + 1][j] = (i, j, None)

    i, j = n, m
    match = [None] * n
    while i > 0 or j > 0:
        bi = back[i][j]
        if bi is None:
            break
        pi, pj, act = bi
        if act is True:
            match[pi] = pj
        i, j = pi, pj

    refs: list[dict] = []
    used = 0
    for k, pj in enumerate(match):
        if pj is None:
            refs.append({"chars": []})
            continue
        cs = rows[pj]["chars"]
        nch = max(1, len(chunks[k]))
        if not (0.5 <= len(cs) / nch <= 2.0):
            refs.append({"chars": []})
            continue
        refs.append({"chars": cs})
        used += 1
    return refs if used >= max(3, n // 2) else None


'''

anchor = "def _split_text_by_widths("
assert anchor in SRC
SRC = SRC.replace(anchor, HELPERS.lstrip("\n") + "\n" + anchor, 1)

old = """        img = layout.imread_gray(str(cache))
        page_new = layout.split_page(img, str(cache), True, chunks)"""
new = """        img = layout.imread_gray(str(cache))
        page_new = None
        refs = _azure_refs_for(cache, img, chunks)
        if refs is not None:
            try:
                cand = layout.split_page(img, str(cache), True, chunks, ref_chars=refs)
                if "".join(c["t"] for ln in cand["lines"] for c in ln["chars"]) == keep:
                    page_new = cand
            except Exception:  # noqa: BLE001
                page_new = None
        if page_new is None:
            page_new = layout.split_page(img, str(cache), True, chunks)"""
assert old in SRC
SRC = SRC.replace(old, new, 1)

PIPE.write_text(SRC, encoding="utf-8")
print("patched")
