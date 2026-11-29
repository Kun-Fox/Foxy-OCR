"""把一张照片变成可校对的一页：OCR → 版面切分 → 存库。"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from . import azlayout, config, db, layout, ocr
from .config import CACHE_DIR  # noqa: F401  （保持对外接口不变）

DATE_RE = re.compile(r"(20\d{2})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})")


def parse_date(lines: list[str]) -> str:
    """从页首几行里找 'Date: 2023.1.29' 这样的日期。"""
    for ln in lines[:4]:
        m = DATE_RE.search(ln)
        if m:
            y, mo, d = (int(x) for x in m.groups())
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
    return ""


def page_image_path(page_id: str) -> Path:
    return CACHE_DIR / f"{page_id}.jpg"


def import_one(book_id: str, src: str, page_no: int, progress=None) -> str:
    """导入一张照片，返回 page_id。"""
    src_path = Path(src)
    pid = db.add_page(book_id, page_no, str(src_path), src=str(src_path.resolve()))
    return process_page(pid, src, progress)


def _page_layout(src_path: Path, out: Path, lines: list[str], progress=None) -> dict:
    """渲染页面 → 尽量拿 Azure 的行框/逐字框 → 切行切字。"""
    gray, ok = layout.render_page(str(src_path), str(out))
    boxes = None
    ref_chars = None
    warn = ""
    if config.azure_cfg() and db.get_setting("azure_boxes", "1") == "1":
        if progress:
            progress("取行框…")
        lines_az = azlayout.line_chars(str(out), config.DEFAULT_KEYS)
        if lines_az:
            # Azure 行数明显多于识别行数：多半是模型写到一半停了（漏行），记一笔让人去看
            if len(lines_az) > len(lines) * 1.3:
                warn = f"可能漏行：Azure 切出 {len(lines_az)} 行，识别只出 {len(lines)} 行"
            # 行数常差一两行：先把 Azure 的行合并/劈开对齐，逐字框也跟着合并
            if len(lines_az) != len(lines):
                if abs(len(lines_az) - len(lines)) <= max(3, len(lines) // 4):
                    lines_az = azlayout.fit_lines(lines_az, len(lines))
                else:
                    lines_az = None
            if lines_az:
                boxes = [(min(c[1][0] for c in ln["chars"]),
                          min(c[1][1] for c in ln["chars"]),
                          max(c[1][2] for c in ln["chars"]),
                          max(c[1][3] for c in ln["chars"])) for ln in lines_az]
                # 合并/劈开之后可能出现「一条带盖了两三行」的怪东西，那说明对齐错了；
                # 这种页宁可用均分，也别把字塞进错误的行。
                hs = sorted(b[3] - b[1] for b in boxes)
                med = hs[len(hs) // 2]
                if med <= 0 or hs[-1] > 1.7 * med:
                    boxes = None
                    ref_chars = None
            # 逐字框只借它的横向边界（比均分准）；整框都信要手动开 azure_char_boxes
            # 想关掉横向锚点就设 azure_xsplit=0
            if db.get_setting("azure_xsplit", "1") == "1":
                ref_chars = lines_az or None
    ref_full = db.get_setting("azure_char_boxes", "0") == "1"
    page = layout.split_page(gray, str(out), ok, lines, boxes, ref_chars, ref_full)
    if warn:
        page["warn"] = warn
    return page


def process_page(pid: str, src: str, progress=None) -> str:
    """对已经建好的页做 OCR + 版面切分；失败时回滚这一页。"""
    src_path = Path(src)
    out = page_image_path(pid)
    try:
        if progress:
            progress(f"{src_path.name}: 识别中…")
        lines = ocr.transcribe(str(src_path))
        page = _page_layout(src_path, out, lines, progress)
        save_layout(pid, page, engine="qwen3.5-ocr", date=parse_date(lines))
    except Exception:
        # 失败就回滚，避免书目里出现一张空页
        db.delete_page(pid)
        out.unlink(missing_ok=True)
        raise
    return pid


def save_layout(pid: str, page: dict, engine: str = "", date: str = "") -> None:
    chars = []
    for li, ln in enumerate(page["lines"]):
        for c in ln["chars"]:
            chars.append({"t": c["t"], "x0": c["x0"], "x1": c["x1"],
                          "y0": c.get("y0", ln["y0"]), "y1": c.get("y1", ln["y1"]),
                          "line": li, "st": "ok"})
    lines = [{"y0": ln["y0"], "y1": ln["y1"], "x0": ln["x0"], "x1": ln["x1"]}
             for ln in page["lines"]]
    db.save_page(pid, lines=lines, chars=chars, engine=engine, date=date)
    warn = page.get("warn")
    if warn:
        old = db.load_page(pid)["note"] or ""
        if warn not in old:
            db.save_page(pid, note=(old + ("\n" if old else "") + warn).strip())


def redo_ocr(pid: str, progress=None) -> None:
    page = db.load_page(pid)
    if not page:
        return
    if progress:
        progress("重新识别中…")
    lines = ocr.transcribe(page["image_path"])
    out = page_image_path(pid)
    p = _page_layout(Path(page["image_path"]), out, lines, progress)
    save_layout(pid, p, engine="qwen3.5-ocr", date=parse_date(lines))


def crop_char(image_path: str, ch: dict, out_path: str, pad: int = 4) -> str:
    img = layout.imread_color(image_path)
    h, w = img.shape[:2]
    x0 = max(0, int(ch["x0"]) - pad)
    x1 = min(w, int(ch["x1"]) + pad)
    y0 = max(0, int(ch["y0"]) - pad)
    y1 = min(h, int(ch["y1"]) + pad)
    if x1 <= x0 or y1 <= y0:
        return ""
    crop = img[y0:y1, x0:x1]
    # 行带比字高不少，入库前把没笔迹的白边裁掉，字库里才对得整齐
    crop = _trim_ink(crop)
    ok, buf = cv2.imencode(".png", crop, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        return ""
    Path(out_path).write_bytes(buf.tobytes())
    return out_path


def _trim_ink(crop):
    """按笔画把四周的白边裁掉。

    框高是整条行带的，上下常混进隔壁行的笔画；所以先只留「以最密那行为中心、
    上下连续有墨」的那一段，再在段内按列收边。
    """
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ink = (g < 120).astype("uint8")
    if ink.sum() < 20:
        return crop
    prof = ink.sum(axis=1)
    peak = int(np.argmax(prof))
    if prof[peak] < 3:
        return crop
    th = max(2, prof[peak] * 0.25)
    top = peak
    gap = 0
    while top - 1 >= 0:
        if prof[top - 1] >= th:
            top -= 1
            gap = 0
        elif gap < 2:
            gap += 1
            top -= 1
        else:
            break
    bot = peak
    gap = 0
    while bot + 1 < ink.shape[0]:
        if prof[bot + 1] >= th:
            bot += 1
            gap = 0
        elif gap < 2:
            gap += 1
            bot += 1
        else:
            break
    band = ink[top:bot + 1]
    cols = np.nonzero(band.sum(axis=0))[0]
    if len(cols) < 3:
        return crop
    x0, x1 = max(0, cols[0] - 2), min(crop.shape[1], cols[-1] + 3)
    y0, y1 = max(0, top - 2), min(crop.shape[0], bot + 3)
    if y1 - y0 < 6 or x1 - x0 < 6:
        return crop
    return crop[y0:y1, x0:x1]


def crop_region(image_path: str, box: tuple[int, int, int, int], out_path: str) -> str:
    img = layout.imread_color(image_path)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    x0, x1 = max(0, min(x0, w)), max(0, min(x1, w))
    y0, y1 = max(0, min(y0, h)), max(0, min(y1, h))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return ""
    ok, buf = cv2.imencode(".png", img[y0:y1, x0:x1])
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
