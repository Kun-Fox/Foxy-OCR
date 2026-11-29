"""把一张照片变成可校对的一页：OCR → 版面切分 → 存库。"""
from __future__ import annotations

from pathlib import Path

import cv2

from . import db, layout, ocr
from .config import CACHE_DIR


def page_image_path(page_id: str) -> Path:
    return CACHE_DIR / f"{page_id}.jpg"


def import_one(book_id: str, src: str, page_no: int, progress=None) -> str:
    """导入一张照片，返回 page_id。"""
    src_path = Path(src)
    pid = db.add_page(book_id, page_no, str(src_path))
    out = page_image_path(pid)
    if progress:
        progress(f"{src_path.name}: 识别中…")
    lines = ocr.transcribe(str(src_path))
    page = layout.prepare(str(src_path), str(out), lines)
    save_layout(pid, page, engine="qwen3.5-ocr")
    return pid


def save_layout(pid: str, page: dict, engine: str = "") -> None:
    chars = []
    for li, ln in enumerate(page["lines"]):
        for c in ln["chars"]:
            chars.append({"t": c["t"], "x0": c["x0"], "x1": c["x1"],
                          "y0": ln["y0"], "y1": ln["y1"], "line": li, "st": "ok"})
    lines = [{"y0": ln["y0"], "y1": ln["y1"], "x0": ln["x0"], "x1": ln["x1"]}
             for ln in page["lines"]]
    db.save_page(pid, lines=lines, chars=chars, engine=engine)


def redo_ocr(pid: str, progress=None) -> None:
    page = db.load_page(pid)
    if not page:
        return
    if progress:
        progress("重新识别中…")
    lines = ocr.transcribe(page["image_path"])
    out = page_image_path(pid)
    p = layout.prepare(page["image_path"], str(out), lines)
    save_layout(pid, p, engine="qwen3.5-ocr")


def crop_char(image_path: str, ch: dict, out_path: str, pad: int = 4) -> str:
    img = layout.imread_color(image_path)
    h, w = img.shape[:2]
    x0 = max(0, int(ch["x0"]) - pad)
    x1 = min(w, int(ch["x1"]) + pad)
    y0 = max(0, int(ch["y0"]) - pad)
    y1 = min(h, int(ch["y1"]) + pad)
    if x1 <= x0 or y1 <= y0:
        return ""
    ok, buf = cv2.imencode(".png", img[y0:y1, x0:x1], [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        return ""
    Path(out_path).write_bytes(buf.tobytes())
    return out_path


def dhash(image_path: str, size: int = 8) -> str:
    """8x8 差值哈希，用来找相似字形。"""
    import numpy as np

    img = layout.imread_gray(image_path)
    if img is None:
        return ""
    img = cv2.resize(img, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (img[:, 1:] > img[:, :-1]).flatten()
    val = 0
    for b in bits:
        val = (val << 1) | int(b)
    return f"{val:016x}"
