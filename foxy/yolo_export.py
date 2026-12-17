"""只读导出页图与标注。"""
import json
import sqlite3
from PIL import Image

from . import review
from .chardet import positions


def annotations(chars, w, h):
    boxes = []
    for c in chars:
        if c.get("punct") or not c["t"].strip() or c.get("st") in {"deleted", "nobox", "figure"}:
            continue
        b = (max(0, c["x0"]), max(0, c["y0"]), min(w, c["x1"]), min(h, c["y1"]))
        if b[2] - b[0] <= 2 or b[3] - b[1] <= 2 or b in boxes:
            raise ValueError("字框过小、越界或重复，请复核后再导出")
        boxes.append(b)
    if not boxes:
        raise ValueError("没有有效字框")
    return boxes


def tile_labels(boxes, x, y, w, h):
    labels = []
    for a, b, c, d in boxes:
        l, t, r, bot = max(a-x, 0), max(b-y, 0), min(c-x, w), min(d-y, h)
        if r <= l or bot <= t or (r-l)*(bot-t) < 0.55*(c-a)*(d-b):
            continue
        labels.append(f"0 {(l+r)/(2*w):.6f} {(t+bot)/(2*h):.6f} {(r-l)/w:.6f} {(bot-t)/h:.6f}")
    return labels


def export(data, out, book="", ratio=0.15, pilot=None, unverified=False, reviews=None, page_ids=None):
    db = (data / "foxy.db").resolve()
    if not reviews and not db.is_file():
        raise ValueError(f"找不到 {db}，请指定 --data-dir")
    if out.exists() and any(out.iterdir()):
        raise ValueError("输出目录非空，请用新的 --out，避免混入旧标注")
    if not 0 < ratio < 1:
        raise ValueError("验证集比例必须在 0 与 1 之间")
    if reviews:
        if pilot or unverified or book:
            raise ValueError("--reviews 仅使用独立确认的草稿，不能混用其他筛选选项")
        manifest = reviews / "pages.json"
        if page_ids is not None:
            rows = list(enumerate(page_ids))
        elif manifest.is_file():
            rows = json.loads(manifest.read_text(encoding="utf-8"))
        else:
            rows = list(enumerate(p.stem for p in sorted(reviews.glob("*.json"))))
        pages = []
        for n, pid in rows:
            if not pid.isalnum():
                raise ValueError("页 ID 无效")
            path = reviews / f"{pid}.json"
            if page_ids is not None and not path.exists():
                continue
            if json.loads(path.read_text(encoding="utf-8")).get("confirmed") is not True:
                continue
            record = review.load(path, data / "cache" / f"{pid}.jpg")
            if record["confirmed"] is True:
                pages.append((pid, record["boxes"]))
    else:
        con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        try:
            query = """SELECT p.id, p.chars_json, p.boxes_locked FROM pages p
                       JOIN books b ON p.book_id=b.id WHERE instr(b.title,?)>0
                       ORDER BY b.id,p.page_no"""
            rows = con.execute(query, (book,)).fetchall()
        finally:
            con.close()
        pages = [(pid, raw) for pid, raw, locked in rows
                 if (pid == pilot if pilot else (locked or unverified))]
    if pilot and len(pages) != 1:
        raise ValueError("试验页 ID 无效")
    if not pilot and len(pages) < 2:
        raise ValueError(f"可用页只有 {len(pages)} 张，需要至少两页分别训练和验证。单页试验用 --pilot 页ID")
    nval = min(len(pages)-1, max(1, round(len(pages)*ratio)))
    meta = dict(verified=not (pilot or unverified), pilot=bool(pilot), pages=len(pages),
                boxes=0, skipped=len(rows)-len(pages), train=[], val=[], tile_fraction=0.25)
    for split in ("train", "val"):
        for folder in ("images", "labels"):
            (out / folder / split).mkdir(parents=True, exist_ok=True)
    fingerprints = set()
    for i, (pid, raw) in enumerate(pages):
        if not pid.isalnum():
            raise ValueError("页 ID 无效")
        image = data / "cache" / f"{pid}.jpg"
        digest = review.fingerprint(image)
        if digest in fingerprints:
            raise ValueError("存在相同的页图，不能同时进入训练和验证")
        fingerprints.add(digest)
        with Image.open(image) as im:
            w, h = im.size
            if reviews:
                review.validate(raw, w, h)
                boxes = [b[:4] for b in raw]
            else:
                boxes = annotations(json.loads(raw), w, h)
            meta["boxes"] += len(boxes)
            side = min(w, round(h * meta["tile_fraction"]))
            if pilot:
                # 沿完整行之间的空隙切开，训练图与验证图不共享像素。
                cuts = [y for y in range(round(h*.65), round(h*.8))
                        if not any(b < y < d for _, b, _, d in boxes)]
                if not cuts:
                    raise ValueError("找不到安全的行间切分点")
                cut = min(cuts, key=lambda y: abs(y-h*.75))
                meta["cut_y"] = cut
                regions = [("train", 0, cut), ("val", cut, h)]
            else:
                regions = [("val" if i < nval else "train", 0, h)]
            for split, top, end in regions:
                count = 0
                for dy in positions(end-top, side):
                    y = top + dy
                    for x in positions(w, side):
                        th = min(side, end-y)
                        labels = tile_labels(boxes, x, y, side, th)
                        if not labels:
                            continue
                        stem = f"{pid}_{x}_{y}"
                        im.crop((x,y,x+side,y+th)).save(out/"images"/split/f"{stem}.jpg", quality=95)
                        (out/"labels"/split/f"{stem}.txt").write_text("\n".join(labels), encoding="utf-8")
                        count += 1
                if not count:
                    raise ValueError(f"{pid} 的 {split} 没有标注")
                meta[split].append(dict(id=pid, tiles=count))
    (out/"meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    (out/"data.yaml").write_text(
        f"path: {json.dumps(out.resolve().as_posix(), ensure_ascii=False)}\n"
        "train: images/train\nval: images/val\nnames: [char]\n", encoding="utf-8")
    return meta
