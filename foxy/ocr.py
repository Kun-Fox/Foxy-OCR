"""OCR 客户端：通义千问 qwen3.5-ocr（OpenAI 兼容接口）。"""
from __future__ import annotations

import base64
import io
import time

import requests
from PIL import Image, ImageOps

from .config import qwen_cfg

PROMPT = """你是手写中文日记的转写员。请严格按图片中的物理行逐行转写：图片里每一行字，输出一行文本，\
按从上到下的顺序，不要合并多行，也不要拆分一行。

规则：
1. 只输出转写内容，不要解释、不要编号、不要 Markdown 代码块。
2. 看不清的字用 △ 代替。
3. 纸背透过来的镜像字、反字，不要转写。
4. 被划掉（中间划线、涂黑）的内容不要转写。
5. 标点照原样；原文没有标点就不要添加。
6. 空行不要输出。"""


def _encode(path: str, max_edge: int = 2600, quality: int = 90) -> str:
    im = Image.open(path)
    im = ImageOps.exif_transpose(im).convert("RGB")
    w, h = im.size
    scale = min(1.0, max_edge / max(w, h))
    if scale < 1.0:
        im = im.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def transcribe(path: str, model: str | None = None, timeout: int = 120) -> list[str]:
    cfg = qwen_cfg()
    if not cfg["key"]:
        raise RuntimeError("未配置 qwen key（ocr_keys.json 的 qwen.key）")
    payload = {
        "model": model or cfg["model"],
        "temperature": 0.01,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": _encode(path)}},
                {"type": "text", "text": PROMPT},
            ],
        }],
    }
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {cfg['key']}", "Content-Type": "application/json"}
    last = None
    for attempt in range(4):
        try:
            r = requests.post(url, json=payload, headers=headers, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(2 + attempt * 3)
                continue
            r.raise_for_status()
            txt = r.json()["choices"][0]["message"]["content"]
            return tidy(txt)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(2 + attempt * 3)
    raise RuntimeError(f"OCR 失败: {last}")


def tidy(text: str) -> list[str]:
    lines = []
    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        s = s.strip("`").strip()
        if s.startswith("```"):
            continue
        lines.append(s)
    return lines
