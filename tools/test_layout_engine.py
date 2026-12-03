"""重跑 OCR 的版面引擎参数：默认 Azure，可切回按行均分。"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from foxy import pipeline  # noqa: E402


def main() -> None:
    sig = inspect.signature(pipeline.redo_ocr)
    assert "layout_engine" in sig.parameters, sig
    assert sig.parameters["layout_engine"].default == "azure", sig
    assert sig.parameters["layout_only"].default is False, sig
    # 引擎名会写进 pages.engine，方便以后区分 yolo
    src = Path(pipeline.__file__).read_text(encoding="utf-8")
    assert 'layout-only:{layout_engine}' in src, "engine 标签没带上引擎名"
    assert 'layout_engine == "azure"' in src, "缺少 azure/split 分支判断"
    ui = Path('foxy/ui/main_window.py').read_text(encoding='utf-8')
    assert 'layout_engine=' in ui and '"split"' in ui and '只重建框（按行均分）' in ui
    print("ALL PASS  test_layout_engine")


if __name__ == "__main__":
    main()
