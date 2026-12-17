"""按 OCR 行边界切自己的文字：不丢字、不越界、页首行会被丢掉。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from foxy import pipeline  # noqa: E402


def main() -> None:
    keep = "春风湖边的柳树，又长出了新叶。看，小鸟，飞到了哪棵树上？"
    lines = ["Date: 2024.1.7 Page: 周日", "春风", "湖边的柳树，又长出了",
             "新叶。看，小鸟，飞到了哪棵树上？"]
    kept = pipeline._drop_header_lines(lines, keep)
    assert kept[0] == "春风", kept
    chunks = pipeline._split_text_by_ocr(keep, kept)
    assert chunks is not None
    assert "".join(chunks) == keep, chunks
    assert chunks[0] == "春风", chunks
    assert len(chunks) == len(kept)

    # 识别结果多字/少字时也要能切回来（difflib 兜住）
    noisy = ["春风", "湖边的柳树，又长出了了新叶。", "看，小鸟，飞到了哪棵树上？"]
    c2 = pipeline._split_text_by_ocr(keep, noisy)
    assert c2 is not None and "".join(c2) == keep, c2
    print("ALL PASS  test_azchunk")


if __name__ == "__main__":
    main()
