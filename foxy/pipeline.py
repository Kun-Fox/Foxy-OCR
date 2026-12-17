"""把一张照片变成可校对的一页：OCR → 版面切分 → 存库。"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from . import azalign, azlayout, config, db, det, layout, ocr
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


def _drop_header_lines(lines: list[str], keep: str) -> list[str]:
    """我们自己的文字里没有页首 Date/Page 行时，识别结果里的那一行也去掉。"""
    if "Date" in keep[:60] or "日期" in keep[:60]:
        return lines
    import re as _re
    return [ln for ln in lines if not _re.match(r"^\s*(Date|日期)\s*[:：]", ln)]


def _split_text_by_ocr(text: str, lines: list[str]) -> list[str] | None:
    """按 OCR 的行边界切我们自己的文字（difflib 对齐，不增删一个字）。"""
    import difflib

    joined = "".join(lines)
    if not joined:
        return None
    sm = difflib.SequenceMatcher(None, text, joined, autojunk=False)
    mp: list[int | None] = [None] * (len(joined) + 1)
    for _tag, i1, _i2, j1, j2 in sm.get_opcodes():
        for j in range(j1, j2):
            mp[j] = i1 + (j - j1)
    bounds = [0]
    acc = 0
    for ln in lines[:-1]:
        acc += len(ln)
        pos = mp[acc] if acc < len(mp) else None
        if pos is None:
            return None
        bounds.append(pos)
    bounds.append(len(text))
    if any(bounds[i] > bounds[i + 1] for i in range(len(bounds) - 1)):
        return None
    return [text[bounds[i]:bounds[i + 1]] for i in range(len(lines))]


def redo_ocr(pid: str, progress=None, layout_only: bool = False,
             layout_engine: str = "azure") -> None:
    """重跑 OCR。

    layout_only=True：只借这次识别的「行结构」，文字一个字都不动——
    把现有文字按新行数重新切成 n 段，再按行带配框。手改过的字不会丢。
    """
    page = db.load_page(pid)
    if not page:
        return
    if page["boxes_locked"] or page["text_locked"]:
        raise RuntimeError("文字或字框已锁定，已停止重跑")
    # 页面缓存必须跟原始照片一致：换过图的页面如果沿用旧缓存，框会按旧图的位置画
    cache = page_image_path(pid)
    src = Path(page["image_path"] or "")
    if src.exists():
        try:
            layout.render_page(str(src), str(cache))
        except Exception:  # noqa: BLE001
            pass
    elif not Path(cache).exists():
        raise RuntimeError(f"找不到原始照片，也没有页面缓存：{src}")
    if progress:
        progress("重新识别中…")
    lines = ocr.transcribe(page["image_path"])
    if layout_only:
        keep = "".join(c.get("t", "") for c in page.get("chars") or [])
        if not keep:
            raise RuntimeError("这一页没有文字可以保留")
        kept_lines = _drop_header_lines(lines, keep)
        chunks = _split_text_by_ocr(keep, kept_lines) or _split_text_by_widths(
            keep, [max(1, len(x)) for x in kept_lines])
        cache = page_image_path(pid)
        if not Path(cache).exists():
            layout.render_page(page["image_path"], str(cache))
        img = layout.imread_gray(str(cache))
        page_new = None
        if layout_engine == "azure" and chunks and len(chunks) == len(kept_lines):
            try:
                page_new = azalign.layout_from_azure(
                    str(cache), chunks, int(page.get("width") or img.shape[1]))
            except Exception as _e:  # noqa: BLE001
                import os as _os, traceback as _tb
                if _os.environ.get("FOXY_DEBUG_AZ"):
                    _tb.print_exc()
                page_new = None
        if page_new is None:
            page_new = layout.split_page(img, str(cache), True, chunks)
        got = "".join(c["t"] for ln in page_new["lines"] for c in ln["chars"])
        if got != keep:
            raise RuntimeError("按新行结构重排时文字对不上，已放弃（没有写入）")
        save_layout(pid, page_new, engine=f"layout-only:{layout_engine}",
                    date=page.get("date") or "")
        return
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


def missing_cache(book_id: str) -> list[dict]:
    """哪些页的渲染图丢了（缓存目录被清空过就会这样）。"""
    out = []
    for p in db.pages_of(book_id):
        if not page_image_path(p["id"]).exists():
            out.append(p)
    return out


def rebuild_cache(pid: str) -> bool:
    """从原始照片重新渲染这一页的缓存图（不动字框、不动文字）。"""
    page = db.load_page(pid)
    if not page:
        return False
    src = page.get("image_path") or ""
    if not src or not Path(src).exists():
        return False
    out = page_image_path(pid)
    try:
        layout.render_page(src, str(out))
        return out.exists()
    except Exception:  # noqa: BLE001
        return False


def relayout(pid: str, text_lines: list[str] | None = None) -> None:
    """只重排版面：文字、分行、字数一个都不动，只把框重新贴到行上。

    以前这里会把整段文字按行宽重新切分，虽然字没丢，但右边文本的分行
    会跟着变——用户看到的就是「重跑框把我文本排版打乱了」。现在改成：
    按字自己的 line 分组，行数和每行字数完全保持，只重算坐标。
    """
    page = db.load_page(pid)
    if not page:
        return
    if page["boxes_locked"]:
        raise RuntimeError("字框已锁定，已停止重排")
    cache = page_image_path(pid)
    if not Path(cache).exists():
        src = page.get("image_path") or ""
        if not src or not Path(src).exists():
            raise RuntimeError("这一页的渲染图和原图都找不到了，没法重跑框")
        layout.render_page(str(src), str(cache))
    img = layout.imread_gray(str(cache))

    chars = page.get("chars") or []
    if text_lines is not None:
        line_texts = [t for t in text_lines if t]
    else:
        buf: dict[int, list[str]] = {}
        for c in chars:
            buf.setdefault(int(c.get("line", 0)), []).append(c.get("t", ""))
        order = sorted(buf)
        line_texts = ["".join(buf[i]) for i in order]
        if not any(line_texts):
            return
    n = len(line_texts)

    stored = page.get("lines") or []
    boxes = None
    # 优先用行检测；只有「行数完全一致」时才敢用，否则宁可用原来的行框
    if db.get_setting("det_boxes", "1") == "1":
        raw = det.line_boxes(str(page_image_path(pid)))
        if raw:
            cl = sorted(det.cluster_lines(raw), key=lambda b: b[1])
            if len(cl) == n:
                boxes = [(int(b[0]), int(b[1]), int(b[2]), int(b[3])) for b in cl]
    if boxes is None and len(stored) == n:
        boxes = [(int(ln["x0"]), int(ln["y0"]), int(ln["x1"]), int(ln["y1"]))
                 for ln in stored]

    # 纸张上有多少行？（墨迹投影）
    try:
        ink = layout.strip_rules(img, layout._ink(img))
        paper_lines = len(layout.find_bands(ink))
    except Exception:
        paper_lines = 0
    if paper_lines >= 3 and n * 1.5 < paper_lines:
        # 文字被挤成了远少于实际行数的「大段」，再排只会把框拉成横条
        raise RuntimeError(
            f"这一页的文字只剩 {n} 行，纸上有 {paper_lines} 行——行结构已经乱了，"
            "重跑框救不回来。请用「重跑 OCR」重建这一页（会覆盖这页的手改文字）。")

    page_new = layout.split_page(img, str(page_image_path(pid)), True, line_texts,
                                 ref_boxes=boxes)
    # split_page 可能因为行内字数和框数对不上而挪字，这里再兜一次：
    got = "".join(c["t"] for ln in page_new["lines"] for c in ln["chars"])
    if got != "".join(c["t"] for c in chars):
        raise RuntimeError("重排后的文字不一致，未保存")
    proposed = [(li, c) for li, ln in enumerate(page_new["lines"]) for c in ln["chars"]]
    if len(proposed) != len(chars):
        raise RuntimeError("字块数不一致，未保存")
    line_ids = list(dict.fromkeys(c.get("line", 0) for c in chars))
    for old, (li, new) in zip(chars, proposed):
        if li >= len(line_ids) or old.get("line", 0) != line_ids[li] or old["t"] != new["t"]:
            raise RuntimeError("原分行或字块发生变化，未保存")
        if old.get("st") not in {"nobox", "figure"} and not old.get("punct"):
            ln = page_new["lines"][li]
            old.pop("yolo_score", None)
            old.pop("yolo_missing", None)
            old.update(x0=new["x0"], x1=new["x1"], y0=new.get("y0", ln["y0"]), y1=new.get("y1", ln["y1"]))
    hs = sorted(c["y1"] - c["y0"] for c in
                (c for ln in page_new["lines"] for c in ln["chars"])
                if c.get("x1", 0) > c.get("x0", 0))
    if hs and paper_lines >= 3:
        want = (img.shape[0] / paper_lines)
        if hs[len(hs) // 2] > want * 1.8:
            raise RuntimeError("重排出来的框比行高还高一截，这一页先别重排，改用「重跑 OCR」。")
    lines = [{k:v for k,v in ln.items() if k in {"x0","x1","y0","y1"}} for ln in page_new["lines"]]
    spare = [o for o in page["orphans"] if not o.get("yolo_extra")]
    db.save_page(pid, chars=chars, lines=lines, orphans=spare, engine="relayout")


def rotate_page(pid: str, deg: float) -> None:
    """把当前页整体旋转 deg 度并把角度“烘焙”进图片，字框一起转。

    眼睛看到的旋转只是视图变换，导出的裁图不会跟着转；校准水平要把角度落到图上。
    """
    page = db.load_page(pid)
    if not page or abs(deg) < 1e-6:
        return
    if page["boxes_locked"]:
        raise RuntimeError("字框已锁定，不能旋转原图")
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
    """裁一个字存成灰度 JPEG；页图不在（缓存被删/拷库没带图）时返回空串，让调用方自己决定怎么办。"""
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
    # 字图只存灰度 JPEG(q85)：实测 12.1KB/张 → 2.4KB/张，
    # 40 万字从 4.8GB 降到 0.91GB。二值可以随时从灰度重算，反过来不行。
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    out_jpg = str(Path(out_path).with_suffix(".jpg"))
    ok, buf = cv2.imencode(".jpg", gray, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        return ""
    Path(out_jpg).write_bytes(buf.tobytes())
    return out_jpg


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
