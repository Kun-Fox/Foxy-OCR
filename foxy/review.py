"""字框草稿独立于 SQLite。页图指纹不匹配时禁止套用。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from .chardet import group_lines


def fingerprint(image):
    return hashlib.sha256(Path(image).read_bytes()).hexdigest()


def draft(image, boxes, source="YOLO"):
    return dict(sha256=fingerprint(image), boxes=[list(b) for b in boxes],
                source=source, confirmed=False)


def load(path, image):
    record = json.loads(path.read_text(encoding="utf-8"))
    if record["sha256"] != fingerprint(image):
        raise ValueError("页图已变更，无法使用原草稿。请另存旧草稿后重新生成。")
    return record


def save(path, record):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def replace_with_backup(path, record):
    if path.exists():
        from datetime import datetime
        old = json.loads(path.read_text(encoding="utf-8"))
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        save(path.parent / "history" / f"{path.stem}-{stamp}.json", old)
    save(path, record)


def validate(boxes, width, height):
    seen = set()
    if not boxes:
        raise ValueError("没有字框")
    for i, (x, y, r, b, score) in enumerate(boxes, 1):
        if x < 0 or y < 0 or r > width or b > height:
            raise ValueError(f"第 {i} 个框超出图片边界：({x}, {y}) 到 ({r}, {b})，图片 {width} × {height}")
        if r-x < 3 or b-y < 3:
            raise ValueError(f"第 {i} 个框过小：{r-x} × {b-y} 像素，宽高至少各 3 像素。请调整或删除该框。")
        if (x,y,r,b) in seen:
            raise ValueError(f"第 {i} 个框与另一个框完全重复")
        seen.add((x,y,r,b))


def map_confirmed(chars, boxes):
    """仅在每一行恰好一一对应时生成新坐标，保留全部原始字段。"""
    result = [dict(c) for c in chars]
    lines = {}
    for c in result:
        if c.get("punct") or c.get("st") in {"figure", "deleted"}:
            continue
        if c.get("st") == "nobox" or not c["t"].strip():
            raise ValueError("原页含空框或已删框，请先人工核对。草稿仍可用于训练。")
        lines.setdefault(c.get("line", 0), []).append(c)
    rows = group_lines(boxes)
    if not rows or [len(line) for line in lines.values()] != [len(r) for r in rows]:
        raise ValueError("物理行或逐行字数与正文不一致，无法安全配对。已确认草稿仍可独立训练。")
    for line, row in zip(lines.values(), rows):
        for c, (x, y, r, b, _) in zip(line, row):
            c.update(x0=x, y0=y, x1=r, y1=b)
    return result
