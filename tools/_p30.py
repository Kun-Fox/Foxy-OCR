"""给「只重建框」加上 Azure 逐字框做横向锚点。

用法：python tools/_p30.py   （幂等，可重复执行）
"""
from __future__ import annotations

import re
from pathlib import Path

PIPE = Path(__file__).resolve().parent.parent / "foxy" / "pipeline.py"
SRC = PIPE.read_text(encoding="utf-8")

HELPER = '''
def _azure_refs(line_bands: list[tuple[int, int]], az_lines: list[dict]) -> list[dict] | None:
    """把 Azure 的逐字框按「行中心 y 最近」配到我们的每一行上。

    Azure 的行数常常和我们对不上（它会多切或少切），所以不按序号配，只按位置配；
    配不上的行给个空 ref，那一行就退回均分——宁可比现在稍差，也不要横向乱飞。
    """
    if not az_lines or not line_bands:
        return None
    refs: list[dict] = []
    centers = [((b.get("box") or [0, 0, 0, 0])[1] + (b.get("box") or [0, 0, 0, 0])[3]) / 2.0
               for b in az_lines if (b.get("box") or None)]
    used = 0
    for y0, y1 in line_bands:
        cy = (y0 + y1) / 2.0
        best, bestd = None, 1e9
        for idx, ln in enumerate(az_lines):
            b = ln.get("box") or None
            if not b:
                continue
            lcy = (b[1] + b[3]) / 2.0
            d = abs(lcy - cy)
            if d < bestd:
                best, bestd = idx, d
        if best is not None and bestd < max(24.0, (y1 - y0) * 0.8):
            refs.append({"chars": az_lines[best].get("chars") or []})
            used += 1
        else:
            refs.append({"chars": []})
    return refs if used else None

'''


def main() -> None:
    src = SRC
    if "_azure_refs(" in src and "azlayout.line_chars" in src:
        print("已经打过补丁")
        return

    anchor = "def _split_text_by_widths("
    assert anchor in src, "找不到插入点"
    src = src.replace(anchor, HELPER.lstrip("\n") + "\n" + anchor, 1)

    old = """        img = layout.imread_gray(str(cache))
        page_new = layout.split_page(img, str(cache), True, chunks)"""
    new = """        img = layout.imread_gray(str(cache))
        refs = None
        try:
            from . import azlayout, config
            az = azlayout.line_chars(str(cache), config.KEYS_PATH) or []
            plain = "".join(chunks)
            refs = _azure_refs(_uniform_bands_for(img, len(chunks)), az)
            if refs is not None:
                page_new = layout.split_page(img, str(cache), True, chunks, ref_chars=refs)
                got_try = "".join(c["t"] for ln in page_new["lines"] for c in ln["chars"])
                if got_try != keep:
                    refs = None
        except Exception:  # noqa: BLE001
            refs = None
        if refs is None:
            page_new = layout.split_page(img, str(cache), True, chunks)"""
    assert old in src, "找不到 split_page 调用"
    src = src.replace(old, new, 1)

    helper2 = '''
def _uniform_bands_for(gray, n: int) -> list[tuple[int, int]]:
    ink = layout.strip_rules(gray, layout._ink(gray))
    return layout.uniform_bands(ink, n)

'''
    src = src.replace(anchor, helper2.lstrip("\n") + "\n" + anchor, 1)
    PIPE.write_text(src, encoding="utf-8")
    print("patched", PIPE)


if __name__ == "__main__":
    main()
