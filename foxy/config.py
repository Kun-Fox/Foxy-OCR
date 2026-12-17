"""全局配置与路径。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "Foxy-OCR"
VERSION = "0.12.1"

# 打包后 __file__ 在 _internal/foxy/ 里，数据要落在 exe 旁边，不方便就落用户目录
if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent.parent

# 数据目录可用环境变量覆盖，默认放在仓库 data/ 下（已 gitignore）
DATA_DIR = Path(os.environ.get("FOXY_DATA", ROOT / "data")).resolve()
DB_PATH = DATA_DIR / "foxy.db"
CROP_DIR = DATA_DIR / "chars"
CACHE_DIR = DATA_DIR / "cache"
THUMB_DIR = DATA_DIR / "thumbs"
FIG_DIR = DATA_DIR / "figures"
BACKUP_DIR = DATA_DIR / "backups"

for _p in (DATA_DIR, CROP_DIR, CACHE_DIR, THUMB_DIR, FIG_DIR, BACKUP_DIR):
    _p.mkdir(parents=True, exist_ok=True)


def _load_keys() -> dict:
    """依次尝试环境变量、workspace 的 ocr_keys.json、data/ocr_keys.json。"""
    global KEYS_PATH
    candidates = [
        Path(os.environ.get("FOXY_KEYS", "")) if os.environ.get("FOXY_KEYS") else None,
        ROOT / "ocr_keys.json",
        ROOT.parent / "ocr_keys.json",
        DATA_DIR / "ocr_keys.json",
    ]
    for c in candidates:
        if c and c.is_file():
            try:
                data = json.loads(c.read_text(encoding="utf-8"))
            except Exception:
                continue
            KEYS_PATH = c
            return data
    return {}


KEYS_PATH: Path | None = None
KEYS = _load_keys()

DEFAULT_KEYS = Path(KEYS_PATH) if KEYS_PATH else (ROOT.parent / "ocr_keys.json")


def azure_cfg() -> dict | None:
    """Azure 只用来取行框；没配就返回 None。"""
    az = KEYS.get("azure") or {}
    if not az.get("endpoint") or not az.get("key"):
        return None
    return az


def qwen_cfg() -> dict:
    q = KEYS.get("qwen") or {}
    model = q.get("model") or ""
    # 账户里实际可用的是 qwen3.5-ocr；qwen-vl-max 在该账户返回 model_not_found
    if model in ("", "qwen-vl-max"):
        model = "qwen3.5-ocr"
    return {
        "key": q.get("key") or os.environ.get("DASHSCOPE_API_KEY", ""),
        "base_url": q.get("base_url") or "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": model,
    }
