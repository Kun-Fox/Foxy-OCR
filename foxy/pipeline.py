"""把一张照片变成可校对的一页：OCR → 版面切分 → 存库。"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from . import azlayout, config, db, det, layout, ocr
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
                # 先按文字相似度对（Azure 偶尔把页眉拆成两行，按序号对会整体错一行）
                groups = azlayout.match_lines(lines, lines_az)
                if groups:
                    # 没对上的行会在 merge_groups 里插一条假行带，交给下面用 y 兜底
                    lines_az = azlayout.merge_groups(lines_az, groups)
                elif abs(len(lines_az) - len(lines)) <= max(3, len(lines) // 4):
                    lines_az = azlayout.fit_lines(lines_az, len(lines))
                else:
                    lines_az = None
            if lines_az:
                W = gray.shape[1]
                boxes = []
                for ln in lines_az:
                    cs = ln.get("chars") or []
                    if cs:
                        boxes.append((min(c[1][0] for c in cs), min(c[1][1] for c in cs),
                                      max(c[1][2] for c in cs), max(c[1][3] for c in cs)))
                    else:
                        y0, y1 = ln.get("band", (0, 0))
                        boxes.append((0, int(y0), W, int(y1)))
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

    if boxes is None and db.get_setting("det_boxes", "1") == "1":
        # Azure 没用上（没密钥/行数差太多）时，试一下本地的检测模型：
        # 它给的是真正的行框，比按墨迹均分准得多。
        if progress:
            progress("本地检测行框…")
        raw = det.line_boxes(str(out))
        if raw:
            fake = [{"chars": [["", (0, b[0], b[1], b[2], b[3])]], "band": (b[1], b[3])}
                    for b in raw]
            groups = azlayout.match_lines(lines, fake)
            if groups:
                fake = azlayout.merge_groups(fake, groups)
                W = gray.shape[1]
                boxes = []
                for ln in fake:
                    cs = ln.get("chars") or []
                    if cs:
                        boxes.append((min(c[1][0] for c in cs), min(c[1][1] for c in cs),
                                      max(c[1][2] for c in cs), max(c[1][3] for c in cs)))
                    else:
                        y0, y1 = ln.get("band", (0, 0))
                        boxes.append((0, int(y0), W, int(y1)))
                hs = sorted(b[3] - b[1] for b in boxes)
                med = hs[len(hs) // 2]
                if med <= 0 or hs[-1] > 2.2 * med:
                    boxes = None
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
            item = {"t": c["t"], "x0": c["x0"], "x1": c["x1"],
                    "y0": c.get("y0", ln["y0"]), "y1": c.get("y1", ln["y1"]),
                    "line": li, "st": c.get("st", "ok")}
            if c.get("punct"):
                item["punct"] = True
            if c.get("en"):
                item["en"] = True
            chars.append(item)
    lines = [{"y0": ln["y0"], "y1": ln["y1"], "x0": ln["x0"], "x1": ln["x1"],
              "text": "".join(c["t"] for c in ln["chars"])}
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


def _split_text_by_widths(text: str, widths: list[float]) -> list[str]:
    """把一整段文字按各行宽度比例切开，用来给只有文字、没有行结构的页重新配行。

    只影响框落在哪，不增删一个字——文字是准的，框来迁就文字。
    """
    total = sum(widths) or 1.0
    n = len(text)
    counts = [max(1, int(round(n * w / total))) for w in widths]
    while sum(counts) > n:
        i = counts.index(max(counts))
        if counts[i] <= 1:
            break
        counts[i] -= 1
    while sum(counts) < n:
        i = counts.index(max(counts))
        counts[i] += 1
    out, pos = [], 0
    for c in counts:
        out.append(text[pos:pos + c])
        pos += c
    if pos < n and out:
        out[-1] += text[pos:]
    return out


def _map_model_rows(lines: list[str], rows: list[list[tuple[int, int, int, int]]]):
    """把模型给的字框按行配给现有文字：数量对得上就逐字用，对不上就只借横向锚点。

    文字永远来自 lines，模型只提供“框在哪”，不会动一个字。
    """
    if not rows or len(rows) != len(lines):
        return None, None
    boxes = []
    ref = []
    for txt, row in zip(lines, rows):
        x0 = min(b[0] for b in row); y0 = min(b[1] for b in row)
        x1 = max(b[2] for b in row); y1 = max(b[3] for b in row)
        boxes.append((int(x0), int(y0), int(x1), int(y1)))
        entry = {"y0": int(y0), "y1": int(y1), "x0": int(x0), "x1": int(x1), "chars": []}
        if len(row) == len(txt):
            entry["chars"] = [(ch, (int(b[0]), int(b[1]), int(b[2]), int(b[3])))
                              for ch, b in zip(txt, row)]
        ref.append(entry)
    return boxes, ref


def relayout(pid: str, text_lines: list[str] | None = None) -> None:
    """按现有文字重排字框，绝不改字。"""
    page = db.load_page(pid)
    if not page:
        return
    cache = page_image_path(pid)
    if not Path(cache).exists():
        # 缓存渲染图可能被清掉（清理/换机/误删），从原图重新渲染一份，
        # 别让「重跑框」直接抛 FileNotFoundError。
        src = page.get("image_path") or ""
        if not src or not Path(src).exists():
            raise RuntimeError("这一页的渲染图和原图都找不到了，没法重跑框")
        layout.render_page(str(src), str(cache))
    img = layout.imread_gray(str(cache))
    stored = page.get("lines") or []
    if text_lines is not None:
        lines = [t for t in text_lines if t]
    else:
        lines = [ln.get("text", "") for ln in stored]
        if not any(lines):
            # 老数据里行只存了坐标，文字得从字框拼回来
            buf: dict[int, list[str]] = {}
            for c in page.get("chars") or []:
                buf.setdefault(int(c.get("line", 0)), []).append(c.get("t", ""))
            if stored:
                lines = ["".join(buf.get(i, [])) for i in range(len(stored))]
            else:
                lines = ["".join(v for _, v in sorted(buf.items()))]
        lines = [t for t in lines if t]
    if not lines:
        return
    whole = "".join(lines)
    ref_boxes = None
    ref_chars = None
    model = db.get_setting("char_model", "")
    if model and chardet.available(model):
        boxes = chardet.char_boxes(str(page_image_path(pid)), model)
        if boxes:
            rows = chardet.group_lines(boxes)
            ref_boxes, ref_chars = _map_model_rows(lines, rows)
            if ref_boxes:
                page_new = layout.split_page(img, str(page_image_path(pid)), True, lines,
                                             ref_boxes=ref_boxes, ref_chars=ref_chars)
                save_layout(pid, page_new, engine="char-model", date=page.get("date") or "")
                return
    # 有检测模型时行框以检测为准，再把整段文字按行宽比例分回去。
    # 这样即使这一页原来的行结构被弄坏了，也只靠文字就能重建，不用再 OCR。
    if db.get_setting("det_boxes", "1") == "1":
        raw = det.line_boxes(str(page_image_path(pid)))
        if raw:
            boxes_cl = sorted(det.cluster_lines(raw), key=lambda b: b[1])
            if boxes_cl:
                widths = [max(1, b[2] - b[0]) for b in boxes_cl]
                lines = _split_text_by_widths(whole, widths)
                ref_boxes = [(int(b[0]), int(b[1]), int(b[2]), int(b[3])) for b in boxes_cl]
    if ref_boxes is None:
        ref_boxes = [(int(ln["x0"]), int(ln["y0"]), int(ln["x1"]), int(ln["y1"])) for ln in stored]
        if len(ref_boxes) != len(lines):
            ref_boxes = None
    page_new = layout.split_page(img, str(page_image_path(pid)), True, lines,
                                 ref_boxes=ref_boxes)
    save_layout(pid, page_new, engine="relayout", date=page.get("date") or "")


def rotate_page(pid: str, deg: float) -> None:
    """把当前页整体旋转 deg 度并把角度“烘焙”进图片，字框一起转。

    眼睛看到的旋转只是视图变换，导出的裁图不会跟着转；校准水平要把角度落到图上。
    """
    page = db.load_page(pid)
    if not page or abs(deg) < 1e-6:
        return
    path = page_image_path(pid)
    img = layout.imread_color(str(path))
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    cos, sin = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(h * sin + w * cos + 0.5), int(h * cos + w * sin + 0.5)
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    out = cv2.warpAffine(img, M, (nw, nh), flags=cv2.INTER_CUBIC,
                         borderMode=cv2.BORDER_REPLICATE)
    cv2.imwrite(str(path), out, [cv2.IMWRITE_JPEG_QUALITY, 92])

    def rot(x: float, y: float) -> tuple[float, float]:
        v = M @ np.array([x, y, 1.0])
        return float(v[0]), float(v[1])

    def bbox(x0, y0, x1, y1):
        pts = [rot(x0, y0), rot(x1, y0), rot(x0, y1), rot(x1, y1)]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))

    chars = []
    for c in page["chars"]:
        cc = dict(c)
        x0, y0, x1, y1 = bbox(c["x0"], c["y0"], c["x1"], c["y1"])
        cc.update(x0=x0, y0=y0, x1=x1, y1=y1)
        chars.append(cc)
    lines = []
    for ln in page["lines"]:
        ll = dict(ln)
        x0, y0, x1, y1 = bbox(ln["x0"], ln["y0"], ln["x1"], ln["y1"])
        ll.update(x0=x0, y0=y0, x1=x1, y1=y1)
        lines.append(ll)
    db.save_page(pid, chars=chars, lines=lines)


def crop_char(image_path: str, ch: dict, out_path: str, pad: int = 4) -> str:
    """裁一个字存成 png；页图不在（缓存被删/拷库没带图）时返回空串，让调用方自己决定怎么办。"""
    try:
        img = layout.imread_color(image_path)
    except (FileNotFoundError, OSError, ValueError):
        return ""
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
    """按笔画把四周的白边裁掉；裁完太小就原样返回。"""
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ink = (g < 120).astype("uint8")
    if ink.sum() < 20:
        return crop
    rows = np.nonzero(ink.sum(axis=1))[0]
    cols = np.nonzero(ink.sum(axis=0))[0]
    if len(rows) < 3 or len(cols) < 3:
        return crop
    y0, y1 = max(0, rows[0] - 2), min(crop.shape[0], rows[-1] + 3)
    x0, x1 = max(0, cols[0] - 2), min(crop.shape[1], cols[-1] + 3)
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
