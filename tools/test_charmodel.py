"""字框模型映射的单测：不训练、不联网，用假框验证文字不会被动。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from foxy import pipeline  # noqa: E402


def main() -> None:
    rows = [[(10, 10, 60, 90), (70, 12, 120, 88), (130, 11, 180, 89)]]
    boxes, ref = pipeline._map_model_rows(["三个字"], rows)
    assert boxes == [(10, 10, 180, 90)], boxes
    assert [c[0] for c in ref[0]["chars"]] == ["三", "个", "字"]

    # 字数不等：只借横向锚点，不给逐字框
    boxes2, ref2 = pipeline._map_model_rows(["四个字呢"], rows)
    assert boxes2 == [(10, 10, 180, 90)]
    assert ref2[0]["chars"] == []

    # 行数对不上：整页放弃，让上层退回投影
    assert pipeline._map_model_rows(["一", "二"], rows) == (None, None)
    assert pipeline._map_model_rows([], []) == (None, None)
    print("ALL PASS")


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    main()
