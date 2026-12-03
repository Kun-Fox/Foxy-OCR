"""对照实验：让 VLM 直接输出「每个字的框」，和现在的均分框比质量（不看文字准确率）。

指标全部基于墨迹：
- 覆盖率：框内墨迹像素 / 框面积（越高说明框贴着笔画，不是框着空气）
- 空框率：框内几乎没有墨迹的比例（越低越好）
- 墨迹召回：被框覆盖到的墨迹像素 / 全页墨迹（越高越好）
- 巨框率：面积超过中位数 4 倍的框（越低越好）
"""
from __future__ import annotations

import base64
import io
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image, ImageOps

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
from foxy.config import KEYS_PATH  # noqa: E402

IMG = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / "data" / "p1.jpg"
OUT = BASE / "data"
KEYS = json.loads(KEYS_PATH.read_text(encoding="utf-8"))

PROMPT = """这是一页手写中文。请找出页面上每一个手写汉字，输出每个字的边界框。
只框手写的字，不要框印刷体表头（Date/Page）、横线、页码。
坐标用 0-1000 的归一化整数，格式严格如下，不要任何解释：
{"chars":[{"x0":120,"y0":80,"x1":180,"y1":140}, ...]}"""


def b64(path: Path, max_edge: int = 1500) -> str:
    im = Image.open(path)
    im = ImageOps.exif_transpose(im).convert("RGB")
    w, h = im.size
    s = min(1.0, max_edge / max(w, h))
    if s < 1.0:
        im = im.resize((int(w * s), int(h * s)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def parse_boxes(text: str) -> list[tuple[float, float, float, float]]:
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except Exception:
        return []
    out = []
    for c in data.get("chars", []):
        try:
            out.append((float(c["x0"]), float(c["y0"]), float(c["x1"]), float(c["y1"])))
        except Exception:
            continue
    return out


def call_qwen(img_b: str) -> str:
    cfg = KEYS["qwen"]
    for model in ("qwen3-vl-plus",):
        payload = {"model": model, "temperature": 0.01, "max_tokens": 8000, "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img_b}},
            {"type": "text", "text": PROMPT}]}]}
        r = requests.post(cfg["base_url"].rstrip("/") + "/chat/completions", json=payload,
                          headers={"Authorization": f"Bearer {cfg['key']}"}, timeout=600)
        if r.status_code == 200:
            j = r.json()
            print("qwen model", model)
            return j["choices"][0]["message"]["content"]
        print("qwen", model, r.status_code, r.text[:160])
    return ""


def call_gemini(img_b: str) -> str:
    cfg = KEYS["gemini"]
    url = (cfg["base_url"].rstrip("/") + f"/models/{cfg['model']}:generateContent?key={cfg['key']}")
    payload = {"contents": [{"parts": [
        {"text": PROMPT},
        {"inline_data": {"mime_type": "image/jpeg", "data": img_b}}]}],
        "generationConfig": {"temperature": 0.01}}
    r = requests.post(url, json=payload, timeout=600)
    if r.status_code != 200:
        print("gemini", r.status_code, r.text[:200])
        return ""
    j = r.json()
    print("gemini model", cfg["model"])
    return j["candidates"][0]["content"]["parts"][0]["text"]


def ink_mask(path: Path) -> np.ndarray:
    g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    thr = int(np.percentile(g, 12))
    ink = (g < max(90, thr)).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    return ink


def metrics(boxes, ink, W, H):
    if not boxes:
        return {"n": 0}
    m = np.zeros_like(ink)
    cov, areas, empty = [], [], 0
    for x0, y0, x1, y1 in boxes:
        a = (x1 - x0) * (y1 - y0)
        if a <= 0:
            continue
        sub = ink[int(y0):int(y1), int(x0):int(x1)]
        c = float(sub.sum()) / a
        cov.append(c)
        areas.append(a)
        if c < 0.03:
            empty += 1
        cv2.rectangle(m, (int(x0), int(y0)), (int(x1), int(y1)), 1, -1)
    areas = np.array(areas) if areas else np.array([0])
    med = float(np.median(areas)) or 1.0
    covered = float((ink & m).sum()) / max(1, int(ink.sum()))
    return {
        "n": len(cov),
        "cov_med": round(float(np.median(cov)), 3),
        "empty": round(empty / max(1, len(cov)), 3),
        "huge": round(float((areas > med * 4).mean()), 3),
        "ink_recall": round(covered, 3),
        "area_med": int(med),
    }


def draw(path: Path, boxes, out: Path, color=(0, 0, 255)):
    img = cv2.imread(str(path))
    for x0, y0, x1, y1 in boxes:
        cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), color, 2)
    cv2.imwrite(str(out), img)


def main():
    ink = ink_mask(IMG)
    H, W = ink.shape
    img_b = b64(IMG)
    res = {}

    for name, fn in (("qwen", call_qwen), ("gemini", call_gemini)):
        try:
            txt = fn(img_b)
        except Exception as e:  # noqa: BLE001
            print(name, "error", e)
            continue
        raw = parse_boxes(txt or "")
        boxes = [(x0 * W / 1000, y0 * H / 1000, x1 * W / 1000, y1 * H / 1000) for x0, y0, x1, y1 in raw]
        res[name] = boxes
        print(name, "boxes", len(boxes))
        if boxes:
            draw(IMG, boxes, OUT / f"exp_{name}.jpg")
        (OUT / f"exp_{name}.json").write_text(json.dumps(raw), encoding="utf-8")

    for k, v in res.items():
        print(k, metrics(v, ink, W, H))


if __name__ == "__main__":
    main()
