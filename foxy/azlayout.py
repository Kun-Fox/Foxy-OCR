"""用 Azure Read 的版面分析取「每一行文字的框」。

只拿行框、不拿它的字——它的中文识别比 qwen 差不少，但行切分很准，
正好补上「均分行带总是偏半行」的短板。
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
        keys = json.loads(keys_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    az = keys.get("azure") or {}
    if not az.get("endpoint") or not az.get("key"):
        return None
    return az


def line_boxes(image_path: str, keys_path: Path) -> list[tuple[int, int, int, int]] | None:
    """返回原图坐标系下的行框列表；失败返回 None（调用方退回均分）。"""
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
        # 轮询要快：一页最多等 30 秒，但绝大多数 0.5~1.5 秒就出结果
        deadline = time.time() + 30
        while time.time() < deadline:
            time.sleep(0.35)
            q = urllib.request.Request(op, headers={"Ocp-Apim-Subscription-Key": az["key"]})
            with urllib.request.urlopen(q, timeout=30) as r:
                g = json.loads(r.read().decode("utf-8"))
            if g.get("status") == "succeeded":
                break
            if g.get("status") == "failed":
                return None
        else:
            return None
        lines = g["analyzeResult"]["readResults"][0]["lines"]
    except Exception:  # noqa: BLE001
        return None

    out = []
    for ln in lines:
        bb = ln.get("boundingBox") or []
        if len(bb) < 8:
            continue
        xs = [bb[i] / scale for i in (0, 2, 4, 6)]
        ys = [bb[i] / scale for i in (1, 3, 5, 7)]
        out.append((int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))))
    return out or None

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
