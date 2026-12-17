"""本地单类字框检测。独立 YOLO 环境运行，主程序只接收像素坐标与分数。"""
from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path


def python_path():
    for c in (os.getenv("FOXY_YOLO_PYTHON"), r"D:\yolo_env\Scripts\python.exe"):
        if c and Path(c).is_file():
            return c
    return None


def available(model_path):
    return bool(model_path and Path(model_path).is_file() and python_path())


def positions(length, side):
    span = max(0, length - side)
    steps = max(1, math.ceil(span / (side * 0.72)))
    return sorted({round(span * i / steps) for i in range(steps + 1)})


def suppress(boxes):
    """跨切片去重，优先保留高分的完整框。"""
    kept = []
    for a, b, c, d, score in sorted(boxes, key=lambda x: -x[4]):
        area = (c-a)*(d-b)
        if area <= 0:
            continue
        for l, t, r, bot, _ in kept:
            inter = max(0, min(c, r)-max(a, l))*max(0, min(d, bot)-max(b, t))
            other = (r-l)*(bot-t)
            if inter > .55*min(area, other):
                break
        else:
            kept.append((a, b, c, d, score))
    return kept


def predict(model, image_path, conf):
    import cv2
    import numpy as np
    im = cv2.imdecode(np.fromfile(image_path, np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        raise ValueError("无法读取页面缓存")
    h, w = im.shape[:2]
    side = min(w, round(h * .25))
    offsets = [(x,y) for y in positions(h, side) for x in positions(w, side)]
    boxes = []
    for i in range(0, len(offsets), 4):
        batch = offsets[i:i+4]
        tiles = [im[y:y+side, x:x+side] for x,y in batch]
        results = model.predict(tiles, conf=conf, imgsz=512, verbose=False, max_det=500)
        for (x,y), result in zip(batch, results):
            for a,b,c,d,score,_ in result.boxes.data.cpu().tolist():
                # 内侧切边的小半个字留给相邻切片。
                margin = side*.012
                if ((x and a < margin) or (y and b < margin) or
                        (x+side < w and c > side-margin) or
                        (y+side < h and d > side-margin)):
                    continue
                boxes.append((round(x+a), round(y+b), round(x+c), round(y+d), round(score, 4)))
    return suppress(boxes)


def detect(image_path, model_path, conf=0.35, timeout=180):
    if not available(model_path):
        raise RuntimeError("请检查本地模型和 FOXY_YOLO_PYTHON 路径")
    import sys
    # 打包后源码由 spec 作为数据文件提供。
    script = Path(__file__).with_name("chardet.py")
    if getattr(sys, "frozen", False):
        script = Path(sys._MEIPASS) / "foxy" / "chardet.py"
    env = dict(os.environ, YOLO_OFFLINE="true", PYTHONUTF8="1")
    out = subprocess.run([python_path(), str(script), str(model_path), str(conf), str(image_path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=timeout, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for line in reversed(out.stdout.splitlines()):
        if out.returncode == 0 and line.startswith("FOXY_RESULT="):
            return json.loads(line.split("=", 1)[1])
    raise RuntimeError("模型推理失败，未修改本页。\n" + out.stderr[-500:])


def char_boxes(image_path, model_path, conf=0.35, timeout=180):
    return [tuple(b[:4]) for b in detect(image_path, model_path, conf, timeout)]


def group_lines(boxes):
    """从左向右追踪局部行高和倾斜度。纸面弯曲时不以全行中点作为分界。"""
    from statistics import median
    if not boxes:
        return []

    def x(b):
        return (b[0]+b[2])/2

    def y(b):
        return (b[1]+b[3])/2

    height = max(1, median(b[3]-b[1] for b in boxes))
    rows, guides = [], []
    for b in sorted(boxes, key=lambda a: (x(a), y(a), a[0], a[1])):
        candidates = []
        for i, (last_x, slope, intercept) in enumerate(guides):
            gap = x(b)-last_x
            error = abs(y(b) - (slope*x(b) + intercept))
            # 距离很远的短行即使高度相近，也不应优先吸附下一行的末字。
            if error <= height * .69:
                candidates.append((error + gap * .045, i))
        if candidates:
            idx = min(candidates)[1]
        else:
            idx = len(rows)
            rows.append([])
            guides.append(None)
        rows[idx].append(b)
        recent = rows[idx][-6:]
        slopes = [(y(a)-y(z))/(x(a)-x(z)) for j, a in enumerate(recent)
                  for z in recent[:j] if x(a)-x(z) > height*1.2]
        slope = max(-.15, min(.15, median(slopes))) if slopes else 0
        guides[idx] = x(b), slope, median(y(a)-slope*x(a) for a in recent[-4:])
    return sorted(rows, key=lambda row: median(map(y, row)))


if __name__ == "__main__":
    import sys
    os.environ["YOLO_OFFLINE"] = "true"
    from ultralytics import YOLO
    model = YOLO(sys.argv[1])
    if model.task != "detect" or len(model.names) != 1:
        raise ValueError("请选择单类别字框检测模型")
    for path in sys.argv[3:]:
        print("FOXY_RESULT=" + json.dumps(predict(model, path, float(sys.argv[2]))), flush=True)
