"""逐个探活百炼上的视觉模型，只发一句极小的请求，看能不能用。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

KEYS = json.loads(Path(r"D:\Documents\deepseek-harness\default-workspace\ocr_keys.json").read_text(encoding="utf-8"))
cfg = KEYS["qwen"]
url = cfg["base_url"].rstrip("/") + "/chat/completions"
mods = [
    "qwen3-vl-plus",
    "qwen3-vl-flash",
    "qwen2.5-vl-72b-instruct",
    "qwen-vl-max-latest",
    "qwen-vl-max",
    "qwen3.5-ocr",
]

for m in mods:
    body = {
        "model": m,
        "messages": [{"role": "user", "content": "回复一个字：好"}],
        "max_tokens": 8,
    }
    try:
        r = requests.post(url, headers={"Authorization": "Bearer " + cfg["key"]}, json=body, timeout=30)
        if r.status_code == 200:
            j = r.json()
            txt = (j.get("choices") or [{}])[0].get("message", {}).get("content", "")
            print(f"{m:28s} OK   {txt!r}")
        else:
            try:
                err = r.json().get("error") or r.json()
                code = err.get("code") or err.get("type")
                msg = (err.get("message") or "")[:80]
            except Exception:  # noqa: BLE001
                code, msg = "", r.text[:80]
            print(f"{m:28s} {r.status_code} {code} {msg}")
    except Exception as e:  # noqa: BLE001
        print(f"{m:28s} EXC {type(e).__name__} {e}")
