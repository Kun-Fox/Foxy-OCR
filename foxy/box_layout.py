"""将检测框按阅读顺序与现有字表配对，不改变文字、分行、标点和编辑状态。"""
from __future__ import annotations

from itertools import zip_longest

from .chardet import group_lines
from .layout import PUNCT_SET

COORDS = ("x0", "y0", "x1", "y1")


def eligible(c):
    return (not c.get("punct") and c.get("st") not in {"deleted", "figure"}
            and (c.get("t", "").strip() or c.get("st") == "notxt"))


def boxes_of(chars, orphans):
    """包括没有配对文字的检测框。返回完整的可训练几何数据。"""
    boxes = []
    for c in chars + [o for o in orphans if o.get("yolo_extra")]:
        if not c.get("yolo_extra") and (not eligible(c) or c.get("st") == "nobox"):
            continue
        if c.get("yolo_missing"):
            continue
        boxes.append([*(c[k] for k in COORDS), c.get("yolo_score", -1)])
    return boxes


def same_geometry(left, right):
    return sorted(tuple(b[:4]) for b in left) == sorted(tuple(b[:4]) for b in right)


def _align(indices, rows):
    """从左到右、从上到下逐字配对。只在末尾保留差额。"""
    return zip_longest(indices, (box for row in rows for box in row))


def place(chars, orphans, boxes):
    if not boxes:
        raise ValueError("没有可用的字框")
    result = [dict(c) for c in chars]
    spare = [dict(o) for o in orphans if not o.get("yolo_extra")]
    indices = [i for i, c in enumerate(result) if eligible(c) and c.get("st") != "nobox" and c.get("t") not in PUNCT_SET]
    for c in result:
        if c.get("t") in PUNCT_SET and c.get("st") not in ("figure", "deleted"):
            c["punct"] = True
            c.pop("yolo_missing", None)
            c.pop("yolo_score", None)
    rows = group_lines(boxes)
    for i, b in _align(indices, rows):
        if i is None:
            spare.append(dict(zip(COORDS, b), yolo_extra=True, yolo_score=b[4]))
            continue
        c = result[i]
        c.pop("yolo_missing", None)
        c.pop("yolo_score", None)
        if b is None:
            c.update(yolo_missing=True, x1=c["x0"], y1=c["y0"])
        else:
            c.update(zip(COORDS, b))
            c["yolo_score"] = b[4]
    if not same_geometry(boxes_of(result, spare), boxes):
        raise ValueError("配对前后的框不一致，未应用")
    return result, spare
