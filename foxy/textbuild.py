"""字符数组与纯文本之间的转换（UI 与导出共用）。"""
from __future__ import annotations

import bisect
import difflib
import re


FIGURE_MARK = "▢"


def _is_en(c: dict) -> bool:
    """被标成英文的框：连写的字母要拼成一个词，不能换行/分段。"""
    return bool(c.get("en"))


def build_text(chars: list[dict]) -> tuple[str, list[int], list[int]]:
    """chars → 纯文本；返回（文本, 每个字在文本中的位置, 每行起始位置）。"""
    out: list[str] = []
    positions: list[int] = []
    line_starts: list[int] = []
    offset = 0
    line = None
    for c in chars:
        if c.get("st") == "figure":
            # 图表区用一个占位符占住位置：这样文本长度和字框数量始终一致，
            # 导出时会把它去掉（见 export.py）。
            positions.append(offset)
            out.append(FIGURE_MARK)
            offset += 1
            continue
        ln = c.get("line", 0)
        if ln != line:
            # 上一行最后一个和这一行第一个都是英文框：属于同一个连写词，不换行
            if out and not (_is_en(chars[max(0, len(positions) - 1)]) and _is_en(c)):
                out.append("\n")
                offset += 1
            line = ln
            line_starts.append(offset)
        positions.append(offset)
        t = c["t"]
        out.append(t)
        offset += len(t)
    return "".join(out), positions, line_starts


def edit_units(chars, text):
    """按框而非字符串下标对齐。新词默认一框，已拆分的英文保持逐字母。"""
    old, positions, _ = build_text(chars)
    by_pos = dict(zip(positions, chars))
    pattern = r"[A-Za-z]+|[^\n]"
    before = list(re.finditer(pattern, old))
    after = list(re.finditer(pattern, text))
    matcher = difflib.SequenceMatcher(None, [m[0] for m in before],
                                      [m[0] for m in after], autojunk=False)
    groups = {}
    for _, i, end, j, stop in matcher.get_opcodes():
        for a, b in zip(range(i, end), range(j, stop)):
            m = before[a]
            if len(m[0]) <= 1:
                continue
            lengths = [len(by_pos[k]["t"]) for k in range(m.start(), m.end()) if k in by_pos]
            if len(lengths) > 1:
                word = after[b][0]
                if sum(lengths) == len(word):
                    parts, offset = [], 0
                    for size in lengths:
                        parts.append(word[offset:offset+size])
                        offset += size
                    groups[b] = parts
                else:
                    groups[b] = list(word)
    units, lines = [], []
    offset = line = 0
    for i, m in enumerate(after):
        line += m.start() - offset  # 正则只跳过换行
        offset = m.end()
        parts = groups.get(i, [m[0]])
        units.extend(parts)
        lines.extend([line] * len(parts))
    return units, lines


def position_to_char(positions: list[int], pos: int) -> int | None:
    i = bisect.bisect_left(positions, pos)
    if i < len(positions) and positions[i] == pos:
        return i
    return None


def _median(vals: list[float]) -> float:
    s = sorted(vals)
    n = len(s)
    if not n:
        return 0.0
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def build_paragraphs(chars: list[dict]) -> list[str]:
    """把逐行文本按版式合回自然段：行首缩进算新段，上一行没写到行尾也算新段。

    只有一行或没有版式信息时，退化为每行一段。
    """
    lines: list[list[dict]] = []
    cur_no = None
    for c in chars:
        if c.get("st") == "figure":
            continue
        no = c.get("line", 0)
        if no != cur_no:
            lines.append([])
            cur_no = no
        lines[-1].append(c)
    lines = [ln for ln in lines if ln]
    if len(lines) <= 1:
        return ["".join(c["t"] for c in ln) for ln in lines]

    widths = [max(1, c.get("x1", 0) - c.get("x0", 0)) for ln in lines for c in ln]
    cw = _median(widths) or 40.0
    indents = [ln[0].get("x0", 0) for ln in lines]
    min_indent = _median(indents)
    right_edge = max(ln[-1].get("x1", 0) for ln in lines)

    paras: list[list[str]] = [[lines[0][0]["t"] + "".join(c["t"] for c in lines[0][1:])]]
    for i in range(1, len(lines)):
        prev, cur = lines[i - 1], lines[i]
        indent = cur[0].get("x0", 0)
        prev_end = prev[-1].get("x1", 0)
        # 手写日记里，只有「缩进」才是新段落的可靠信号：一行没写到纸右边、
        # 或者句号收尾，往往只是换行，不是分段。
        new_para = indent > min_indent + 1.6 * cw
        text = "".join(c["t"] for c in cur)
        # 英文连写跨行：不断段、也不加分隔
        glued = bool(prev and cur and _is_en(prev[-1]) and _is_en(cur[0]))
        if glued:
            new_para = False
        if new_para:
            paras.append([text])
        else:
            paras[-1].append(text if not glued else text)
    return ["".join(p) for p in paras]
