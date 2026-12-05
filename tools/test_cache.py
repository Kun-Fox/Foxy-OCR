"""渲染图缺失检测与修复。"""
import os
import shutil
from pathlib import Path
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="foxy_cache_")
os.environ["FOXY_DATA"] = TMP
sys.path.insert(0, ".")

from foxy import db, pipeline  # noqa: E402

SRC = str(Path(__file__).resolve().parent / "fixtures" / "page1.png")

bid = db.add_book("测试本", 0, 2023, "测试")
pid = db.add_page(bid, 1, SRC, src=SRC)
cache = pipeline.page_image_path(pid)
cache.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(SRC, cache)

assert pipeline.missing_cache(bid) == [], "缓存图在时不该报缺失"

cache.unlink()
missing = pipeline.missing_cache(bid)
assert len(missing) == 1 and missing[0]["id"] == pid, f"应该报 1 页缺失，实际 {len(missing)}"

assert pipeline.rebuild_cache(pid) is True, "有原图时应该能重建"
assert cache.exists() and cache.stat().st_size > 1000, "重建后的图应该正常"
assert pipeline.missing_cache(bid) == [], "修完就不该再报"

# 原图也不在时，不能假装成功
db.x("UPDATE pages SET image_path=? WHERE id=?", (r"D:\不存在\t.png", pid))
cache.unlink(missing_ok=True)
assert pipeline.rebuild_cache(pid) is False, "原图都没有时应该返回 False"

print("ALL PASS")
shutil.rmtree(TMP, ignore_errors=True)
