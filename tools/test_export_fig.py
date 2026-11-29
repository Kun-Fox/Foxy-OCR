"""导出时图表要跟着页走：md 里有图片链接，docx 里有内嵌图片。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")

TMP = Path(tempfile.mkdtemp(prefix="foxy_exp_"))
os.environ["FOXY_DATA"] = str(TMP)

from foxy import config, db  # noqa: E402

from PIL import Image  # noqa: E402

bid = db.add_book("图表测试", 0, 2023, "高三上")
book = [b for b in db.books() if b["id"] == bid][0]
pid = db.add_page(bid, 1, "x.png")

# 造一张图当「图表」
fig = config.FIG_DIR / f"{pid}_t.png"
fig.parent.mkdir(parents=True, exist_ok=True)
Image.new("RGB", (120, 80), (200, 30, 30)).save(fig)
db.add_figure(pid, str(fig), (10, 10, 130, 90), "红块")

# 一页两个字，方便看正文
page = db.load_page(pid)
page["chars"] = [
    {"t": "日", "x0": 10, "y0": 10, "x1": 60, "y1": 60, "line": 0, "st": "ok"},
    {"t": "记", "x0": 60, "y0": 10, "x1": 110, "y1": 60, "line": 0, "st": "ok"},
]
db.save_page(pid, chars=page["chars"], status="todo", date="2023-01-29")

from foxy.export import write_docx, write_markdown  # noqa: E402

md = TMP / "o.md"
dx = TMP / "o.docx"
write_markdown(book, str(md))
write_docx(book, str(dx))
text = md.read_text(encoding="utf-8")
ok_md = "2023-01-29" in text and "![" in text and fig.name in text

from docx import Document  # noqa: E402

doc = Document(str(dx))
pics = len(doc.inline_shapes)
ok_docx = pics == 1 and any("日记" in p.text or "日" in p.text for p in doc.paragraphs)

print("md 带图链接", ok_md, "| docx 内嵌图", pics, "| 页标题", "2023-01-29" in text)
shutil.rmtree(TMP, ignore_errors=True)
assert ok_md and ok_docx, "导出图表没跟上"
print("ALL PASS")




