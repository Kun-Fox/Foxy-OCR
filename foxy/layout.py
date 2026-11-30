"""版面切分：把页面照片扶正裁出来，找出文本行，再把每行切成逐字的框。

顺序：
1. detect_page：找白色纸面 → 透视变换 → 去倾斜；输出"干净页"（后续显示与框坐标都用它）
2. find_bands：墨迹行投影 → 文本带
3. split_chars：带内按墨迹质量切分，切点吸附到投影谷底

OCR 只负责"这一行是什么字"，几何全部由这里给出。
"""
from __future__ import annotations

import numpy as np
import cv2


_BAD_IMAGE = (
    "读不了这张图：{path}\n"
    "常见原因：手机拍的 HEIC/HEIF，或者文件没拷完整。"
    "用相册「导出为 JPG」/截图后再导入就行。")

# 中文/英文标点：不单独建框（见 split_page 末尾）
PUNCT_SET = set("，。、；：？！…—－·「」『』（）《》〈〉【】“”‘’\"'.,;:?!()[]{}<>~～—-")


def imread_gray(path: str) -> np.ndarray:
    data = np.fromfile(path, dtype=np.uint8)  # 兼容后缀与实际格式不一致
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(_BAD_IMAGE.format(path=path))
    return img


def imread_color(path: str) -> np.ndarray:
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(_BAD_IMAGE.format(path=path))
    return img


def _order_pts(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)


def deskew(gray: np.ndarray) -> tuple[np.ndarray, float]:
    """用长横线（笔记本印刷线）估计残余倾角，返回（旋转后的图, 角度）。"""
    h, w = gray.shape
    s = 1000.0 / max(h, w)
    small = cv2.resize(gray, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(small, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=70,
                            minLineLength=int(small.shape[1] * 0.25), maxLineGap=25)
    if lines is None:
        return gray, 0.0
    angs = []
    for l in np.asarray(lines).reshape(-1, 4):
        x1, y1, x2, y2 = map(int, l)
        if x2 == x1:
            continue
        a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        if abs(a) < 12:
            angs.append(a)
    if len(angs) < 6:
        return gray, 0.0
    angle = float(np.median(angs))
    if abs(angle) < 0.15:
        return gray, 0.0

    def _residual(a: float) -> float:
        M = cv2.getRotationMatrix2D((small.shape[1] / 2, small.shape[0] / 2), a, 1.0)
        rot = cv2.warpAffine(small, M, (small.shape[1], small.shape[0]),
                             flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)
        ls = cv2.HoughLinesP(cv2.Canny(rot, 50, 150), 1, np.pi / 720, threshold=70,
                             minLineLength=int(small.shape[1] * 0.25), maxLineGap=25)
        if ls is None:
            return 99.0
        v = []
        for l in np.asarray(ls).reshape(-1, 4):
            x1, y1, x2, y2 = map(int, l)
            if x2 != x1:
                a2 = np.degrees(np.arctan2(y2 - y1, x2 - x1))
                if abs(a2) < 12:
                    v.append(a2)
        return abs(float(np.median(v))) if v else 99.0

    if _residual(angle) > _residual(-angle):
        angle = -angle
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    out = cv2.warpAffine(gray, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out, angle


def detect_page(color: np.ndarray) -> tuple[np.ndarray, bool]:
    """返回（扶正后的页图, 是否成功检测到纸面）。"""
    h, w = color.shape[:2]
    scale = 900.0 / max(h, w)
    small = cv2.resize(color, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else color
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    _, bright = cv2.threshold(gray, 135, 255, cv2.THRESH_BINARY)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return color, False
    c = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(c) < 0.2 * small.shape[0] * small.shape[1]:
        return color, False
    peri = cv2.arcLength(c, True)
    approx = cv2.approxPolyDP(c, 0.02 * peri, True)
    if len(approx) == 4:
        quad = _order_pts(approx) / scale
    else:
        rect = cv2.minAreaRect(c)
        quad = _order_pts(cv2.boxPoints(rect)) / scale
    (tl, tr, br, bl) = quad
    wA = np.linalg.norm(br - bl); wB = np.linalg.norm(tr - tl)
    hA = np.linalg.norm(tr - br); hB = np.linalg.norm(tl - bl)
    W, H = int(max(wA, wB)), int(max(hA, hB))
    if W < 200 or H < 200:
        return color, False
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], np.float32)
    M = cv2.getPerspectiveTransform(quad, dst)
    warped = cv2.warpPerspective(color, M, (W, H), flags=cv2.INTER_CUBIC)
    if warped.shape[0] > warped.shape[1]:  # 保持竖版
        pass
    else:
        warped = cv2.rotate(warped, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return warped, True


def trim_border(gray: np.ndarray, thr_ratio: float = 0.72) -> tuple[int, int, int, int]:
    """裁掉纸边阴影/装订线的黑边：列中位亮度低于纸面亮度一定比例的列算边界。

    返回 (x0, y0, x1, y1)，是保留区域的右开区间；判不出来时返回整幅。
    """
    h, w = gray.shape
    if h < 40 or w < 40:
        return 0, 0, w, h
    paper = float(np.median(gray[h // 4:h * 3 // 4, w // 4:w * 3 // 4]))
    base = max(paper, 60.0)
    thr = base * thr_ratio
    colmed = np.median(gray, axis=0)
    rowmed = np.median(gray, axis=1)
    xs = np.where(colmed > thr)[0]
    ys = np.where(rowmed > thr)[0]
    if len(xs) < w * 0.3 or len(ys) < h * 0.3:
        return 0, 0, w, h
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    if x1 - x0 < w * 0.4 or y1 - y0 < h * 0.4:
        return 0, 0, w, h
    return x0, y0, x1, y1


def _ink(gray: np.ndarray, thresh: int = 120, margin: float = 0.03) -> np.ndarray:
    ink = (gray < thresh).astype(np.uint8)
    m = int(ink.shape[1] * margin)
    ink[:, :m] = 0
    ink[:, ink.shape[1] - m:] = 0
    top = int(ink.shape[0] * 0.02)
    ink[:top, :] = 0
    ink[ink.shape[0] - top:, :] = 0
    # 笔记本左边的红色竖线（还有装订线）会被当成字，整列笔迹贯穿全高的列直接抹掉
    tall = np.where(ink.sum(axis=0) > 0.45 * ink.shape[0])[0]
    if len(tall):
        ink[:, tall] = 0
    # 印刷横线：整行几乎全是墨，手写不可能这么满
    wide = np.where(ink.sum(axis=1) > 0.5 * ink.shape[1])[0]
    if len(wide):
        ink[wide, :] = 0
    return ink


def detect_rules(gray: np.ndarray) -> list[int]:
    """在左侧页边空白条里找笔记本印刷横线，拟合成等差序列，返回整页的横线 y 坐标。"""
    H, W = gray.shape
    x0, x1 = int(W * 0.02), int(W * 0.06)
    strip = gray[:, x0:x1]
    # 每行的背景亮度（取中间 80% 宽度的中位数），用来做相对阈值
    prof = (strip < (np.median(gray[:, int(W * 0.1):int(W * 0.9)], axis=1)[:, None] - 30)).sum(axis=1)
    thr = max(20, int(0.55 * strip.shape[1]))
    on = prof > thr
    peaks = []
    y = 0
    while y < H:
        if on[y]:
            y0 = y
            while y < H and on[y]:
                y += 1
            peaks.append((y0 + y - 1) / 2)
        else:
            y += 1
    if len(peaks) < 5:
        return []
    diffs = np.diff(peaks)
    diffs = diffs[(diffs > 90) & (diffs < 280)]
    if len(diffs) < 3:
        return []
    hist: dict[int, int] = {}
    for d in diffs:
        hist[int(round(d / 2) * 2)] = hist.get(int(round(d / 2) * 2), 0) + 1
    P = max(hist.items(), key=lambda kv: kv[1])[0]
    near = [d for d in diffs if abs(d - P) <= 12]
    if len(near) >= 2:
        P = float(np.median(near))
    if P < 60 or P > 300:
        return []
    y_ref = peaks[0]
    ks = [int(round((y - y_ref) / P)) for y in peaks]
    A = np.vstack([[1] * len(ks), ks]).T.astype(np.float64)
    b = np.array(peaks, np.float64)
    coef, *_ = np.linalg.lstsq(A, b, rcond=None)
    a0, P = float(coef[0]), float(coef[1])
    kmin = int(np.floor((0 - a0) / P)) - 1
    kmax = int(np.ceil((H - a0) / P)) + 1
    return [int(round(a0 + k * P)) for k in range(kmin, kmax + 1) if -P < a0 + k * P < H + P]


def bands_from_rules(rules: list[int], H: int) -> list[tuple[int, int]]:
    out = []
    for i in range(len(rules) - 1):
        a, b = rules[i], rules[i + 1]
        top, bot = max(0, a + 3), min(H, b - 2)
        if bot - top >= 40:
            out.append((top, bot))
    return out


def drop_rules(ink: np.ndarray) -> np.ndarray:
    """去掉笔记本的印刷线：细长、笔直的横线/竖线会被当成字或把框撑到纸边。"""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    if n <= 1:
        return ink
    out = ink.copy()
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if (w <= 9 and h >= 25) or (h <= 7 and w >= 18):
            out[lab == i] = 0
    return out


def mask_margin_line(ink: np.ndarray, bands: list[tuple[int, int]]) -> np.ndarray:
    """笔记本左侧那条印刷竖线（常有点歪）会被当成每行第一个字。

    做法：每行找最左笔迹，若这些点能拟合成一条近乎竖直的直线，就把那一条抹掉。
    """
    if len(bands) < 8:
        return ink
    H, W = ink.shape
    pts = []
    for y0, y1 in bands:
        seg = ink[y0:y1]
        col = seg.sum(axis=0)
        xs = np.where(col > max(2, int((y1 - y0) * 0.15)))[0]
        if len(xs):
            pts.append(((y0 + y1) / 2, int(xs[0])))
    if len(pts) < 8:
        return ink
    ys = np.array([p[0] for p in pts], float)
    xs = np.array([p[1] for p in pts], float)
    A = np.vstack([ys, np.ones_like(ys)]).T
    coef, *_ = np.linalg.lstsq(A, xs, rcond=None)
    pred = A @ coef
    if float(np.std(xs - pred)) > 18:      # 散得太开，不是一条直线，别动
        return ink
    if abs(float(coef[0])) > 0.08:          # 太斜了，可能是别的东西
        return ink
    out = ink.copy()
    for y in range(H):
        x = int(round(coef[0] * y + coef[1]))
        out[y, max(0, x - 7):min(W, x + 8)] = 0
    return out


def strip_rules(gray: np.ndarray, ink: np.ndarray) -> np.ndarray:
    """把笔记本的印刷横线从笔迹里抹掉。

    这些线又长又近乎水平，会把「行带」和「重心」全带到线上——本页实测框会整体
    上移半行、正好压在横线上。用 Hough 找出长横段，画粗一点当掩码减掉。
    """
    H, W = ink.shape
    edges = cv2.Canny(gray, 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=35,
                            minLineLength=int(0.10 * W), maxLineGap=60)
    if lines is None:
        return ink
    mask = np.zeros_like(ink, dtype=np.uint8)
    hit = 0
    for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        if abs(x2 - x1) < 0.08 * W:
            continue
        k = (y2 - y1) / max(1, x2 - x1)
        if abs(k) > 0.05:      # 手写的横画斜率更大，留着
            continue
        cv2.line(mask, (x1, y1), (x2, y2), 1, 7)
        hit += 1
    if hit < 20:
        return ink
    out = cv2.subtract(ink.astype(np.uint8), mask)
    # 减掉之后如果笔迹少得离谱，说明把字也当线了，宁可退回原图
    if out.sum() < 0.5 * ink.sum():
        return ink
    return out.astype(np.uint8)


def erase_rules(ink: np.ndarray) -> np.ndarray:
    """用横向开运算找出“比任何单字横画都长”的笔画，整条抹掉。

    笔记本印线会和手写字连成一个连通域，靠连通域尺寸判断不掉；开运算只看长度，
    阈值取页宽的 6%（一个字约 2~4% 页宽），横线必然超过，字的横画不会。
    """
    H, W = ink.shape
    k = max(25, int(0.06 * W))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k, 1))
    long_h = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, kernel)
    if long_h.sum() == 0:
        return ink
    # 印线很细（2~4px），手写的长横画要粗得多：把“够粗”的部分保住。
    thick = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN,
                             np.ones((5, 5), np.uint8))
    thick = cv2.dilate(thick, np.ones((5, 5), np.uint8), iterations=1)
    rules = cv2.subtract(long_h, thick)
    if rules.sum() == 0:
        return ink
    rules = cv2.dilate(rules, np.ones((3, 3), np.uint8), iterations=1)
    out = cv2.subtract(ink.astype(np.uint8), rules)
    if out.sum() < 0.45 * ink.sum():
        return ink
    return out.astype(np.uint8)


def uniform_bands(ink: np.ndarray, n: int) -> list[tuple[int, int]]:
    """按 OCR 行数把正文区域均分，切点吸附到行投影的局部谷底。"""
    if n <= 0:
        return []
    H, W = ink.shape
    row = ink.sum(axis=1).astype(np.float64)
    rows = np.where(row > max(3, W * 0.002))[0]
    if len(rows) == 0:
        return []
    y0, y1 = int(rows[0]), int(rows[-1]) + 1
    span = y1 - y0
    if span < n * 10:
        step = max(1, span // max(1, n))
        return [(y0 + i * step, min(y1, y0 + (i + 1) * step)) for i in range(n)]
    step = span / n
    cuts = [y0]
    for i in range(1, n):
        target = y0 + i * step
        lo = max(cuts[-1] + 8, int(target - step * 0.3))
        hi = min(y1 - 8, int(target + step * 0.3))
        if hi <= lo:
            cuts.append(int(target))
            continue
        cuts.append(lo + int(np.argmin(row[lo:hi])))
    cuts.append(y1)
    return [(cuts[i], cuts[i + 1]) for i in range(n) if cuts[i + 1] - cuts[i] >= 8]


def refine_bands(ink: np.ndarray, bands: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """在均分带附近找真正有笔迹的连续行，消掉拍歪和行距不均造成的偏移。"""
    H = ink.shape[0]
    row = ink.sum(axis=1).astype(np.float64)
    thr = max(2.0, ink.shape[1] * 0.004)
    out = []
    for a, b in bands:
        c = (a + b) // 2
        lo = max(0, a - (b - a) // 2)
        hi = min(H, b + (b - a) // 2)
        seg = row[lo:hi]
        on = seg > thr
        # 找包含中心且最长的一段连续笔迹
        best = None
        y = 0
        while y < len(on):
            if on[y]:
                y0 = y
                while y < len(on) and (on[y] or (y + 5 < len(on) and on[y:y + 5].any())):
                    y += 1
                if best is None or (y - y0) > (best[1] - best[0]):
                    best = (y0, y)
            else:
                y += 1
        if best is None:
            out.append((a, b))
            continue
        na, nb = lo + best[0] - 6, lo + best[1] + 6
        out.append((max(0, na), min(H, nb)))
    return out


def find_bands(ink: np.ndarray, gap: int = 6, min_h: int = 12, min_ink: int = 50) -> list[tuple[int, int]]:
    H, W = ink.shape
    row = ink.sum(axis=1)
    thr = max(2, int(W * 0.004))
    on = row > thr
    bands: list[list[int]] = []
    y = 0
    while y < H:
        if not on[y]:
            y += 1
            continue
        y0 = y
        while True:
            nxt, g = y + 1, 0
            while nxt < H and not on[nxt] and g < gap:
                nxt += 1
                g += 1
            if nxt < H and on[nxt]:
                y = nxt
            else:
                break
        y1 = min(H, y + 1)
        y = y1
        seg = ink[y0:y1]
        if y1 - y0 < min_h or seg.sum() < min_ink:
            continue
        cols = seg.sum(axis=0)
        xs = np.where(cols > 0)[0]
        if len(xs) == 0:
            continue
        if xs[-1] - xs[0] < W * 0.10:   # 太短：可能是页码/污点
            continue
        bands.append([y0, y1])
    if not bands:
        return []
    # 异常高的带：从中间墨迹最少的行切开（两行粘在一起）
    med = float(np.median([b[1] - b[0] for b in bands]))
    out: list[tuple[int, int]] = []
    for y0, y1 in bands:
        if (y1 - y0) > med * 1.75:
            mid_lo, mid_hi = y0 + int((y1 - y0) * 0.3), y0 + int((y1 - y0) * 0.7)
            if mid_hi > mid_lo:
                cut = mid_lo + int(np.argmin(row[mid_lo:mid_hi]))
                out.append((y0, cut)); out.append((cut, y1))
                continue
        out.append((y0, y1))
    return out


def band_extent(ink: np.ndarray, y0: int, y1: int, pad: int = 2) -> tuple[int, int]:
    seg = ink[y0:y1]
    col = seg.sum(axis=0)
    # 只认真正有笔画的列：单像素噪点（页边阴影、扫描灰边）会让范围一路伸到纸边
    thr = max(3, int((y1 - y0) * 0.08))
    xs = np.where(col > thr)[0]
    if len(xs) == 0:
        xs = np.where(col > 0)[0]
    if len(xs) == 0:
        return 0, 0
    return max(0, int(xs[0]) - pad), min(ink.shape[1], int(xs[-1]) + 1 + pad)


def split_chars(ink: np.ndarray, y0: int, y1: int, n: int, x0: int, x1: int) -> list[tuple[int, int]]:
    """在 [x0,x1] 内把一行切成 n 个字。

    先看列投影里的「空白缝」：手写时字与字之间总有窄缝，缝数正好 n-1 时就用它，
    比等宽切准得多；缝数对不上（连笔、标点、OCR 多/少字）再退回等宽 + 谷底吸附。
    """
    if n <= 0:
        return []
    if x1 - x0 < n:
        step = max(1, (x1 - x0) // n)
        return [(x0 + i * step, x0 + (i + 1) * step) for i in range(n)]
    seg = ink[y0:y1, x0:x1]
    col = seg.sum(axis=0).astype(np.float64)

    if n == 1:
        return [(x0, x1)]

    # 空白缝：低于峰值 6% 的连续列，只认窄缝（>=2px 且不超过 0.45 个字宽）
    peak = float(col.max()) or 1.0
    if peak > 3:
        thr = max(1.0, peak * 0.06)
        w = x1 - x0
        cell_est = w / n
        gaps = []
        i = 0
        while i < len(col):
            if col[i] > thr:
                i += 1
                continue
            j = i
            while j < len(col) and col[j] <= thr:
                j += 1
            width = j - i
            if 2 <= width <= max(3, int(0.45 * cell_est)) and 0.02 * w < i < 0.98 * w:
                gaps.append((i + j) // 2)
            i = j
        if len(gaps) == n - 1:
            cuts = [x0] + [x0 + g for g in gaps] + [x1]
            return [(cuts[k], cuts[k + 1]) for k in range(n)]

    cell = (x1 - x0) / n
    cuts = [x0]
    for i in range(1, n):
        base = x0 + i * cell
        lo = max(cuts[-1] + 2, int(base - cell * 0.3))
        hi = min(x1 - 2, int(base + cell * 0.3))
        if hi <= lo:
            cuts.append(int(base))
            continue
        idx = lo + int(np.argmin(col[lo - x0:hi - x0]))
        cuts.append(idx)
    cuts.append(x1)
    boxes = []
    for i in range(n):
        a, b = cuts[i], cuts[i + 1]
        if b <= a:
            b = min(x1, a + 1)
        boxes.append((a, b))
    return boxes


def _expected_chars(width: int, height: int) -> float:
    return max(1.0, width / max(10.0, height * 0.92))


def align_lines(text_lines: list[str], heights: list[int], widths: list[int]) -> list[list[int]]:
    """把 OCR 行按顺序分配给物理行带；返回每个带对应的文本行下标。"""
    n, m = len(heights), len(text_lines)
    if n == 0:
        return []
    if m == 0:
        return [[] for _ in range(n)]
    if n == m:
        return [[i] for i in range(n)]
    INF = float("inf")
    exp = [_expected_chars(widths[j], heights[j]) for j in range(n)]
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for j in range(1, n + 1):
        for i in range(m + 1):
            for k in range(0, min(i, 3) + 1):
                if dp[j - 1][i - k] == INF:
                    continue
                if k == 0:
                    cost = 0.8 * exp[j - 1]
                else:
                    chars = sum(len(text_lines[i - k + t]) for t in range(k))
                    cost = abs(chars - exp[j - 1]) + 0.3 * (k - 1)
                v = dp[j - 1][i - k] + cost
                if v < dp[j][i]:
                    dp[j][i] = v
                    back[j][i] = k
    groups: list[list[int]] = []
    i = m
    for j in range(n, 0, -1):
        k = back[j][i]
        groups.append(list(range(i - k, i)))
        i -= k
    groups.reverse()
    return groups


def char_band(ink: np.ndarray, y0: int, y1: int, x0: int, x1: int, pad: int = 4) -> tuple[int, int]:
    """在一个字的 x 范围里找真实笔迹的上下界，别让框整条行带那么高。"""
    seg = ink[y0:y1, x0:x1]
    if seg.size == 0:
        return y0, y1
    row = seg.sum(axis=1).astype(np.int32)
    m = int(row.max())
    if m < 3:
        return y0, y1
    thr = max(3, int(0.45 * m))
    hot = row >= thr
    # 允许 4 行以内的小断口（连笔、飞白）
    runs: list[list[int]] = []
    for i, v in enumerate(hot):
        if v:
            if runs and i - runs[-1][-1] <= 5:
                runs[-1].append(i)
            else:
                runs.append([i])
    if not runs:
        return y0, y1
    peak = int(np.argmax(row))
    run = min(runs, key=lambda r: 0 if r[0] <= peak <= r[-1] else min(abs(r[0] - peak), abs(r[-1] - peak)))
    a = max(y0, y0 + run[0] - pad)
    b = min(y1, y0 + run[-1] + 1 + pad)
    if b - a < 12:
        return y0, y1
    return a, b


def render_page(path: str, out_path: str) -> tuple[np.ndarray, bool]:
    """裁页→扶正→裁纸边→写盘，返回（灰度图, 是否检测到纸面）。"""
    color = imread_color(path)
    warped, ok = detect_page(color)
    gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
    gray2, angle = deskew(gray)
    if angle:
        h, w = gray.shape
        M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        warped = cv2.warpAffine(warped, M, (w, h), flags=cv2.INTER_CUBIC,
                                borderMode=cv2.BORDER_REPLICATE)
        gray = gray2
    # 照片里纸边常有阴影、装订线，不裁掉会让「第一个字」的框跑到纸边上
    x0, y0, x1, y1 = trim_border(gray)
    if (x0, y0, x1, y1) != (0, 0, gray.shape[1], gray.shape[0]):
        warped = warped[y0:y1, x0:x1]
        gray = gray[y0:y1, x0:x1]
    cv2.imwrite(out_path, warped, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return gray, ok


def prepare(path: str, out_path: str, text_lines: list[str],
            ref_boxes: list[tuple[int, int, int, int]] | None = None) -> dict:
    """裁页→扶正→存盘→切行切字。返回页面结构，坐标均相对于 out_path 这张图。

    ref_boxes 是外部给的行框（目前来自 Azure Read），有它就直接用，
    比「按 OCR 行数均分」准得多——均分出来的带常比真行高一倍、还偏上半行。
    """
    gray, ok = render_page(path, out_path)
    return split_page(gray, out_path, ok, text_lines, ref_boxes)


def split_x_from_ref(ref_chars, n: int, x0: int, x1: int):
    """用 Azure 的逐字框只为「横向边界」定锚：字宽不等时比均分准得多。

    只取每个参考字的中心 x，不关心它认成了什么字——所以行内字数对不上也能用。
    """
    if not ref_chars or len(ref_chars) < 3 or n <= 0 or x1 <= x0:
        return None
    centers = sorted((c[1][0] + c[1][2]) / 2 for c in ref_chars)
    if centers[-1] - centers[0] < 0.35 * (x1 - x0):
        return None
    m = len(centers)

    def x_at(f: float) -> float:
        pos = f * (m - 1)
        i = int(np.floor(pos))
        if i >= m - 1:
            return centers[-1]
        frac = pos - i
        return centers[i] * (1 - frac) + centers[i + 1] * frac

    cuts = [int(round(x_at(i / n))) for i in range(n + 1)]
    cuts[0] = x0
    cuts[-1] = x1
    for i in range(1, len(cuts)):
        if cuts[i] - cuts[i - 1] < 4:
            cuts[i] = cuts[i - 1] + 4
    if cuts[-1] > x1:
        return None
    return [(cuts[i], cuts[i + 1]) for i in range(n)]


def align_chars(ref_chars: list[tuple[str, tuple[int, int, int, int]]], txt: str
                ) -> list[tuple[int, int, int, int]] | None:
    """把 OCR 的一行文字对齐到 Azure 的逐字框上。

    能对上的字直接用 Azure 的框（它的框贴字、还跟着页面弯曲走）；
    对不上的字在左右两个锚点之间按位置插值，高度取邻居的中位数。
    """
    import difflib

    n = len(txt)
    if not ref_chars or not n:
        return None
    ref_text = "".join(c[0] for c in ref_chars)
    out: list[tuple[int, int, int, int] | None] = [None] * n
    sm = difflib.SequenceMatcher(None, ref_text, txt, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            continue
        for k in range(min(i2 - i1, j2 - j1)):
            out[j1 + k] = ref_chars[i1 + k][1]

    boxes = [b for b in out if b]
    if not boxes:
        return None
    med_h = int(np.median([b[3] - b[1] for b in boxes]))
    med_w = int(np.median([b[2] - b[0] for b in boxes])) or 40

    # 已知锚点之间（和两端外侧）线性补齐
    i = 0
    while i < n:
        if out[i]:
            i += 1
            continue
        j = i
        while j < n and not out[j]:
            j += 1
        left = out[i - 1] if i > 0 else None
        right = out[j] if j < n else None
        cnt = j - i
        if left and right:
            x0, x1 = left[2], right[0]
            if x1 <= x0:
                x0, x1 = left[2], left[2] + med_w * cnt
            step = (x1 - x0) / cnt
            yc = (left[1] + left[3] + right[1] + right[3]) / 4
            for k in range(cnt):
                out[i + k] = (int(x0 + k * step), int(yc - med_h / 2),
                              int(x0 + (k + 1) * step), int(yc + med_h / 2))
        elif left:
            for k in range(cnt):
                out[i + k] = (left[2] + k * med_w, left[1],
                              left[2] + (k + 1) * med_w, left[3])
        else:
            r = right
            for k in range(cnt):
                out[i + k] = (r[0] - (cnt - k) * med_w, r[1],
                              r[0] - (cnt - k - 1) * med_w, r[3])
        i = j
    return [b for b in out if b]


def split_page(gray: np.ndarray, out_path: str, ok: bool, text_lines: list[str],
               ref_boxes: list[tuple[int, int, int, int]] | None = None,
               ref_chars: list[dict] | None = None,
               ref_full: bool = False) -> dict:
    H, W = gray.shape[:2]
    ink = _ink(gray)
    ink = strip_rules(gray, ink)

    if ref_boxes and len(ref_boxes) == len(text_lines):
        bands = [(int(b[1]), int(b[3])) for b in ref_boxes]
        extents = [(int(b[0]), int(b[2])) for b in ref_boxes]
        groups = [[i] for i in range(len(text_lines))]
    else:
        # 试过用墨迹直接找行再合并/劈开，页与页之间极不稳定（有时把两行并成 370px 的大带），
        # 不如老实均分：框会偏，但不会偏到隔壁行去。
        bands = uniform_bands(ink, len(text_lines)) if text_lines else []
        if not bands:
            bands = find_bands(ink)
        if not bands:
            return {"image": out_path, "width": W, "height": H, "detected": ok, "lines": []}
        ink = mask_margin_line(ink, bands)
        ink = drop_rules(ink)
        extents = [band_extent(ink, y0, y1) for y0, y1 in bands]
        widths = [max(1, x1 - x0) for x0, x1 in extents]
        heights = [y1 - y0 for y0, y1 in bands]
        groups = align_lines(text_lines, heights, widths)

    lines = []
    for j, (y0, y1) in enumerate(bands):
        x0, x1 = extents[j]
        txt = "".join(text_lines[i] for i in groups[j])
        n = len(txt)
        mapped = None
        pair = None
        exact = None
        if ref_chars and len(ref_chars) == len(text_lines):
            rc = ref_chars[j].get("chars") or []
            # 这一行 Azure 的字数和识别字数一样多：不用猜，直接一张一张对上去
            if n and len(rc) == n:
                exact = [c[1] for c in rc]
        if exact:
            lines.append({
                "y0": int(y0), "y1": int(y1), "x0": int(x0), "x1": int(x1), "text": txt,
                "chars": [{"t": txt[i],
                           "x0": int(exact[i][0]), "x1": int(exact[i][2]),
                           "y0": int(exact[i][1]), "y1": int(exact[i][3])}
                          for i in range(n)],
            })
            continue
        if ref_chars and len(ref_chars) == len(text_lines):
            if ref_full:
                mapped = align_chars(ref_chars[j]["chars"], txt)
            else:
                pair = split_x_from_ref(ref_chars[j]["chars"], n, x0, x1)
        if mapped and len(mapped) == n:
            lines.append({
                "y0": int(y0), "y1": int(y1), "x0": int(x0), "x1": int(x1), "text": txt,
                "chars": [{"t": txt[i],
                           "x0": int(mapped[i][0]), "x1": int(mapped[i][2]),
                           "y0": int(mapped[i][1]), "y1": int(mapped[i][3])}
                          for i in range(n)],
            })
            continue
        cells = pair or (split_chars(ink, y0, y1, n, x0, x1) if n else [])
        # 这一行字数没对上，x 只能按比例插；但上下边界可以照 Azure 那一行字的
        # 实际高度来，别再用整条行带（行带比字高一截，框会压住上下两行）。
        cy0, cy1 = int(y0), int(y1)
        if ref_chars and len(ref_chars) == len(text_lines):
            rc = ref_chars[j].get("chars") or []
            if rc:
                tops = sorted(c[1][1] for c in rc)
                bots = sorted(c[1][3] for c in rc)
                t, b = tops[len(tops) // 2], bots[len(bots) // 2]
                if 10 < b - t < (y1 - y0):
                    cy0, cy1 = int(t), int(b)
        lines.append({
            "y0": int(y0), "y1": int(y1), "x0": int(x0), "x1": int(x1), "text": txt,
            "chars": [{"t": txt[i],
                       "x0": int(cells[i][0]), "x1": int(cells[i][1]),
                       "y0": cy0, "y1": cy1}
                      for i in range(n)],
        })
    # 外部行框已经准了，不要再做整体平移，免得又把它挪歪。
    if not (ref_boxes and len(ref_boxes) == len(text_lines)):
        center_boxes(ink, lines)
    # 标点不给框：读的人不需要框也知道那是逗号；留着只会让页面全是碎框、还容易点错。
    for ln in lines:
        for c in ln["chars"]:
            if c["t"] in PUNCT_SET:
                # 用 punct 标记而不是改状态：状态是给「改没改过」用的
                c["punct"] = True
                c["x1"] = c["x0"]
                c["y1"] = c["y0"]
    return {"image": out_path, "width": W, "height": H, "detected": ok, "lines": lines}


def snap_boxes(ink: np.ndarray, lines: list[dict]) -> None:
    """把每个字框吸附到与它重叠最多的那团笔迹上，修正整体的上下/左右偏差。"""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    if n <= 1:
        return
    boxes = []
    for ln in lines:
        for c in ln["chars"]:
            x0, y0, x1, y1 = c["x0"], c["y0"], c["x1"], c["y1"]
            best = None
            for i in range(1, n):
                bx, by, bw, bh, area = stats[i]
                if area < 25:
                    continue
                ix = min(x1, bx + bw) - max(x0, bx)
                iy = min(y1, by + bh) - max(y0, by)
                if ix <= 0 or iy <= 0:
                    continue
                inter = ix * iy
                if inter < 0.25 * min(area, (x1 - x0) * (y1 - y0)):
                    continue
                if best is None or inter > best[0]:
                    best = (inter, int(bx), int(by), int(bx + bw), int(by + bh))
            if best:
                _, bx0, by0, bx1, by1 = best
                if (bx1 - bx0) < 3 * max(1, x1 - x0) and (by1 - by0) < 2 * max(1, y1 - y0):
                    boxes.append((c, bx0, by0, bx1, by1))
    for c, bx0, by0, bx1, by1 in boxes:
        c["x0"] = max(0, bx0 - 3); c["y0"] = max(0, by0 - 3)
        c["x1"] = min(ink.shape[1], bx1 + 3); c["y1"] = min(ink.shape[0], by1 + 3)


def tilt_boxes(ink: np.ndarray, lines: list[dict], pad: int = 22) -> None:
    """页面拍歪时，字框随着 x 往右逐渐偏高/偏低：估出这条斜线，按 x 做纵向错切。"""
    xs, dys = [], []
    for ln in lines:
        for c in ln["chars"]:
            y0 = max(0, c["y0"] - pad); y1 = min(ink.shape[0], c["y1"] + pad)
            x0 = max(0, c["x0"] - pad); x1 = min(ink.shape[1], c["x1"] + pad)
            seg = ink[y0:y1, x0:x1]
            if seg.sum() < 20:
                continue
            ys, _ = np.nonzero(seg)
            xs.append((c["x0"] + c["x1"]) / 2)
            dys.append((y0 + float(ys.mean())) - (c["y0"] + c["y1"]) / 2)
    if len(xs) < 12:
        return
    x = np.array(xs); d = np.array(dys)
    b, a = np.polyfit(x, d, 1)
    if abs(b) < 0.004:          # 基本不斜，别动
        return
    xm = float(x.mean())
    for ln in lines:
        for c in ln["chars"]:
            cx = (c["x0"] + c["x1"]) / 2
            dy = int(round(a + b * cx))
            dy -= int(round(a + b * xm))      # 只做错切，整体高度不变
            c["x0"] += 0; c["y0"] += dy; c["y1"] += dy


def tight_boxes(ink: np.ndarray, lines: list[dict]) -> None:
    """只在本字横向范围内找笔迹，把上下界收紧到离框中心最近的那一段。

    行带是按行数均分的，字不一定落在带中间；这一步把每个字框拉到它自己的笔画上。
    """
    H = ink.shape[0]
    for ln in lines:
        for c in ln["chars"]:
            x0, x1 = c["x0"], c["x1"]
            y0, y1 = c["y0"], c["y1"]
            h = y1 - y0
            if x1 <= x0 or h < 10:
                continue
            lo = max(0, int(y0 - 0.45 * h))
            hi = min(H, int(y1 + 0.45 * h))
            rows = ink[lo:hi, x0:x1].sum(axis=1)
            if rows.max() == 0:
                continue
            th = max(2.0, rows.max() * 0.18)
            on = rows >= th
            runs = []
            i = 0
            while i < len(on):
                if not on[i]:
                    i += 1
                    continue
                j = i
                gap = 0
                while j + 1 < len(on):
                    if on[j + 1]:
                        gap = 0
                        j += 1
                    elif gap < 3:
                        gap += 1
                        j += 1
                    else:
                        break
                runs.append((i, j))
                i = j + 1
            if not runs:
                continue
            cy = (y0 + y1) / 2 - lo
            a, b = min(runs, key=lambda r: abs((r[0] + r[1]) / 2 - cy))
            ny0 = max(0, lo + a - 3)
            ny1 = min(H, lo + b + 4)
            if 8 <= ny1 - ny0 <= 1.6 * h:
                c["y0"], c["y1"] = ny0, ny1


def fit_bands(bands: list[tuple[int, int]], n: int) -> list[tuple[int, int]]:
    """把自动找到的行带数量凑到 n：多了合并挨得最近的两条，少了劈开最高的一条。"""
    if not bands or n <= 0:
        return bands
    bands = sorted(bands)
    while len(bands) > n:
        gaps = [(bands[i + 1][0] - bands[i][1], i) for i in range(len(bands) - 1)]
        _, i = min(gaps)
        bands[i:i + 2] = [(bands[i][0], bands[i + 1][1])]
    while len(bands) < n:
        i = max(range(len(bands)), key=lambda k: bands[k][1] - bands[k][0])
        y0, y1 = bands[i]
        if y1 - y0 < 20:
            break
        mid = (y0 + y1) // 2
        bands[i:i + 1] = [(y0, mid), (mid, y1)]
    return bands


def center_bands(ink: np.ndarray, bands: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """行带是均分出来的，常比真正的字行高、而且偏上；按带内墨量的重心把它挪正。"""
    out = []
    for y0, y1 in bands:
        seg = ink[y0:y1]
        if seg.size == 0:
            out.append((y0, y1))
            continue
        prof = seg.sum(axis=1).astype(float)
        if prof.max() <= 0:
            out.append((y0, y1))
            continue
        th = prof.max() * 0.30
        idx = np.nonzero(prof >= th)[0]
        if len(idx) < 5:
            out.append((y0, y1))
            continue
        core = (float(idx[0]) + float(idx[-1])) / 2
        h = y1 - y0
        dy = core - h / 2
        dy = max(-0.35 * h, min(0.35 * h, dy))
        shift = int(round(dy))
        out.append((y0 + shift, y1 + shift))
    return out


def line_core(ink: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> tuple[int, int]:
    """求一行文字真正的上下界。

    笔记本横线残留会造成「某个 18px 的细条也像一行字」，所以先看整行的行投影，
    取最强的那些行（>=50% 峰值）作为字的中心带，再上下各放 half，得到固定高度的框。
    比逐字找连通段稳——后者会锁到横线残渣上。
    """
    seg = ink[y0:y1, x0:x1]
    if seg.size == 0:
        return y0, y1
    prof = seg.sum(axis=1).astype(np.float64)
    m = prof.max()
    if m <= 0:
        return y0, y1
    hot = np.nonzero(prof >= 0.5 * m)[0]
    if len(hot) < 3:
        return y0, y1
    cy = float(hot.mean()) + y0
    h = max(50, int(0.55 * (y1 - y0)))
    a = int(max(y0, cy - h / 2))
    b = int(min(y1, cy + h / 2))
    if b - a < 20:
        return y0, y1
    return a, b


def center_boxes(ink: np.ndarray, lines: list[dict], pad: int = 26) -> None:
    """行带与字形常有整段的垂直偏差：用每字附近墨迹的重心求出中位偏移，整体挪一次。"""
    dys, dxs = [], []
    for ln in lines:
        for c in ln["chars"]:
            y0 = max(0, c["y0"] - pad); y1 = min(ink.shape[0], c["y1"] + pad)
            x0 = max(0, c["x0"] - pad); x1 = min(ink.shape[1], c["x1"] + pad)
            seg = ink[y0:y1, x0:x1]
            if seg.sum() < 20:
                continue
            ys, xs = np.nonzero(seg)
            dys.append((y0 + float(ys.mean())) - (c["y0"] + c["y1"]) / 2)
            dxs.append((x0 + float(xs.mean())) - (c["x0"] + c["x1"]) / 2)
    if len(dys) < 8:
        return
    dy = int(round(float(np.median(dys))))
    dx = int(round(float(np.median(dxs))))
    if abs(dy) > 60 or abs(dx) > 60:
        return
    for ln in lines:
        for c in ln["chars"]:
            c["x0"] += dx; c["x1"] += dx; c["y0"] += dy; c["y1"] += dy
