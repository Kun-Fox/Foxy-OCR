"""用 Azure Read 的版面分析取行框，以及（次选）逐字框。

Azure 的中文识别比 qwen 差不少，但**版面**很准：行框紧贴每一行手写，
逐字框也基本落在单个字上。所以我们只借它的几何，不用它的字。
"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

API = "/vision/v3.2/read/analyze?language=zh-Hans"
MAX_BYTES = 3_800_000


def _cfg(keys_path: Path) -> dict | None:
    try:
        keys = json.loads(Path(keys_path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    az = keys.get("azure") or {}
    if not az.get("endpoint") or not az.get("key"):
        return None
    return az


def _fetch(image_path: str, keys_path: Path) -> tuple[list[dict], float] | None:
    """上传图片并等结果，返回 (行列表, 缩放比)。"""
    az = _cfg(keys_path)
    if not az:
        return None
    img = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    scale = 1.0
    data = None
    for edge in (2400, 2000, 1600, 1200):
        s = min(1.0, edge / max(h, w))
        small = cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))),
                           interpolation=cv2.INTER_AREA) if s < 1 else img
        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok:
            continue
        if len(buf) <= MAX_BYTES:
            data, scale = buf.tobytes(), s
            break
    if data is None:
        return None

    base = az["endpoint"].rstrip("/")
    headers = {"Ocp-Apim-Subscription-Key": az["key"],
               "Content-Type": "application/octet-stream"}
    try:
        req = urllib.request.Request(base + API, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=90) as r:
            op = r.headers.get("Operation-Location")
        if not op:
            return None
        deadline = time.time() + 30
        g = None
        while time.time() < deadline:
            time.sleep(0.35)
            q = urllib.request.Request(op, headers={"Ocp-Apim-Subscription-Key": az["key"]})
            with urllib.request.urlopen(q, timeout=30) as r:
                g = json.loads(r.read().decode("utf-8"))
            if g.get("status") == "succeeded":
                break
            if g.get("status") == "failed":
                return None
        if not g or g.get("status") != "succeeded":
            return None
        return g["analyzeResult"]["readResults"][0]["lines"], scale
    except Exception:  # noqa: BLE001
        return None


def _box(bb: list, scale: float) -> tuple[int, int, int, int] | None:
    if len(bb) < 8:
        return None
    xs = [bb[i] / scale for i in (0, 2, 4, 6)]
    ys = [bb[i] / scale for i in (1, 3, 5, 7)]
    return (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))


def line_boxes(image_path: str, keys_path: Path) -> list[tuple[int, int, int, int]] | None:
    """返回原图坐标系下的行框列表；失败返回 None（调用方退回均分）。"""
    got = _fetch(image_path, keys_path)
    if not got:
        return None
    lines, scale = got
    out = [b for b in (_box(ln.get("boundingBox") or [], scale) for ln in lines) if b]
    return out or None


def line_chars(image_path: str, keys_path: Path) -> list[dict] | None:
    """返回 [{'text': 行文本, 'chars': [(字, (x0,y0,x1,y1)), ...]}]；失败返回 None。

    一个 word 里可能有两三个字，按字数在 word 框里等分。
    """
    got = _fetch(image_path, keys_path)
    if not got:
        return None
    lines, scale = got
    out = []
    for ln in lines:
        words = ln.get("words") or []
        chars = []
        for wd in words:
            t = wd.get("text") or ""
            b = _box(wd.get("boundingBox") or [], scale)
            if not t or not b:
                continue
            if len(t) == 1:
                chars.append((t, b))
                continue
            x0, y0, x1, y1 = b
            step = (x1 - x0) / len(t)
            for k, ch in enumerate(t):
                chars.append((ch, (int(x0 + k * step), y0, int(x0 + (k + 1) * step), y1)))
        if chars:
            out.append({"text": "".join(c[0] for c in chars), "chars": chars})
    return out or None


def fit_lines(lines: list[dict], n: int) -> list[dict] | None:
    """把 Azure 的行数对齐到 OCR 行数：多就合并相邻两行，少就按字数劈开最长的一行。"""
    if not lines or n <= 0:
        return None
    lines = sorted(lines, key=lambda ln: min(c[1][1] for c in ln["chars"]))

    def y0(ln):
        return min(c[1][1] for c in ln["chars"])

    def y1(ln):
        return max(c[1][3] for c in ln["chars"])

    while len(lines) > n:
        gaps = [(y0(lines[i + 1]) - y1(lines[i]), i) for i in range(len(lines) - 1)]
        _, i = min(gaps)
        merged = {"text": lines[i]["text"] + lines[i + 1]["text"],
                  "chars": sorted(lines[i]["chars"] + lines[i + 1]["chars"], key=lambda c: c[1][0])}
        lines[i:i + 2] = [merged]
    while len(lines) < n:
        i = max(range(len(lines)), key=lambda k: len(lines[k]["chars"]))
        cs = lines[i]["chars"]
        if len(cs) < 2:
            break
        mid = len(cs) // 2
        a = {"text": "".join(c[0] for c in cs[:mid]), "chars": cs[:mid]}
        b = {"text": "".join(c[0] for c in cs[mid:]), "chars": cs[mid:]}
        lines[i:i + 1] = [a, b]
    return lines


def fit_count(boxes: list[tuple[int, int, int, int]], n: int) -> list[tuple[int, int, int, int]] | None:
    """Azure 的行数和 OCR 行数常常差一两行：多了就合并挨得最近的两行，少了就劈开最高的一行。"""
    if not boxes or n <= 0:
        return None
    boxes = sorted(boxes, key=lambda b: (b[1] + b[3]) / 2)
    while len(boxes) > n:
        gaps = [(boxes[i + 1][1] - boxes[i][3], i) for i in range(len(boxes) - 1)]
        _, i = min(gaps)
        a, b = boxes[i], boxes[i + 1]
        boxes[i:i + 2] = [(min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))]
    while len(boxes) < n:
        i = max(range(len(boxes)), key=lambda k: boxes[k][3] - boxes[k][1])
        x0, y0, x1, y1 = boxes[i]
        mid = (y0 + y1) // 2
        boxes[i:i + 1] = [(x0, y0, x1, mid), (x0, mid, x1, y1)]
    return boxes

def _line_text(ln: dict) -> str:
    return "".join(c[0] for c in ln.get("chars") or [])


def match_lines(ocr_lines: list[str], az_lines: list[dict]) -> list[list[int]] | None:
    """按文字相似度把 Azure 行对到识别行上——不能按序号对。

    实测第 1 页：Azure 把「Date: … Page:」拆成两行，于是它比识别结果多一行，
    按序号对会让后面所有行整体错开一行，框全压到上一行去。
    这里做一次 DP：能对上就 1:1（代价 = 1 - 相似度），对不上就跳过某一边。
    """
    if not ocr_lines or not az_lines:
        return None
    n, m = len(ocr_lines), len(az_lines)
    skip = 0.55
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = dp[i - 1][0] + skip
        back[i][0] = "up"
    for j in range(1, m + 1):
        dp[0][j] = dp[0][j - 1] + skip
        back[0][j] = "left"
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            from difflib import SequenceMatcher
            r = SequenceMatcher(None, ocr_lines[i - 1], _line_text(az_lines[j - 1])).ratio()
            # 完全不像就别硬配（否则会挑到随便一行），让 DP 去跳过
            match = dp[i - 1][j - 1] + ((1.0 - r) if r >= 0.2 else 9.0)
            up = dp[i - 1][j] + skip
            left = dp[i][j - 1] + skip
            best, op = match, "match"
            if up < best:
                best, op = up, "up"
            if left < best:
                best, op = left, "left"
            dp[i][j], back[i][j] = best, op
    groups: list[list[int]] = [[] for _ in range(n)]
    i, j = n, m
    while i > 0 or j > 0:
        op = back[i][j] if (i > 0 or j > 0) else None
        if op == "match":
            groups[i - 1] = [j - 1]
            i, j = i - 1, j - 1
        elif op == "up":
            i -= 1
        elif op == "left":
            j -= 1
        else:
            break
    hit = sum(1 for g in groups if g)
    if hit < 0.7 * n:
        return None
    return groups


def merge_groups(az_lines: list[dict], groups: list[list[int]]) -> list[dict]:
    """把每组里的 Azure 字框按 x 排序拼成一行。

    没对上的行（比如被 OCR 截断的短行）没有 Azure 字框，就按前后两行的位置
    插一条假的行带出来——总比整页退回均分强。
    """
    out = []
    for g in groups:
        chars: list[tuple] = []
        for k in g:
            chars.extend(az_lines[k].get("chars") or [])
        chars.sort(key=lambda c: c[1][0])
        out.append({"chars": chars})

    def band_of(ln: dict) -> tuple[float, float] | None:
        cs = ln.get("chars") or []
        if not cs:
            return None
        return (sum(c[1][1] for c in cs) / len(cs), sum(c[1][3] for c in cs) / len(cs))

    for i, ln in enumerate(out):
        if ln.get("chars"):
            continue
        prev = next((band_of(out[k]) for k in range(i - 1, -1, -1) if band_of(out[k])), None)
        nxt = next((band_of(out[k]) for k in range(i + 1, len(out)) if band_of(out[k])), None)
        if prev and nxt:
            ln["band"] = ((prev[0] + nxt[0]) / 2, (prev[1] + nxt[1]) / 2)
        elif prev:
            ln["band"] = (prev[0] + 60, prev[1] + 60)
        elif nxt:
            ln["band"] = (nxt[0] - 60, nxt[1] - 60)
    return out
