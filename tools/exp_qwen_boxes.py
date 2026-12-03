"""把整页切成 3 条，分别让 qwen3-vl-plus 输出逐字框，再合并回整页坐标。"""
from __future__ import annotations

import base64
import io
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image

BASE = Path(__file__).resolve().parent.parent
KEYS = json.loads(Path(r"D:\Documents\deepseek-harness\default-workspace\ocr_keys.json").read_text(encoding="utf-8"))
IMG = BASE / "data" / "p1.jpg"

PROMPT = (
    "这是手写日记的一小块。请只做「找字」这件事，不要转写整段："
    "把图中每一个手写字（含标点符号也各算一个）用矩形框标出来。"
    "输出 JSON：{\"boxes\":[{\"x0\":整数,\"y0\":整数,\"x1\":整数,\"y1\":整数}]}，"
    "坐标是相对这张图的 0-1000 归一化值，左上角 (0,0)，右下角 (1000,1000)。"
    "不要输出解释文字。"
)


def b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return base64.b64encode(buf.getvalue()).decode()


def ask(img: Image.Image, model: str = "qwen3-vl-plus") -> list[tuple[float, float, float, float]]:
    cfg = KEYS["qwen"]
    payload = {
        "model": model,
        "temperature": 0.01,
        "max_tokens": 8000,
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64(img)}},
            {"type": "text", "text": PROMPT},
        ]}],
    }
    t = time.time()
    r = requests.post(cfg["base_url"].rstrip("/") + "/chat/completions",
                      headers={"Authorization": f"Bearer {cfg['key']}"}, json=payload, timeout=600)
    dt = time.time() - t
    if r.status_code != 200:
        print("http", r.status_code, r.text[:160])
        return []
    txt = r.json()["choices"][0]["message"]["content"]
    print(f"  {dt:.1f}s tokens_out={r.json().get('usage', {}).get('completion_tokens')} len={len(txt)}")
    import re
    txt2 = txt.strip()
    if txt2.startswith("`"):
        txt2 = re.sub(r"^`[a-zA-Z]*", "", txt2)
        txt2 = txt2.replace("`", "")
    m = re.search(r"\{.*\}", txt2, re.S)
    if not m:
        print("  no json:", txt[:120])
        return []
    try:
        data = json.loads(m.group(0))
    except Exception:  # noqa: BLE001
        import re as _re
        nums = _re.findall(r"\"x\d+\"\s*:\s*\[?(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\]?", txt)
        out2 = []
        for a, b, c, d in nums:
            x0, y0, x1, y1 = (float(t) for t in (a, b, c, d))
            if x1 > x0 and y1 > y0:
                out2.append((x0, y0, x1, y1))
        return out2
    cand = data.get("boxes") if isinstance(data, dict) else None
    out = []
    if cand:
        for b in cand:
            if isinstance(b, dict):
                v = [b.get(k) for k in ("x0", "y0", "x1", "y1")]
            elif isinstance(b, (list, tuple)) and len(b) == 4:
                v = list(b)
            else:
                continue
            try:
                x0, y0, x1, y1 = (float(t) for t in v)
            except Exception:  # noqa: BLE001
                continue
            if x1 > x0 and y1 > y0:
                out.append((x0, y0, x1, y1))
    else:
        for _k, v in (data or {}).items():
            if isinstance(v, (list, tuple)) and len(v) == 4:
                try:
                    x0, y0, x1, y1 = (float(t) for t in v)
                except Exception:  # noqa: BLE001
                    continue
                if x1 > x0 and y1 > y0:
                    out.append((x0, y0, x1, y1))
    return out


def ink_mask(path: Path) -> np.ndarray:
    g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    return (g < max(90, int(np.percentile(g, 12)))).astype(np.uint8)


def metrics(boxes, ink):
    if not boxes:
        return {"n": 0}
    H, W = ink.shape
    m = np.zeros_like(ink)
    cov, areas = [], []
    for x0, y0, x1, y1 in boxes:
        a = max(1.0, (x1 - x0) * (y1 - y0))
        cov.append(float(ink[int(y0):int(y1), int(x0):int(x1)].sum()) / a)
        areas.append(a)
        cv2.rectangle(m, (int(x0), int(y0)), (int(x1), int(y1)), 1, -1)
    areas = np.array(areas)
    med = float(np.median(areas)) or 1.0
    return {
        "n": len(cov),
        "cov_med": round(float(np.median(cov)), 3),
        "empty": round(float(np.mean([c < 0.03 for c in cov])), 3),
        "huge": round(float((areas > med * 4).mean()), 3),
        "ink_recall": round(float((ink & m).sum()) / max(1, int(ink.sum())), 3),
        "area_med": int(med),
    }


def main() -> None:
    pil = Image.open(IMG).convert("RGB")
    W, H = pil.size
    strips = 3
    step = H // strips
    all_boxes: list[tuple[int, int, int, int]] = []
    for i in range(strips):
        y0 = max(0, i * step - 40)
        y1 = min(H, (i + 1) * step + 40)
        crop = pil.crop((0, y0, W, y1))
        print(f"strip {i} y={y0}-{y1} size={crop.size}")
        raw = ask(crop)
        ch = y1 - y0
        for x0, cy0, x1, cy1 in raw:
            all_boxes.append((round(x0 * W / 1000), round(y0 + cy0 * ch / 1000),
                              round(x1 * W / 1000), round(y0 + cy1 * ch / 1000)))
    print("boxes", len(all_boxes))
    ink = ink_mask(IMG)
    print("qwen3-vl-plus", metrics(all_boxes, ink))

    out = cv2.imread(str(IMG))
    for x0, y0, x1, y1 in all_boxes:
        cv2.rectangle(out, (x0, y0), (x1, y1), (0, 0, 255), 2)
    cv2.imwrite(str(BASE / "data" / "exp_qwen.jpg"), out)
    (BASE / "data" / "exp_qwen_boxes.json").write_text(json.dumps(all_boxes), encoding="utf-8")


if __name__ == "__main__":
    main()
