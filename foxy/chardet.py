"""可选的字级框检测：用自己训练的小 YOLO 模型找“每个字一个框”。

和 det.py 一样走子进程：模型和 ultralytics 装在一个单独的 Python 里（D:\\yolo_env），
不塞进 exe。没有模型文件就当没这功能，上层退回投影切字。

训练与导出见 tools/export_yolo.py、tools/train_chars.py。
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

_CANDIDATES = [
    os.environ.get("FOXY_YOLO_PYTHON", ""),
    r"D:\yolo_env\Scripts\python.exe",
]

_SNIPPET = r"""
import json, sys
from ultralytics import YOLO
model_path, image_path, conf = sys.argv[1], sys.argv[2], float(sys.argv[3])
m = YOLO(model_path)
res = m.predict(image_path, conf=conf, imgsz=1024, verbose=False)
boxes = []
for r in res:
    for b in r.boxes:
        x0, y0, x1, y1 = [float(v) for v in b.xyxy[0].tolist()]
        boxes.append([x0, y0, x1, y1, float(b.conf[0])])
print(json.dumps(boxes))
"""


def python_path() -> str | None:
    for c in _CANDIDATES:
        if c and Path(c).exists():
            return c
    return None


def available(model_path: str | None) -> bool:
    return bool(model_path) and Path(model_path).exists() and python_path() is not None


def char_boxes(image_path: str, model_path: str, conf: float = 0.25,
               timeout: int = 300) -> list[tuple[int, int, int, int]] | None:
    """返回字框（像素坐标，按 x 排序）；不可用时返回 None。"""
    if not available(model_path):
        return None
    py = python_path()
    try:
        out = subprocess.run(
            [py, "-c", _SNIPPET, str(model_path), image_path, str(conf)],
            capture_output=True, text=True, timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    if out.returncode != 0:
        return None
    for line in reversed(out.stdout.strip().splitlines()):
        line = line.strip()
        if not line.startswith("["):
            continue
        try:
            raw = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        boxes = [(int(b[0]), int(b[1]), int(b[2]), int(b[3])) for b in raw if len(b) >= 4]
        return sorted(boxes, key=lambda b: (round((b[1] + b[3]) / 2, -1), b[0])) or None
    return None


def group_lines(boxes: list[tuple[int, int, int, int]]) -> list[list[tuple[int, int, int, int]]]:
    """把字框按纵向重叠分行（模型只给字框，行要自己归）。"""
    rows: list[list[tuple[int, int, int, int]]] = []
    for b in sorted(boxes, key=lambda b: (b[1] + b[3]) / 2):
        cy = (b[1] + b[3]) / 2
        for row in rows:
            ry = sum((r[1] + r[3]) / 2 for r in row) / len(row)
            if abs(cy - ry) < 0.5 * max(1, (b[3] - b[1])):
                row.append(b)
                break
        else:
            rows.append([b])
    for row in rows:
        row.sort(key=lambda b: b[0])
    return rows
