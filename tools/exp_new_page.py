"""用「当前库里的新图」重跑一次字框对照：Azure / qwen3-vl-plus / 现有库里的框。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE / "tools"))

from foxy import db, pipeline  # noqa: E402
import exp_qwen_boxes as Q  # noqa: E402
from foxy import azlayout  # noqa: E402
from foxy.config import KEYS_PATH  # noqa: E402

OUT = BASE / "data"


def ink_mask(p: Path) -> np.ndarray:
    g = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    return (g < max(90, int(np.percentile(g, 12)))).astype(np.uint8)


def metrics(boxes, ink):
    if not boxes:
        return {"n": 0}
    m = np.zeros_like(ink)
    cov, ar = [], []
    for x0, y0, x1, y1 in boxes:
        a = max(1.0, (x1 - x0) * (y1 - y0))
        cov.append(float(ink[int(y0):int(y1), int(x0):int(x1)].sum()) / a)
        ar.append(a)
        cv2.rectangle(m, (int(x0), int(y0)), (int(x1), int(y1)), 1, -1)
    ar = np.array(ar)
    med = float(np.median(ar)) or 1.0
    return {
        "n": len(cov),
        "cov_med": round(float(np.median(cov)), 3),
        "empty": round(float(np.mean([c < 0.03 for c in cov])), 3),
        "huge": round(float((ar > med * 4).mean()), 3),
        "recall": round(float((ink & m).sum()) / max(1, int(ink.sum())), 3),
        "area_med": int(med),
    }


def draw(p: Path, boxes, out: Path):
    img = cv2.imread(str(p))
    for x0, y0, x1, y1 in boxes:
        cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), (0, 0, 255), 2)
    cv2.imwrite(str(out), img)


def main():
    page = [p for p in db.pages_of(db.books()[0]["id"]) if p["page_no"] == 1][0]
    src = Path(pipeline.page_image_path(page["id"]))
    print("page image", src)

    ink = ink_mask(src)

    az = []
    for ln in azlayout.line_chars(str(src), KEYS_PATH) or []:
        for _ch, b in ln.get("chars") or []:
            az.append(tuple(float(v) for v in b[:4]))
    print("azure", metrics(az, ink))

    pil = Image.open(src).convert("RGB")
    W, H = pil.size
    step = H // 3
    qb = []
    for i in range(3):
        y0 = max(0, i * step - 40)
        y1 = min(H, (i + 1) * step + 40)
        crop = pil.crop((0, y0, W, y1))
        ch = y1 - y0
        for x0, cy0, x1, cy1 in Q.ask(crop):
            qb.append((round(x0 * W / 1000), round(y0 + cy0 * ch / 1000),
                       round(x1 * W / 1000), round(y0 + cy1 * ch / 1000)))
    print("qwen", metrics(qb, ink))

    cur = [(float(c["x0"]), float(c["y0"]), float(c["x1"]), float(c["y1"]))
           for c in db.load_page(page["id"])["chars"] if c.get("x1", 0) > c.get("x0", 0)]
    print("current", metrics(cur, ink))

    draw(src, az, OUT / "new_azure.jpg")
    draw(src, qb, OUT / "new_qwen.jpg")
    draw(src, cur, OUT / "new_current.jpg")

    items = [("新图", src), ("Azure", OUT / "new_azure.jpg"),
             ("qwen3-vl-plus", OUT / "new_qwen.jpg"), ("库里现在的框", OUT / "new_current.jpg")]
    PW, pad, lab = 640, 10, 40
    imgs = []
    for name, p in items:
        im = Image.open(p).convert("RGB")
        h = round(im.height * PW / im.width)
        imgs.append((name, im.resize((PW, h))))
    Hc = max(i.height for _, i in imgs) + lab
    canvas = Image.new("RGB", (pad + (PW + pad) * len(imgs), Hc + pad), "white")
    d = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 22)
    except Exception:  # noqa: BLE001
        font = ImageFont.load_default()
    x = pad
    for name, im in imgs:
        d.text((x + 6, 6), name, fill=(0, 0, 0), font=font)
        canvas.paste(im, (x, lab))
        x += PW + pad
    canvas.save(OUT / "new_compare.jpg", quality=90)
    print("saved", OUT / "new_compare.jpg", canvas.size)


if __name__ == "__main__":
    main()
