"""可选的本地行检测：借 PaddleOCR 的检测模型找行框（只跑 det，不跑识别）。

为什么单独放一个解释器：Paddle 装进来要几百 MB，塞进打包好的 exe 不划算，
所以这里用子进程调用一个已经装好 Paddle 的 Python。找不到就当没这功能，
上层会退回 Azure 行框或均分。
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

_CANDIDATES = [
    os.environ.get("FOXY_DET_PYTHON", ""),
    r"D:\ocr_env\Scripts\python.exe",
]

_SNIPPET = r"""
import json, sys
import numpy as np
from paddleocr import PaddleOCR

path = sys.argv[1]
ocr = PaddleOCR(use_doc_orientation_classify=False, use_doc_unwarping=False,
                use_textline_orientation=False, lang="ch")
res = ocr.predict(path)
polys = res[0]["dt_polys"]
boxes = []
for p in polys:
    xs = [float(pt[0]) for pt in p]
    ys = [float(pt[1]) for pt in p]
    boxes.append([min(xs), min(ys), max(xs), max(ys)])
print(json.dumps(boxes))
"""


def cluster_lines(boxes: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """检测框常把一行切成两三段（或把两行并成一段），按纵向重叠聚成文本行。"""
    groups: list[list[int]] = []
    for x0, y0, x1, y1 in sorted(boxes, key=lambda b: (b[1] + b[3]) / 2):
        for g in groups:
            ov = min(y1, g[3]) - max(y0, g[1])
            if ov > 0.5 * min(y1 - y0, g[3] - g[1]):
                g[0] = min(g[0], x0); g[1] = min(g[1], y0)
                g[2] = max(g[2], x1); g[3] = max(g[3], y1)
                break
        else:
            groups.append([x0, y0, x1, y1])
    return [tuple(g) for g in groups]


def python_path() -> str | None:
    for c in _CANDIDATES:
        if c and Path(c).exists():
            return c
    return None


def line_boxes(image_path: str, timeout: int = 120) -> list[tuple[int, int, int, int]] | None:
    py = python_path()
    if not py:
        return None
    try:
        out = subprocess.run([py, "-c", _SNIPPET, image_path],
                             capture_output=True, text=True, timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    if out.returncode != 0:
        return None
    text = out.stdout.strip().splitlines()
    for line in reversed(text):
        line = line.strip()
        if not line.startswith("["):
            continue
        try:
            raw = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        boxes = [(int(b[0]), int(b[1]), int(b[2]), int(b[3])) for b in raw if len(b) == 4]
        return boxes or None
    return None
