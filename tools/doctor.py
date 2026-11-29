"""环境自检：出问题时先跑这个，比猜快。

    python tools/doctor.py
"""
from __future__ import annotations

import json
import os
import platform
import socket
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def line(ok: bool | None, name: str, detail: str = "") -> None:
    mark = "OK  " if ok else ("??  " if ok is None else "FAIL")
    print(f"{mark} {name}{('：' + detail) if detail else ''}")


def main() -> int:
    bad = 0
    print("== 环境 ==")
    line(sys.version_info >= (3, 10), "Python", platform.python_version())
    line(True, "系统", f"{platform.system()} {platform.release()}")
    for mod in ("PySide6", "cv2", "numpy", "docx", "PIL"):
        try:
            __import__(mod)
            line(True, f"依赖 {mod}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            line(False, f"依赖 {mod}", str(e))

    print("\n== 数据 ==")
    from foxy import config

    line(config.DATA_DIR.exists(), "数据目录", str(config.DATA_DIR))
    if config.DB_PATH.exists():
        try:
            con = sqlite3.connect(config.DB_PATH)
            books = con.execute("SELECT COUNT(*) FROM books").fetchone()[0]
            pages = con.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
            chars = con.execute("SELECT COUNT(*) FROM char_lib").fetchone()[0]
            con.close()
            line(True, "数据库", f"{books} 本 / {pages} 页 / 字库 {chars} 条")
        except Exception as e:  # noqa: BLE001
            bad += 1
            line(False, "数据库", str(e))
    else:
        line(None, "数据库", "还没有（第一次导入后才会出现）")

    print("\n== 密钥 ==")
    keys_path = None
    for cand in (os.environ.get("FOXY_KEYS"), ROOT.parent / "ocr_keys.json", config.DATA_DIR / "ocr_keys.json"):
        if cand and Path(cand).exists():
            keys_path = Path(cand)
            break
    line(keys_path is not None, "ocr_keys.json", str(keys_path or "没找到"))
    cfg = {}
    if keys_path:
        try:
            data = json.loads(keys_path.read_text(encoding="utf-8"))
            cfg = data
            q = data.get("qwen") or {}
            line(bool(q.get("key")), "qwen key", "已填" if q.get("key") else "空")
            try:
                eff = config.qwen_cfg().get("model") or "qwen3.5-ocr"
            except Exception:  # noqa: BLE001
                eff = q.get("model") or "qwen3.5-ocr"
            line(True, "qwen 实际用的 model", eff)
            az = data.get("azure") or {}
            line(bool(az.get("endpoint") and az.get("key")), "azure（可选，用来取行框）",
                 az.get("endpoint") or "未填")
        except Exception as e:  # noqa: BLE001
            bad += 1
            line(False, "读取密钥", str(e))

    print("\n== 网络 ==")
    hosts = [("dashscope.aliyuncs.com", 443)]
    ep = (cfg.get("azure") or {}).get("endpoint") or ""
    if ep:
        hosts.append((urlparse(ep if "://" in ep else "https://" + ep).hostname, 443))
    for host, port in hosts:
        try:
            with socket.create_connection((host, port), timeout=5):
                line(True, f"连得上 {host}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            line(False, f"连不上 {host}", str(e))

    print("\n== 结论 ==")
    if bad:
        print(f"{bad} 项有问题，先把上面的 FAIL 解决。")
        return 1
    print("没发现问题，可以直接开程序。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
