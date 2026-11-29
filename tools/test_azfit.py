"""Azure 行框对齐两个纯函数：不联网，只测合并/劈开的正确性。"""
import sys

sys.path.insert(0, ".")
from foxy import azlayout  # noqa: E402


def check(name, cond):
    print(("OK " if cond else "FAIL ") + name)
    if not cond:
        raise SystemExit(1)


def main():
    boxes = [(0, 100, 800, 160), (0, 200, 800, 260), (0, 300, 800, 360)]
    got = azlayout.fit_count(boxes, 2)
    check("合并成 2 行", len(got) == 2 and got[0][1] == 100 and got[1][1] == 300)
    got = azlayout.fit_count(boxes, 3)
    check("3 行不动", len(got) == 3)
    got = azlayout.fit_count(boxes, 5)
    check("劈成 5 行", len(got) == 5 and all(len(b) == 4 for b in got))
    check("空输入", azlayout.fit_count([], 3) is None and azlayout.fit_count(boxes, 0) is None)

    def line(y, txt):
        chars = [(ch, (i * 50, y, i * 50 + 45, y + 50)) for i, ch in enumerate(txt)]
        return {"text": txt, "chars": chars}

    lines = [line(100, "第一行字"), line(200, "第二行"), line(300, "第三行字")]
    got = azlayout.fit_lines(lines, 2)
    check("行合并成 2", len(got) == 2 and got[0]["text"] == "第一行字第二行")
    got = azlayout.fit_lines(lines, 3)
    check("行数一致", len(got) == 3)
    got = azlayout.fit_lines(lines, 4)
    check("劈开最长行", len(got) == 4)
    check("空输入", azlayout.fit_lines([], 2) is None and azlayout.fit_lines(lines, 0) is None)
    print("ALL PASS")


if __name__ == "__main__":
    main()
