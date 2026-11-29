"""字形相似度：按 dHash 汉明距离排序，同距离时看日期远近。"""
from __future__ import annotations


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def date_gap(a: str | None, b: str | None) -> int:
    """两个 ISO 日期差几天；缺日期当很远。"""
    if not a or not b:
        return 9999
    try:
        from datetime import date
        return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    except Exception:  # noqa: BLE001
        return 9999


def rank(ph: str, rows, near_date: str | None = None, limit: int = 60):
    """rows 需带 phash / page_date 字段；near_date 给定时，同距离的按日期更近优先。"""
    scored = []
    for r in rows:
        p = r["phash"]
        if not p:
            continue
        scored.append((hamming(ph, p), date_gap(r["page_date"], near_date) if near_date else 0, r))
    scored.sort(key=lambda x: (x[0], x[1]))
    return scored[:limit]
