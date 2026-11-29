"""字符数组与纯文本之间的转换（UI 与导出共用）。"""
from __future__ import annotations

import bisect


def build_text(chars: list[dict]) -> tuple[str, list[int], list[int]]:
    """chars → 纯文本；返回（文本, 每个字在文本中的位置, 每行起始位置）。"""
    out: list[str] = []
    positions: list[int] = []
    line_starts: list[int] = []
    offset = 0
    line = None
    for c in chars:
        if c.get("st") == "figure":
            # 图表区不产出文字，但保留一个零长度位置，保证下标与 chars 对齐
            positions.append(offset)
            continue
        ln = c.get("line", 0)
        if ln != line:
            if out:
                out.append("\n")
                offset += 1
            line = ln
            line_starts.append(offset)
        positions.append(offset)
        t = c["t"]
        out.append(t)
        offset += len(t)
    return "".join(out), positions, line_starts


def position_to_char(positions: list[int], pos: int) -> int | None:
    i = bisect.bisect_left(positions, pos)
    if i < len(positions) and positions[i] == pos:
        return i
    return None
