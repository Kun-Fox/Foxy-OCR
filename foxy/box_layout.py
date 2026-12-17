"""将检测框按阅读顺序与现有字表配对，不改变文字、分行、标点和编辑状态。"""
from __future__ import annotations

import re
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


def renumber(chars, orphans, *, boxes=None):
    """只在用户明确请求时按实有框重编。框的来源、原序号与删框历史均不占字位。"""
    if boxes is None:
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


def letter_boxes(box, count, gray=None):
    """在相邻字母的墨迹低谷切分。未找到留白时使用等宽切分。"""
    x, y, right, bottom = box[:4]
    width = right-x
    if count < 2 or width < 3*count or bottom-y < 3:
        raise ValueError("字框尺寸不足，请减少字母数或先放大字框。")
    projection = None
    if gray is not None and 0 <= x < right <= gray.shape[1] and 0 <= y < bottom <= gray.shape[0]:
        projection = (gray[y:bottom, x:right] < 135).sum(axis=0)
    step = width/count
    cuts = [0]
    for i in range(1, count):
        center = round(step*i)
        radius = int(step*.32)
        lo = max(cuts[-1]+3, center-radius)
        hi = min(width-3*(count-i), center+radius)
        if projection is not None:
            center = min(range(lo, hi+1), key=lambda j: (
                int(projection[j-1])+int(projection[j]) + 0.35*abs(j-center), abs(j-center)))
        cuts.append(center)
    cuts.append(width)
    return [[x+a, y, x+b, bottom, -1] for a, b in zip(cuts, cuts[1:])]


def word_span(chars, idx):
    """只选择同一行连续的英文字母，不越过标点或空格。"""
    def letter(i):
        return (0 <= i < len(chars) and chars[i].get("line") == chars[idx].get("line")
                and eligible(chars[i]) and re.fullmatch("[A-Za-z]", chars[i]["t"]))
    if not 0 <= idx < len(chars) or not letter(idx):
        return None
    start, end = idx, idx+1
    while letter(start-1):
        start -= 1
    while letter(end):
        end += 1
    return (start, end) if end-start > 1 else None


def merge_word(chars, orphans, idx, count):
    span = word_span(chars, idx)
    if not span:
        raise ValueError("请选择同一行内连续的英文字母。")
    start, end = span
    group = chars[start:end]
    used = boxes_of(group[:count], [])
    if not 1 <= count <= len(group) or len(used) != count:
        raise ValueError("实际框数不足，请检查单词占用的框数。")
    if len(group_lines(used)) != 1 or any(a[0] >= b[0] for a, b in zip(used, used[1:])):
        raise ValueError("所选框跨行或顺序不对，请检查实际框数。")
    word = dict(group[0], t="".join(c["t"] for c in group),
                x0=min(b[0] for b in used), y0=min(b[1] for b in used),
                x1=max(b[2] for b in used), y1=max(b[3] for b in used), yolo_score=-1)
    if any(c.get("orig") for c in group):
        word["orig"] = "".join(c.get("orig") or c["t"] for c in group)
    result = [dict(c) for c in chars]
    result[start:end] = [word]
    spare = [dict(o) for o in orphans]
    if count < len(group):
        # 检测器已将几个字母视作同一框，后续误配的框还给后文。
        boxes = boxes_of(chars, orphans)
        pos = len(boxes_of(chars[:start], []))
        boxes[pos:pos+count] = boxes_of([word], [])
        result, spare = renumber(result, spare, boxes=boxes)
    if build_text(result)[0] != build_text(chars)[0]:
        raise ValueError("合并将改变正文，已取消。")
    return result, spare


def split_letters(chars, orphans, idx, count, gray=None):
    if not 0 <= idx < len(chars):
        raise ValueError("请先选中英文所在的字框。")
    target = chars[idx]
    if not boxes_of([target], []):
        raise ValueError("选中的位置没有可拆分的字框。")
    boxes = boxes_of(chars, orphans)
    pos = len(boxes_of(chars[:idx], []))
    boxes[pos:pos+1] = letter_boxes(boxes[pos], count, gray)
    expanded = []
    for c in chars:
        if c is target and re.fullmatch(r"[A-Za-z]{2,}", c["t"]):
            if len(c["t"]) != count:
                raise ValueError("整词记录需要按实际字母数拆分。")
            expanded.extend(dict(c, t=t) for t in c["t"])
        else:
            expanded.append(dict(c))
    # 先移除无文字的临时占位，保留其坐标，再进行整页配对。
    result, spare = renumber(expanded, orphans, boxes=boxes)
    if build_text(result)[0] != build_text(chars)[0]:
        raise ValueError("拆分将改变正文，已取消。")
    return result, spare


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
