"""用墨迹指标量化「OCR 自带的字框」到底有多差；对照组是现在的均分框。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
from foxy import azlayout  # noqa: E402
from foxy.config import KEYS_PATH  # noqa: E402

IMG = BASE / "data" / "p1.jpg"
UNIFORM = Path(sys.argv[1]) if len(sys.argv) > 1 else None   # 均分框 json


def ink_mask(path: Path) -> np.ndarray:
    g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    return (g < max(90, int(np.percentile(g, 12)))).astype(np.uint8)


def metrics(boxes, ink):
    if not boxes:
        return {"n": 0}
    m = np.zeros_like(ink)
    cov, areas, empty = [], [], 0
    for x0, y0, x1, y1 in boxes:
        a = max(1.0, (x1 - x0) * (y1 - y0))
        sub = ink[int(y0):int(y1), int(x0):int(x1)]
        c = float(sub.sum()) / a
        cov.append(c)
        areas.append(a)
        if c < 0.03:
            empty += 1
        cv2.rectangle(m, (int(x0), int(y0)), (int(x1), int(y1)), 1, -1)
    areas = np.array(areas)
    med = float(np.median(areas)) or 1.0
    comp, zero, multi = [], 0, 0
    n_lab, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    for x0, y0, x1, y1 in boxes:
        sub = lab[int(y0):int(y1), int(x0):int(x1)]
        ids = np.unique(sub)
        k = sum(1 for i in ids if 0 < i < n_lab and stats[i, cv2.CC_STAT_AREA] >= 25)
        comp.append(k)
        zero += (k == 0)
        multi += (k >= 2)
    return {
        "blob_med": int(np.median(comp)) if comp else 0,
        "blob_zero": round(zero / max(1, len(comp)), 3),
        "blob_multi": round(multi / max(1, len(comp)), 3),
        "n": len(cov),
        "cov_med": round(float(np.median(cov)), 3),
        "empty": round(empty / len(cov), 3),
        "huge": round(float((areas > med * 4).mean()), 3),
        "ink_recall": round(float((ink & m).sum()) / max(1, int(ink.sum())), 3),
        "area_med": int(med),
    }


def draw(boxes, out):
    img = cv2.imread(str(IMG))
    for x0, y0, x1, y1 in boxes:
        cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), (0, 0, 255), 2)
    cv2.imwrite(str(out), img)


def main():
    ink = ink_mask(IMG)
    print("ink px", int(ink.sum()))

    az_lines = azlayout.line_chars(str(IMG), KEYS_PATH) or []
    az = []
    for ln in az_lines:
        for _ch, b in ln.get("chars") or []:
            az.append(tuple(float(v) for v in b[:4]))
    print("azure chars", len(az))
    if az:
        print("azure", metrics(az, ink))
        draw(az, BASE / "data" / "exp_azure.jpg")

    if UNIFORM and UNIFORM.exists():
        raw = json.loads(UNIFORM.read_text(encoding="utf-8"))
        u = [tuple(float(v) for v in b) for b in raw]
        print("uniform", metrics(u, ink))
        draw(u, BASE / "data" / "exp_uniform.jpg")


if __name__ == "__main__":
    main()
