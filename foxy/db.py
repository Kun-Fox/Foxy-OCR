"""SQLite 数据层。

页面文本不单独建表：每页的字符（含框、状态）作为一个 JSON 数组存在 pages.chars_json 里，
保证"字 ↔ 框"永远一一对应；字图库单独建表，存裁剪图路径与哈希。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

from .config import DB_PATH

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    seq         INTEGER DEFAULT 0,
    year        INTEGER,
    term        TEXT,
    note        TEXT DEFAULT '',
    created_at  REAL
);
CREATE TABLE IF NOT EXISTS pages (
    id          TEXT PRIMARY KEY,
    book_id     TEXT NOT NULL,
    page_no     INTEGER NOT NULL,
    image_path  TEXT NOT NULL,
    width       INTEGER DEFAULT 0,
    height      INTEGER DEFAULT 0,
    status      TEXT DEFAULT 'pending',   -- pending | done | special
    note        TEXT DEFAULT '',
    date        TEXT DEFAULT '',
    star        INTEGER DEFAULT 0,
    engine      TEXT DEFAULT '',
    lines_json  TEXT DEFAULT '[]',
    chars_json  TEXT DEFAULT '[]',
    created_at  REAL,
    updated_at  REAL,
    UNIQUE(book_id, page_no)
);
CREATE TABLE IF NOT EXISTS char_lib (
    id          TEXT PRIMARY KEY,
    ch          TEXT NOT NULL,
    crop_path   TEXT NOT NULL,
    page_id     TEXT,
    char_idx    INTEGER,
    phash       TEXT,
    source      TEXT DEFAULT 'manual',    -- manual | ocr
    note        TEXT DEFAULT '',
    created_at  REAL
);
CREATE TABLE IF NOT EXISTS edits (    id          TEXT PRIMARY KEY,
    page_id     TEXT,
    char_idx    INTEGER,
    kind        TEXT,
    before      TEXT,
    after       TEXT,
    ts          REAL
);
CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       TEXT
);
CREATE TABLE IF NOT EXISTS figures (
    id          TEXT PRIMARY KEY,
    page_id     TEXT,
    x0 INTEGER, y0 INTEGER, x1 INTEGER, y1 INTEGER,
    path        TEXT NOT NULL,
    note        TEXT DEFAULT '',
    created_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_pages_book ON pages(book_id, page_no);
CREATE INDEX IF NOT EXISTS idx_lib_ch ON char_lib(ch);
CREATE INDEX IF NOT EXISTS idx_edits_page ON edits(page_id);
"""


def now() -> float:
    return time.time()


def uid() -> str:
    return uuid.uuid4().hex[:12]


def conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.executescript(SCHEMA)
            cols = {r["name"] for r in _conn.execute("PRAGMA table_info(pages)")}
            if "date" not in cols:
                _conn.execute("ALTER TABLE pages ADD COLUMN date TEXT DEFAULT ''")
            if "star" not in cols:
                _conn.execute("ALTER TABLE pages ADD COLUMN star INTEGER DEFAULT 0")
            if "src" not in cols:
                _conn.execute("ALTER TABLE pages ADD COLUMN src TEXT DEFAULT ''")
            if "orphan_json" not in cols:
                _conn.execute("ALTER TABLE pages ADD COLUMN orphan_json TEXT DEFAULT '[]'")
            if "text_locked" not in cols:
                _conn.execute("ALTER TABLE pages ADD COLUMN text_locked INTEGER DEFAULT 0")
            if "boxes_locked" not in cols:
                _conn.execute("ALTER TABLE pages ADD COLUMN boxes_locked INTEGER DEFAULT 0")
            _conn.commit()
        return _conn


def q(sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
    with _lock:
        return conn().execute(sql, tuple(args)).fetchall()


def one(sql: str, args: Iterable[Any] = ()) -> sqlite3.Row | None:
    with _lock:
        return conn().execute(sql, tuple(args)).fetchone()


def x(sql: str, args: Iterable[Any] = ()) -> None:
    with _lock:
        c = conn()
        c.execute(sql, tuple(args))
        c.commit()


# ---------------- books ----------------

def add_book(title: str, seq: int = 0, year: int | None = None, term: str = "", note: str = "") -> str:
    bid = uid()
    x("INSERT INTO books(id,title,seq,year,term,note,created_at) VALUES(?,?,?,?,?,?,?)",
      (bid, title, seq, year, term, note, now()))
    return bid


def books() -> list[sqlite3.Row]:
    return q("SELECT * FROM books ORDER BY COALESCE(year,9999), seq, title")


def pages_of(book_id: str) -> list[sqlite3.Row]:
    return q("SELECT * FROM pages WHERE book_id=? ORDER BY page_no", (book_id,))


def page(page_id: str) -> sqlite3.Row | None:
    return one("SELECT * FROM pages WHERE id=?", (page_id,))


def page_by_no(book_id: str, page_no: int) -> sqlite3.Row | None:
    return one("SELECT * FROM pages WHERE book_id=? AND page_no=?", (book_id, page_no))


def next_page_no(book_id: str) -> int:
    r = one("SELECT MAX(page_no) m FROM pages WHERE book_id=?", (book_id,))
    return int(r["m"] or 0) + 1


def add_page(book_id: str, page_no: int, image_path: str, width: int = 0, height: int = 0,
             src: str = "") -> str:
    pid = uid()
    t = now()
    x("INSERT INTO pages(id,book_id,page_no,image_path,width,height,status,src,created_at,updated_at) "
      "VALUES(?,?,?,?,?,?, 'pending', ?, ?,?)", (pid, book_id, page_no, image_path, width, height, src, t, t))
    return pid


def src_exists(book_id: str, src: str) -> bool:
    """这本书里这个源文件是不是已经导过了（重复导入时跳过）。"""
    if not src:
        return False
    return one("SELECT 1 FROM pages WHERE book_id=? AND src=? LIMIT 1", (book_id, src)) is not None


def delete_page(pid: str) -> None:
    """导入失败时把半成品页删掉，别在书目里留空页。"""
    x("DELETE FROM pages WHERE id=?", (pid,))


def delete_book(book_id: str) -> None:
    """删掉一本日记：页、改动记录、图表都清掉，字库里的字图保留（只是失去页码指向）。"""
    for row in pages_of(book_id):
        x("DELETE FROM edits WHERE page_id=?", (row["id"],))
        x("DELETE FROM figures WHERE page_id=?", (row["id"],))
    x("DELETE FROM pages WHERE book_id=?", (book_id,))
    x("DELETE FROM books WHERE id=?", (book_id,))


def fill_missing_dates(book_id: str, overwrite: bool = False) -> int:
    """按页序把空着的日期补成上一页的日期（日记同一天常连写几页）。返回补了几页。"""
    cur = ""
    n = 0
    for p in pages_of(book_id):
        d = (p["date"] or "").strip()
        if d:
            if not overwrite:
                cur = d
                continue
        if cur:
            x("UPDATE pages SET date=?, updated_at=? WHERE id=?",
              (cur, now(), p["id"]))
            n += 1
    return n


def update_book(book_id: str, title: str | None = None, year: int | None = None,
                term: str | None = None, note: str | None = None) -> None:
    sets, args = [], []
    for col, val in (("title", title), ("year", year), ("term", term), ("note", note)):
        if val is not None:
            sets.append(f"{col}=?")
            args.append(val)
    if not sets:
        return
    args.append(book_id)
    x(f"UPDATE books SET {','.join(sets)} WHERE id=?", args)


def sync_pending(pid, chars):
    """缓存待识别字图，正文仍为索引依据。只更新程序自己生成的缓存。"""
    from .config import CROP_DIR
    from . import pipeline

    old = {r["char_idx"]: r for r in q(
        "SELECT * FROM char_lib WHERE page_id=? AND source='pending' AND ch='△'", (pid,))}
    for i, c in enumerate(chars):
        if c.get("st") != "unknown" or c.get("yolo_missing"):
            continue
        if c["x1"]-c["x0"] < 3 or c["y1"]-c["y0"] < 3:
            continue
        key = ",".join(str(c[k]) for k in ("x0", "y0", "x1", "y1"))
        row = old.pop(i, None)
        if row and row["note"] == key and Path(row["crop_path"]).is_file():
            continue
        folder = CROP_DIR / "_pending"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            crop = pipeline.crop_char(str(pipeline.page_image_path(pid)), c, str(folder / f"{pid}_{i}.jpg"))
        except OSError:
            continue  # 缓存不可写时仍可在待识别区查看原图
        if crop:
            if row:
                x("UPDATE char_lib SET crop_path=?,note=? WHERE id=?", (crop, key, row["id"]))
            else:
                add_char_image("△", crop, pid, i, source="pending", note=key)
    for row in old.values():
        x("DELETE FROM char_lib WHERE id=? AND source='pending'", (row["id"],))


def pending_chars():
    """按当前正文建立待识别列表，改字、撤销、移动字框后不会留下过期样本。"""
    for p in q("""SELECT id,page_no,date,chars_json FROM pages
                  WHERE chars_json LIKE '%△%' OR chars_json LIKE '%"unknown"%'
                  ORDER BY book_id,page_no"""):
        for i, c in enumerate(json.loads(p["chars_json"])):
            if c.get("st") == "unknown" or (c.get("t") == "△" and c.get("st") not in ("deleted", "figure")):
                yield p["id"], p["page_no"], i, c


def valid_reading(text: str) -> bool:
    return (text.isprintable() and text.strip() == text and text not in ("△", "▢")
            and (len(text) == 1 or (text.isascii() and text.isalpha())))


def resolve_pending(pid, idx, expected, text, *, allow_locked=False):
    """仅替换预览过的待识别记录。正文、样本和修改历史一次提交。"""
    from . import pipeline
    from .config import CROP_DIR

    if not valid_reading(text):
        raise ValueError("请输入一个字或一个英文单词。")
    if expected["text_locked"] and not allow_locked:
        raise ValueError("正文已锁定，请确认本次单字回填。")
    chars = [dict(c) for c in expected["chars"]]
    if not 0 <= idx < len(chars):
        raise ValueError("待识别位置已变更，请重新选择。")
    c = chars[idx]
    before = c["t"]
    if c.get("st") in ("deleted", "figure") or (before != "△" and c.get("st") != "unknown"):
        raise ValueError("这个字已不在待识别列表中。")
    c.update(orig=c.get("orig") or before, t=text, st="fixed")
    cid = uuid.uuid4().hex
    path = CROP_DIR / f"{cid}.jpg"
    revision = now()
    crop = ""
    try:
        if not c.get("yolo_missing") and c["x1"]-c["x0"] >= 3 and c["y1"]-c["y0"] >= 3:
            crop = pipeline.crop_char(str(pipeline.page_image_path(pid)), c, str(path))
        phash = pipeline.dhash(crop) if crop else ""
        with _lock, conn() as con:
            live = load_page(pid)
            if not live or live["chars"] != expected["chars"]:
                raise ValueError("原页已变更，请刷新后重新选择。")
            updated = con.execute(
                "UPDATE pages SET chars_json=?, updated_at=? WHERE id=? AND updated_at=? AND text_locked=?",
                (json.dumps(chars, ensure_ascii=False), revision, pid, expected["updated_at"], expected["text_locked"]))
            if updated.rowcount != 1 or expected["id"] != pid:
                raise ValueError("原页已变更，请刷新后重新选择。")
            pending = con.execute("SELECT * FROM char_lib WHERE page_id=? AND char_idx=? "
                                  "AND source='pending' AND ch='△'", (pid, idx)).fetchall()
            con.execute("DELETE FROM char_lib WHERE page_id=? AND char_idx=? AND source='pending' AND ch='△'",
                        (pid, idx))
            if crop:
                con.execute("INSERT INTO char_lib(id,ch,crop_path,page_id,char_idx,phash,source,note,created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?)", (cid, text, crop, pid, idx, phash, "manual", "", now()))
            con.execute("INSERT INTO edits(id,page_id,char_idx,kind,before,after,ts) VALUES(?,?,?,?,?,?,?)",
                        (uid(), pid, idx, "fix", before, text, now()))
    except Exception:
        if crop:
            path.unlink(missing_ok=True)
        raise
    return dict(pid=pid, idx=idx, revision=revision, pending=pending, cid=cid,
                crop=crop, before=expected["chars"][idx], text=text)


def undo_pending(change):
    """仅撤销刚回填的这一处，拒绝覆盖其后保存的页面。"""
    pid, idx = change["pid"], change["idx"]
    with _lock, conn() as con:
        page = load_page(pid)
        if not page or page["updated_at"] != change["revision"]:
            raise ValueError("原页已变更，无法安全撤销。")
        chars = page["chars"]
        chars[idx] = change["before"]
        updated = con.execute("UPDATE pages SET chars_json=?, updated_at=? WHERE id=? AND updated_at=?",
                              (json.dumps(chars, ensure_ascii=False), now(), pid, change["revision"]))
        if updated.rowcount != 1:
            raise ValueError("原页已变更，无法安全撤销。")
        con.execute("DELETE FROM char_lib WHERE id=? AND page_id=?", (change["cid"], pid))
        for row in change["pending"]:
            con.execute("INSERT INTO char_lib(id,ch,crop_path,page_id,char_idx,phash,source,note,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?)", tuple(row))
        con.execute("INSERT INTO edits(id,page_id,char_idx,kind,before,after,ts) VALUES(?,?,?,?,?,?,?)",
                    (uid(), pid, idx, "fix", change["text"], chars[idx]["t"], now()))
    if change["crop"]:
        try:
            Path(change["crop"]).unlink(missing_ok=True)
        except OSError:
            pass  # 数据库已经恢复，孤立文件不参与检索


def unknown_chars(book_id: str) -> list[dict]:
    """整本里所有“待确认”的字，供字库自动补全用。"""
    out = []
    for p in pages_of(book_id):
        page = load_page(p["id"])
        if not page:
            continue
        for i, c in enumerate(page["chars"]):
            if c.get("st") == "unknown":
                out.append({
                    "page_id": p["id"], "page_no": p["page_no"],
                    "date": page.get("date") or "", "idx": i,
                    "ch": c, "image": page["image_path"],
                })
    return out


def backup_db(tag: str = "auto", keep: int = 30) -> str:
    """把当前库整份备份到 data/backups/。手工调框很贵，任何可能改框的操作前都先存一份。"""
    from .config import BACKUP_DIR

    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 10**9:09d}"
    name = f"foxy-{stamp}-{tag}.db" if tag else f"foxy-{stamp}.db"
    target = BACKUP_DIR / name
    src = conn()
    dst = sqlite3.connect(str(target))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
    olds = sorted(BACKUP_DIR.glob("foxy-*.db"), key=lambda p: p.stat().st_mtime)
    for p in olds[:-keep]:
        try:
            p.unlink()
        except OSError:
            pass
    return str(target)


def save_page(pid: str, *, lines: list | None = None, chars: list | None = None,
              orphans: list | None = None,
              status: str | None = None, note: str | None = None, engine: str | None = None,
              date: str | None = None) -> None:
    sets, args = [], []
    if lines is not None:
        sets.append("lines_json=?"); args.append(json.dumps(lines, ensure_ascii=False))
    if chars is not None:
        for c in chars:
            if c.get("t") == "△" and c.get("st", "ok") in ("ok", "fixed"):
                c["st"] = "unknown"
                c.pop("punct", None)
        sets.append("chars_json=?"); args.append(json.dumps(chars, ensure_ascii=False))
    if orphans is not None:
        sets.append("orphan_json=?"); args.append(json.dumps(orphans, ensure_ascii=False))
    if status is not None:
        sets.append("status=?"); args.append(status)
    if note is not None:
        sets.append("note=?"); args.append(note)
    if date is not None:
        sets.append("date=?"); args.append(date)
    if engine is not None:
        sets.append("engine=?"); args.append(engine)
    sets.append("updated_at=?"); args.append(now())
    args.append(pid)
    x(f"UPDATE pages SET {', '.join(sets)} WHERE id=?", args)
    if chars is not None:
        sync_pending(pid, chars)


def load_page(pid: str) -> dict | None:
    r = page(pid)
    if not r:
        return None
    d = dict(r)
    d["lines"] = json.loads(d.pop("lines_json") or "[]")
    d["chars"] = json.loads(d.pop("chars_json") or "[]")
    d["orphans"] = json.loads(d.pop("orphan_json", "[]") or "[]")
    return d


def page_stats() -> dict:
    rows = q("SELECT status, COUNT(*) c FROM pages GROUP BY status")
    d = {r["status"]: r["c"] for r in rows}
    d["total"] = sum(d.values())
    d["lib"] = one("SELECT COUNT(*) c FROM char_lib")["c"]
    return d


# ---------------- char library ----------------

def add_char_image(ch: str, crop_path: str, page_id: str | None, char_idx: int | None,
                   phash: str = "", source: str = "manual", note: str = "") -> str:
    cid = uid()
    x("INSERT INTO char_lib(id,ch,crop_path,page_id,char_idx,phash,source,note,created_at) "
      "VALUES(?,?,?,?,?,?,?,?,?)", (cid, ch, crop_path, page_id, char_idx, phash, source, note, now()))
    return cid


def search_chars(ch: str, limit: int = 200) -> list[sqlite3.Row]:
    return q("SELECT * FROM char_lib WHERE ch=? ORDER BY created_at DESC LIMIT ?", (ch, limit))


def chars_with_phash(limit: int = 5000) -> list[sqlite3.Row]:
    return q(
        "SELECT c.*, p.date AS page_date, p.book_id AS book_id, p.page_no AS page_no "
        "FROM char_lib c LEFT JOIN pages p ON p.id = c.page_id "
        "WHERE c.phash<>'' AND c.ch<>'△' ORDER BY c.created_at DESC LIMIT ?",
        (limit,),
    )


def char_counts() -> list[sqlite3.Row]:
    """每个字有多少张样本（只查计数，不碰图片）。"""
    return q("SELECT ch, COUNT(*) AS n FROM char_lib GROUP BY ch ORDER BY ch")


def chars_of(ch: str, limit: int = 200, offset: int = 0) -> list[sqlite3.Row]:
    """某个字的样本，分页取。"""
    return q(
        "SELECT c.*, p.date AS page_date FROM char_lib c "
        "LEFT JOIN pages p ON p.id = c.page_id WHERE c.ch=? "
        "ORDER BY c.created_at DESC LIMIT ? OFFSET ?",
        (ch, limit, offset),
    )


def chars_in(chlist: list[str], limit: int = 200, offset: int = 0) -> list[sqlite3.Row]:
    """一组字（比如同一拼音首字母）的样本，分页取。"""
    if not chlist:
        return []
    marks = ",".join("?" * len(chlist))
    return q(
        "SELECT c.*, p.date AS page_date FROM char_lib c "
        "LEFT JOIN pages p ON p.id = c.page_id WHERE c.ch IN (" + marks + ") "
        "ORDER BY c.ch, c.created_at DESC LIMIT ? OFFSET ?",
        tuple(chlist) + (limit, offset),
    )


def chars_page(limit: int = 200, offset: int = 0) -> list[sqlite3.Row]:
    return q(
        "SELECT c.*, p.date AS page_date FROM char_lib c "
        "LEFT JOIN pages p ON p.id = c.page_id "
        "ORDER BY c.ch, c.created_at DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )


def char_rows_of_page(page_id: str) -> list[sqlite3.Row]:
    """这一页已经入过库的字（用于重复入库时跳过同一写法）。"""
    return q("SELECT ch, phash, crop_path FROM char_lib WHERE page_id=?", (page_id,))


def clear_page_chars(page_id: str) -> int:
    """清掉某一页的全部字库样本（图片文件一起删），返回条数。"""
    rows = char_rows_of_page(page_id)
    for r in rows:
        try:
            Path(r["crop_path"]).unlink(missing_ok=True)
        except Exception:
            pass
    x("DELETE FROM char_lib WHERE page_id=?", (page_id,))
    return len(rows)


def delete_char_image(cid: str) -> None:
    r = one("SELECT * FROM char_lib WHERE id=?", (cid,))
    if r:
        try:
            Path(r["crop_path"]).unlink(missing_ok=True)
        except Exception:
            pass
        x("DELETE FROM char_lib WHERE id=?", (cid,))


def add_edit(page_id: str, char_idx: int, kind: str, before: str, after: str) -> None:
    x("INSERT INTO edits(id,page_id,char_idx,kind,before,after,ts) VALUES(?,?,?,?,?,?,?)",
      (uid(), page_id, char_idx, kind, before, after, now()))


def edits_of(page_id: str) -> list[sqlite3.Row]:
    return q("SELECT * FROM edits WHERE page_id=? ORDER BY ts", (page_id,))


def toggle_star(pid: str) -> int:
    r = one("SELECT star FROM pages WHERE id=?", (pid,))
    v = 0 if (r and r["star"]) else 1
    x("UPDATE pages SET star=? WHERE id=?", (v, pid))
    return v


def add_figure(page_id: str, path: str, box: tuple[int, int, int, int], note: str = "") -> str:
    fid = uid()
    x("INSERT INTO figures(id,page_id,x0,y0,x1,y1,path,note,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
      (fid, page_id, box[0], box[1], box[2], box[3], path, note, now()))
    return fid


def figures_of(page_id: str) -> list[sqlite3.Row]:
    return q("SELECT * FROM figures WHERE page_id=? ORDER BY created_at", (page_id,))


def get_setting(key: str, default: str = "") -> str:
    r = one("SELECT value FROM settings WHERE key=?", (key,))
    return r["value"] if r else default


def set_setting(key: str, value: str) -> None:
    x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key, value))

def set_page_lock(pid: str, which: str, on: bool) -> None:
    """which: "text" 或 "boxes"。确定过的东西就别再被顺手改掉了。"""
    if which not in ("text", "boxes"):
        raise ValueError(which)
    col = "text_locked" if which == "text" else "boxes_locked"
    x(f"UPDATE pages SET {col}=?, updated_at=? WHERE id=?",
      (1 if on else 0, now(), pid))
