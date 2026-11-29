"""随机折腾 200 次编辑，看会不会崩、会不会把文本和字框弄脱节。

    python tools/stress_edit.py [轮数]
"""
from __future__ import annotations

import os
import random
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

ROOT_TMP = Path(tempfile.mkdtemp(prefix="foxy_stress_"))
os.environ["FOXY_DATA"] = str(ROOT_TMP / "data")
os.environ["FOXY_KEYS"] = str(ROOT_TMP / "none.json")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from foxy import db  # noqa: E402
from foxy.ui.main_window import MainWindow  # noqa: E402

CHARS = "的一是了我不人在他有这个上们来到时大地为子中你说生国年着就那和要她出也得里后自以会家可下而过天去能对小多然于心学么之都好看起发当没成只如事把还用第样道想作种开美总从无情己面最女但现前些所同日手又行意动方期它头经长儿回位分爱老因很给名法间斯知世什两次使身者被高已亲其进此话常与活正感"


def check(w: MainWindow, step: int, trail: list[str] | None = None) -> None:
    text = w.text.toPlainText()
    rebuilt = "".join(c["t"] for c in w.chars)
    if text.replace("\n", "") != rebuilt:
        a, b = text.replace("\n", ""), rebuilt
        i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
        raise AssertionError(
            f"第 {step} 步：文本和字框脱节\n  op: {trail[-4:] if trail else '?'}\n"
            f"  文本 len={len(a)} 字框 len={len(b)} 首个不同位置={i}\n"
            f"  文本 …{a[max(0, i-12):i+12]!r}\n  字框 …{b[max(0, i-12):i+12]!r}")
    assert len(w.chars) == len(w.cur_positions), f"第 {step} 步：字数与位置数不一致"
    assert all(a <= b for a, b in zip(w.cur_positions, w.cur_positions[1:])), \
        f"第 {step} 步：位置不单调"
    for c in w.chars:
        assert c["x1"] > c["x0"] and c["y1"] > c["y0"], f"第 {step} 步：框退化"


def main() -> int:
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    app = QApplication([])
    book = db.add_book("压测本")
    page = db.add_page(book, 1, "fake.png", width=2600, height=3600)
    chars = [{"t": random.choice(CHARS), "x0": 100 + i * 60, "y0": 200,
              "x1": 160 + i * 60, "y1": 280, "line": 0, "st": "ok"}
             for i in range(40)]
    db.save_page(page, chars=chars, status="todo", engine="stress", date="2023-01-29",
                 lines=[{"y0": 200, "y1": 280, "x0": 100, "x1": 2500, "text": ""}])
    w = MainWindow()
    w.load_page(page)
    check(w, 0)

    rng = random.Random(20231130)
    trail: list[str] = []
    for step in range(1, rounds + 1):
        op = rng.choices(["edit", "mark", "merge", "drop", "swap", "undo", "redo", "figure"],
                         weights=[42, 18, 7, 5, 3, 12, 8, 5])[0]
        trail.append(op)
        n = len(w.chars)
        if op == "edit" and n:
            i = rng.randrange(n)
            pos = w.cur_positions[i]
            trail.append(f"edit i={i} pos={pos} len={len(w.text.toPlainText())}")
            w.text.setPlainText(w.text.toPlainText()[:pos] + rng.choice(CHARS)
                                + w.text.toPlainText()[pos + 1:])
            w.dirty = True
            w.save_now()
        elif op == "mark" and n:
            w.image.select(rng.randrange(n))
            w.mark_status(rng.choice(["unknown", "deleted", "wrong_kept", "ok"]))
        elif op == "merge" and n > 1:
            w.image.select(rng.randrange(1, n))
            w.merge_left(w.current_idx())
        elif op == "drop" and n:
            w.image.select(rng.randrange(n))
            w.drop_box(w.current_idx())
        elif op == "swap" and n > 1:
            i = rng.randrange(n - 1)
            w.swap_chars(i, i + 1)
        elif op == "figure" and n:
            w.image.select(rng.randrange(n))
            w.mark_as_figure(w.current_idx())
        elif op == "undo":
            w.undo()
        else:
            w.redo()
        check(w, step, trail)

    w.save_now()
    reloaded = db.load_page(page)
    assert len(reloaded["chars"]) == len(w.chars), "落库字数不一致"
    log = getattr(w, "fixup_log", [])
    if log and os.environ.get("STRESS_VERBOSE"):
        old, new, ops, nch, cts = log[0]
        print("首个兜底案例：")
        print("  old =", repr(old))
        print("  new =", repr(new))
        print("  ops =", ops)
        print("  chars =", nch, "".join(cts))
    print(f"OK 随机 {rounds} 步，最终 {len(w.chars)} 字，落库一致；兜底重建 {getattr(w, 'fixups', 0)} 次")
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(ROOT_TMP, ignore_errors=True)
    raise SystemExit(code)

