"""收集一本日记里需要回头看的字：待确认、已删除、错字保留、已改字。"""
from __future__ import annotations

from . import db

KINDS = ["unknown", "deleted", "wrong_kept", "fixed", "notes"]
NAMES = {"unknown": "待确认", "deleted": "已删除", "wrong_kept": "错字保留",
         "fixed": "已改字", "notes": "页面备注"}


def collect_issues(book_id: str) -> dict[str, list[tuple[str, int, str]]]:
    groups: dict[str, list[tuple[str, int, str]]] = {k: [] for k in KINDS}
    for p in db.pages_of(book_id):
        page = db.load_page(p["id"])
        if not page:
            continue
        label = p["date"] or f"第 {p['page_no']} 页"
        note = (page["note"] or "").strip()
        if note:
            first = note.splitlines()[0]
            groups["notes"].append((p["id"], 0, f"{label} · {first}"))
        for i, c in enumerate(page["chars"]):
            st = c.get("st")
            if st in groups:
                t = c.get("t") or "空"
                groups[st].append((p["id"], i, f"{label} · 第 {i + 1} 字「{t}」"))
    return groups
