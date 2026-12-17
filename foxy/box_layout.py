"""将检测框按阅读顺序与现有字表配对，不改变文字、分行、标点和编辑状态。"""
from __future__ import annotations

from itertools import zip_longest

from .chardet import group_lines
from .layout import PUNCT_SET
from .textbuild import build_text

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


def renumber(chars, orphans):
    """只在用户明确请求时按实有框重编。框的来源、原序号与删框历史均不占字位。"""
    boxes = boxes_of(chars, orphans)
    if not boxes:
        raise ValueError("当前页没有可配对的框")
    targets = []
    for old in chars:
        c = dict(old)
        if not c.get("t") and c.get("st") in ("notxt", "nobox"):
            continue  # 手工补的纯坐标已经收集到了 boxes 中
        if c.get("st") == "nobox" and eligible(c):
            c["st"] = c.pop("before_drop", "unknown" if c["t"] == "△" else "ok")
        targets.append(c)
    if build_text(targets)[0] != build_text(chars)[0]:
        raise ValueError("空框独占一行，移除会影响正文换行，已取消重新编号。")
    return place(targets, orphans, boxes)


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
