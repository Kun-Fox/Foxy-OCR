import sys

sys.path.insert(0, ".")

from foxy.textbuild import build_paragraphs, build_text  # noqa: E402


def ch(t, line, **kw):
    d = {"t": t, "line": line, "x0": 100, "x1": 140, "y0": 0, "y1": 80}
    d.update(kw)
    return d


# 英文连写：跨行也要拼成一个词，不换行、不断段
chars = [ch("我", 0), ch("f", 0, en=True), ch("o", 1, en=True),
         ch("x", 1, en=True), ch("y", 2, en=True), ch("。", 2)]
text, _, _ = build_text(chars)
assert text == "我foxy。", repr(text)
assert build_paragraphs(chars) == ["我foxy。"], build_paragraphs(chars)

# 没标英文的，仍然按行断开
plain = [ch("你", 0), ch("好", 1)]
assert build_text(plain)[0] == "你\n好"

# 缩进才是分段信号
two = [ch("你", 0), ch("好", 1, x0=200)]
assert build_paragraphs(two) == ["你", "好"], build_paragraphs(two)

print("ALL PASS")
