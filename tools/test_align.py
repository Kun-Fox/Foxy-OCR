import sys

sys.path.insert(0, ".")

from foxy import azlayout  # noqa: E402


def mk(text: str, y: int) -> dict:
    return {"chars": [(ch, (0, y, 10, y + 20)) for ch in text]}


# Azure 把页眉拆成两行：识别结果的第一行要对到 Azure 的第 2 行，而不是第 0 行
ocr = ["Date Page", "一记", "最后的一本"]
az = [mk("Date", 0), mk("Page", 40), mk("一记", 80), mk("最后的一本", 120)]
groups = azlayout.match_lines(ocr, az)
assert groups == [[1], [2], [3]], groups

# 空输入不炸
assert azlayout.match_lines([], az) is None
assert azlayout.match_lines(ocr, []) is None

# 对不上的行占多数时，宁可不给结果，让上层退回均分
az2 = [mk("xyz", 0) for _ in range(10)]
assert azlayout.match_lines(["一二三"], az2) is None

merged = azlayout.merge_groups(az, [[1], [2], [3]])
assert [len(m["chars"]) for m in merged] == [4, 2, 5], merged
print("ALL PASS")
