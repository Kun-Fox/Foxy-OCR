"""修复字库：路径指向的文件不在了，就按 page_id + char_idx 从页面缓存重新裁一张。

只补字图文件与 crop_path，不动页面、正文、框。
"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from foxy import db, pipeline  # noqa: E402


def main() -> int:
    rows = db.q("SELECT * FROM char_lib ORDER BY created_at")
    fixed = skip = 0
    for r in rows:
        path = Path(r["crop_path"] or "")
        if path.exists():
            continue
        page = db.load_page(r["page_id"])
        idx = int(r["char_idx"] or 0)
        chars = page["chars"]
        if not (0 <= idx < len(chars)):
            skip += 1
            continue
        ch = chars[idx]
        if ch.get("t") != r["ch"]:
            skip += 1
            continue
        src = pipeline.page_image_path(r["page_id"])
        if not Path(src).exists():
            skip += 1
            continue
        out = Path(r["crop_path"]).with_suffix(".jpg")
        got = pipeline.crop_char(src, ch, str(out))
        if not got:
            skip += 1
            continue
        db.x("UPDATE char_lib SET crop_path=? WHERE id=?", (got, r["id"]))
        fixed += 1
    print(f"重裁 {fixed} 张，跳过 {skip}")
    left = sum(1 for r in db.q("SELECT crop_path FROM char_lib") if not Path(r["crop_path"]).exists())
    print("仍然缺失", left)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
