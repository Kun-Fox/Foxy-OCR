"""similar.rank 的离线测试：距离优先、日期次之。"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "data" / "_test_sim"
os.environ["FOXY_DATA"] = str(TMP)
shutil.rmtree(TMP, ignore_errors=True)
sys.path.insert(0, str(ROOT))

from foxy import similar  # noqa: E402


class R(dict):
    def __getitem__(self, k):
        return dict.__getitem__(self, k)


rows = [
    R(phash="ffffffffffffffff", page_date="2023-01-29",
      page_id="p1", char_idx=1, ch="甲", crop_path="a.png"),
    R(phash="0000000000000000", page_date="2023-02-01",
      page_id="p2", char_idx=2, ch="乙", crop_path="b.png"),
    R(phash="0000000000000001", page_date="2023-01-30",
      page_id="p3", char_idx=3, ch="丙", crop_path="c.png"),
]

got = similar.rank("0000000000000000", rows, near_date="2023-01-30")
assert [r["ch"] for _, _, r in got] == ["乙", "丙", "甲"], [r["ch"] for *_, r in got]
assert got[0][0] == 0 and got[1][0] == 1

# 日期相同时不应改变距离顺序
got2 = similar.rank("0000000000000000", rows)
assert [r["ch"] for _, _, r in got2][:2] == ["乙", "丙"]

assert similar.date_gap(None, "2023-01-01") == 9999
assert similar.date_gap("2023-01-01", "2023-01-03") == 2
print("ALL PASS")
