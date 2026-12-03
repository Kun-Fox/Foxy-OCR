"""按 OCR 行边界切自己的文字：不丢字、不越界、页首行会被丢掉。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from foxy import pipeline  # noqa: E402


def main() -> None:
    keep = "一记最后的一本，即为最厚的一本。啊，两周，你到底做了什么？"
    lines = ["Date: 2023.1.29 Page: 周日", "一记", "最后的一本，即为最厚",
             "的一本。啊，两周，你到底做了什么？"]
    kept = pipeline._drop_header_lines(lines, keep)
    assert kept[0] == "一记", kept
    chunks = pipeline._split_text_by_ocr(keep, kept)
    assert chunks is not None
    assert "".join(chunks) == keep, chunks
    assert chunks[0] == "一记", chunks
    assert len(chunks) == len(kept)

    # 识别结果多字/少字时也要能切回来（difflib 兜住）
    noisy = ["一记", "最后的一本，即为最厚的的一本。", "啊，两周，你到底做了什么？"]
    c2 = pipeline._split_text_by_ocr(keep, noisy)
    assert c2 is not None and "".join(c2) == keep, c2
    print("ALL PASS  test_azchunk")


if __name__ == "__main__":
    main()
