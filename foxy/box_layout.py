"""将检测框按阅读顺序与现有字表配对，不改变文字、分行、标点和编辑状态。"""
from __future__ import annotations

from statistics import median

from .chardet import group_lines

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


def _align(chars, indices, rows):
    """按序配对。利用行首和标点空隙约束累计漂移，优先舍弃低分框。"""
    boxes = [b for row in rows for b in row]
    by_line = {}
    for i in indices:
        by_line.setdefault(chars[i].get("line", 0), []).append(i)
    if [len(group) for group in by_line.values()] == [len(row) for row in rows]:
        yield from zip(indices, boxes)
        return
    heights = [b[3]-b[1] for b in boxes]
    scale = max(1, median(heights))
    starts = [j == 0 for row in rows for j in range(len(row))]
    gaps = [0 if starts[j] else max(0, b[0]-boxes[j-1][2])/scale
            for j, b in enumerate(boxes)]
    n, m = len(indices), len(boxes)
    if n*m > 4000000:
        raise ValueError("单页框数异常，已取消配对")
    cost = [[0.] * (m+1) for _ in range(n+1)]
    action = [bytearray(m+1) for _ in range(n+1)]
    for i in range(n+1):
        for j in range(m+1):
            if not i and not j:
                continue
            best = float("inf")
            if i and j:
                start = i == 1 or chars[indices[i-1]].get("line", 0) != chars[indices[i-2]].get("line", 0)
                punct = i > 1 and indices[i-1] > indices[i-2]+1
                penalty = 1.2 if start and not starts[j-1] else 0.
                if not starts[j-1]:
                    gap = gaps[j-1]
                    penalty += max(0, .7-gap) if punct else min(.75, max(0, gap-.5))
                best = cost[i-1][j-1] + penalty
            if i:
                # 字数多于检测数时，优先把大空隙留给漏检。
                gap = gaps[j] if j < m else 0
                skip = cost[i-1][j] + 1.65 - min(.85, max(0, gap-.45))
                if skip < best:
                    best, action[i][j] = skip, 1
            if j:
                score = boxes[j-1][4]
                skip = cost[i][j-1] + (.45 + 1.6*score if score >= 0 else 2.1)
                if skip < best:
                    best, action[i][j] = skip, 2
            cost[i][j] = best
    i, j = n, m
    while i or j:
        op = action[i][j]
        yield (indices[i-1] if op != 2 else None, boxes[j-1] if op != 1 else None)
        i -= int(op != 2)
        j -= int(op != 1)


def place(chars, orphans, boxes):
    if not boxes:
        raise ValueError("没有可用的字框")
    result = [dict(c) for c in chars]
    spare = [dict(o) for o in orphans if not o.get("yolo_extra")]
    indices = [i for i, c in enumerate(result) if eligible(c)]
    rows = group_lines(boxes)
    for i, b in _align(result, indices, rows):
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
            if c.get("st") == "nobox":
                c["st"] = "ok"
    if not same_geometry(boxes_of(result, spare), boxes):
        raise ValueError("配对前后的框不一致，未应用")
    return result, spare
