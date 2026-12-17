"""左图：显示整页照片，叠加每个字的框，支持缩放、点击选中、拖动改框。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QRectF, QPointF
from PySide6.QtGui import QPixmap, QPen, QColor, QBrush, QPainter, QImage, QTransform
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsRectItem, QGraphicsPixmapItem

STATUS_COLOR = {
    "ok": QColor(0, 190, 80, 210),
    "fixed": QColor(0, 150, 235, 210),
    "deleted": QColor(150, 150, 150, 200),
    "unknown": QColor(245, 140, 20, 235),
    "wrong_kept": QColor(175, 80, 220, 215),
    "figure": QColor(120, 120, 120, 190),
}


class ImageView(QGraphicsView):
    charClicked = Signal(int)
    hovered = Signal(int)
    boxChanged = Signal(int, int, int, int, int)   # idx, x0, y0, x1, y1
    contextRequested = Signal(int, object)    # idx, global pos
    areaSelected = Signal(int, int, int, int) # x0, y0, x1, y1
    boxCreated = Signal(int, int, int, int)   # 手动画的新字框
    extraClicked = Signal(int)
    boxesMoved = Signal()                     # 多选整组拖动结束

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.NoDrag)   # 左键只管选/拖框，平移用中键
        # 拖框时如果把更新模式设成最小区域，旧位置会留下一条残影（用户报的「留一道痕」）
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setCacheMode(QGraphicsView.CacheNone)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(28, 28, 32))
        self.pix_item: QGraphicsPixmapItem | None = None
        self.extra_items = []
        self.rects: list[QGraphicsRectItem] = []
        self.current = -1
        self.edit_mode = False
        self._resize: tuple[int, int] | None = None   # (idx, edge)
        self._move: tuple[int, QPointF, QRectF] | None = None
        self._drag_origin = QPointF()
        self._orig_rect: QRectF | None = None
        self.show_boxes = False
        self.area_mode = False
        self.add_mode = False
        self._area_start: QPointF | None = None
        self._area_item: QGraphicsRectItem | None = None
        self._angle = 0.0                 # 只记旋转角，配合“校准水平”用
        self._pressed: tuple[int, QPointF, QRectF] | None = None
        self._moved = False
        self.locked: int | None = None       # Enter 钉住的框
        self._pan: tuple[QPointF, int, int] | None = None   # 中键平移
        self.multi_mode = False          # 编辑截取：框选多选
        self.boxes_locked = False        # 「确定截取框」后：只能点选，不能拖/缩/删
        self.multi: set[int] = set()
        self._band_start: QPointF | None = None
        self._band_item = None
        self._group: tuple[QPointF, list[tuple[int, QRectF]]] | None = None

    # ---------------- data ----------------
    def clear(self) -> None:
        """清空画面（删页之后用）。"""
        self.extra_items.clear()
        self.scene_.clear()
        self.rects = []
        self.current = -1
        self.pix_item = None
        self._pic_rect = QRectF()

    def set_page(self, image_path: str, chars: list[dict],
                 orphans: list[dict] | None = None) -> None:
        self._clear_drag()
        self._area_start = self._area_item = None
        self._band_start = self._band_item = None
        self.multi.clear()
        self.locked = None
        self.extra_items.clear()
        self.scene_.clear()
        self.rects = []
        self.current = -1
        img = QImage(image_path)
        self.pix_item = self.scene_.addPixmap(QPixmap.fromImage(img))
        # 页边也可能有字：场景比图片各向外扩三分之一页，中键就能把边缘拖到视野中间
        self._pic_rect = QRectF(img.rect())
        mx = self._pic_rect.width() / 3.0
        my = self._pic_rect.height() / 3.0
        self.scene_.setSceneRect(self._pic_rect.adjusted(-mx, -my, mx, my))
        self.set_chars(chars)
        self._draw_orphans(orphans or [])
        self.fit_width()

    def refresh_extras(self, orphans):
        for item in self.extra_items:
            self.scene_.removeItem(item)
        self.extra_items.clear()
        self._draw_orphans(orphans, extras_only=True)

    def _draw_orphans(self, orphans: list[dict], extras_only=False) -> None:
        """删掉文字后留下的框：只画出来，不参与点选，也不会被写回文字。"""
        pen = QPen(QColor(150, 150, 150, 190), 1)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for oi, o in enumerate(orphans):
            if extras_only and not o.get("yolo_extra"):
                continue
            r = QGraphicsRectItem(QRectF(o["x0"], o["y0"],
                                         max(2, o["x1"] - o["x0"]),
                                         max(2, o["y1"] - o["y0"])))
            r.setPen(pen)
            r.setData(1, "orphan")
            r.setVisible(self.show_boxes)
            if o.get("yolo_extra"):
                r.setPen(self._pen_for("wrong_kept", False))
                r.setData(1, "unmatched")
                r.setData(4, oi)
                r.setToolTip("多出的框，点击补字、标记待识别或删除")
                r.setZValue(2)
                self.extra_items.append(r)
            else:
                r.setZValue(-1)
            self.scene_.addItem(r)

    def set_chars(self, chars: list[dict]) -> None:
        for r in self.rects:
            self.scene_.removeItem(r)
        self.rects = []
        self.multi.clear()
        self._chars = [dict(c) for c in chars]
        number = 0
        for i, c in enumerate(chars):
            r = QGraphicsRectItem(QRectF(c["x0"], c["y0"], max(2, c["x1"] - c["x0"]), max(2, c["y1"] - c["y0"])))
            r.setData(0, i)
            status = c.get("st", "ok")
            if c.get("yolo_missing") or (c.get("t") and c["t"].isspace()):
                status = "nobox"
            elif "yolo_score" in c and status == "fixed":
                status = "ok"
            if not c.get("punct") and status not in ("nobox", "figure", "deleted"):
                number += 1
                r.setData(5, number)
            r.setData(1, status)
            r.setData(2, bool(c.get("punct")))
            r.setData(3, bool(c.get("en")))
            r.setPen(self._pen_for(status, False, i == self.locked,
                                   bool(c.get("en"))))
            r.setBrush(QBrush(Qt.NoBrush))
            # 标点/已删的框不显示，避免整页花花绿绿
            r.setVisible(self.show_boxes and not c.get("punct") and status != "nobox")
            self.scene_.addItem(r)
            self.rects.append(r)
        self.current = -1

    def _pen_for(self, status: str, selected: bool, locked: bool = False,
                 en: bool = False) -> QPen:
        col = QColor(80, 210, 235, 235) if en else STATUS_COLOR.get(status, STATUS_COLOR["ok"])
        if locked and not selected:
            p = QPen(QColor(255, 170, 0), 3)
            p.setCosmetic(True)
            return p
        if selected:
            p = QPen(QColor(255, 45, 45), 3)
            p.setCosmetic(True)
            return p
        p = QPen(col, 2)
        p.setCosmetic(True)
        if status == "deleted":
            p.setStyle(Qt.DashLine)
        return p

    def update_rect(self, idx: int, ch: dict, status: str | None = None) -> None:
        if 0 <= idx < len(self.rects):
            r = self.rects[idx]
            r.setRect(QRectF(ch["x0"], ch["y0"], max(2, ch["x1"] - ch["x0"]), max(2, ch["y1"] - ch["y0"])))
            r.setPen(self._pen_for(status or ch.get("st", "ok"), idx == self.current,
                                   en=bool(ch.get("en"))))

    def select(self, idx: int) -> None:
        if self.locked is not None and idx != self.locked:
            return
        if self.current != -1 and self.current < len(self.rects):
            r = self.rects[self.current]
            r.setPen(self._pen_for(r.data(1) or "ok", False))
            if not self.show_boxes:
                r.setVisible(False)
        self.current = idx
        if 0 <= idx < len(self.rects):
            r = self.rects[idx]
            r.setPen(self._pen_for(r.data(1) or "ok", True))
            if r.data(1) == "nobox" or r.data(2):
                self.current = -1
                return
            r.setVisible(True)
            self.ensureVisible(r, 40, 40)

    def set_status_visual(self, idx: int, status: str) -> None:
        if 0 <= idx < len(self.rects):
            self.rects[idx].setData(1, status)
            self.rects[idx].setPen(self._pen_for(status, idx == self.current))

    def toggle_boxes(self, on: bool | None = None) -> bool:
        self.show_boxes = (not self.show_boxes) if on is None else on
        for extra in self.extra_items:
            extra.setVisible(self.show_boxes)
        for i, r in enumerate(self.rects):
            st = r.data(1) or "ok"
            r.setVisible(self.show_boxes and not r.data(2) and st != "nobox")
        return self.show_boxes

    # ---------------- view ----------------
    def wheelEvent(self, ev):
        # 滚轮直接缩放（照片看得清才点得准）；Shift+滚轮留给横向滚动
        if ev.modifiers() & Qt.ShiftModifier:
            super().wheelEvent(ev)
            return
        f = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)

    def rotate_by(self, deg: float) -> float:
        """只转页面图，不转字框——拍照拍歪了是照片的事，框应该一直是水平的。"""
        self._angle = (self._angle + deg) % 360
        if self.pix_item:
            self.pix_item.setTransformOriginPoint(self.pix_item.boundingRect().center())
            self.pix_item.setRotation(self._angle)
        for r in self.rects + self.extra_items:
            r.setVisible(False)
        return self._angle

    def angle(self) -> float:
        """当前页面相对原图的旋转角（度，顺时针为正）。"""
        a = self._angle % 360
        return a - 360 if a > 180 else a

    def reset_rotation(self) -> None:
        self._angle = 0.0
        if self.pix_item:
            self.pix_item.setRotation(0.0)
        self.toggle_boxes(self.show_boxes)

    def fit_width(self) -> None:
        if self.pix_item:
            self.reset_rotation()
            # 按「图片」适配，不按扩大后的场景，否则会被外扩区域带着缩小
            self.fitInView(self._pic_rect, Qt.KeepAspectRatio)
            self.scale(0.98, 0.98)
            self.centerOn(self._pic_rect.center())
    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
        if ev.button() == Qt.MiddleButton:
            # 中键平移：像 CAD 一样，不会误选到框
            self._pan = (ev.position(), self.horizontalScrollBar().value(),
                         self.verticalScrollBar().value())
            self.viewport().setCursor(Qt.ClosedHandCursor)
            ev.accept()
            return
        if ev.button() == Qt.LeftButton and self.extra_items and not self.add_mode:
            item = self.itemAt(ev.position().toPoint())
            if item is not None and item.data(1) == "unmatched":
                self.extraClicked.emit(item.data(4))
                return
        if ev.button() == Qt.LeftButton and self.multi_mode and not self.boxes_locked:
            pos = self.mapToScene(ev.position().toPoint())
            idx = self._hit_char(pos)
            if idx >= 0:
                if idx in self.multi and not (ev.modifiers() & Qt.ShiftModifier):
                    # 点在已选中的框上 = 整组一起挪
                    self._group = (pos, [(i, QRectF(self.rects[i].rect())) for i in sorted(self.multi)])
                    self._moved = False
                    return
                self.multi_toggle(idx, bool(ev.modifiers() & Qt.ShiftModifier))
                return
            self._band_start = pos
            pen = QPen(QColor(70, 160, 255, 240), 2)
            pen.setCosmetic(True)
            pen.setStyle(Qt.DashLine)
            self._band_item = self.scene_.addRect(QRectF(pos, pos), pen)
            return
        if (ev.button() == Qt.LeftButton and (self.area_mode or self.add_mode)
                and not self.boxes_locked):
            self._area_start = self.mapToScene(ev.position().toPoint())
            pen = QPen(QColor(255, 190, 40, 240), 2)
            pen.setCosmetic(True)
            pen.setStyle(Qt.DashLine)
            self._area_item = self.scene_.addRect(QRectF(self._area_start, self._area_start), pen)
            return
        if ev.button() == Qt.LeftButton:
            pos = self.mapToScene(ev.position().toPoint())
            idx = self._hit_char(pos)
            if idx >= 0 and self.boxes_locked:
                # 截取框已经确定过：只允许点选，别让人顺手拖歪
                self.select(idx)
                return
            if idx >= 0:
                item = self.rects[idx]
                # 框一直可拖可缩放：靠边就是缩放，中间就是挪动，原地松手才算点击
                edge = self._edge_at(item, pos)
                self.select(idx)
                if edge is not None:
                    self._resize = (idx, edge)
                    self._drag_origin = pos
                    self._orig_rect = item.rect()
                else:
                    self._pressed = (idx, pos, item.rect())
                self._moved = False
                return
        super().mousePressEvent(ev)

    def drawForeground(self, painter, rect) -> None:  # noqa: N802
        """给选中的框画四个角柄——不然没人知道哪能拖大小。"""
        super().drawForeground(painter, rect)
        if not (0 <= self.current < len(self.rects)):
            return
        r = self.rects[self.current].rect()
        size = 9 / max(0.05, self.transform().m11())
        pen = QPen(QColor(30, 30, 30, 230), 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QColor(255, 255, 255, 240))
        for cx, cy in ((r.left(), r.top()), (r.right(), r.top()),
                       (r.left(), r.bottom()), (r.right(), r.bottom())):
            painter.drawRect(QRectF(cx - size / 2, cy - size / 2, size, size))
        painter.setBrush(Qt.NoBrush)
        # 选中的框旁边挂一个「这个框是哪个字」的小标签，留出间距免得压住字
        txt = ""
        if self.current < len(getattr(self, "_chars", [])):
            txt = (self._chars[self.current].get("t") or "").strip()
        if txt:
            f = painter.font()
            f.setPixelSize(max(11, int(20 / max(0.05, self.transform().m11()))))
            painter.setFont(f)
            number = self.rects[self.current].data(5)
            tag = f"#{number} {txt[:6]}" if number else txt[:6]
            w = len(tag) * f.pixelSize() + 10
            h = f.pixelSize() + 8
            gap = max(6, int(10 / max(0.05, self.transform().m11())))
            x, y = r.left(), r.top() - gap - h
            if y < 0:
                y = r.bottom() + gap
            painter.setPen(QPen(QColor(90, 90, 90, 220), 1))
            painter.setBrush(QColor(255, 246, 200, 235))
            painter.drawRect(QRectF(x, y, w, h))
            painter.setPen(QColor(20, 20, 20))
            painter.drawText(QRectF(x + 5, y + 2, w - 8, h - 4), Qt.AlignLeft | Qt.AlignVCenter, tag)
            painter.setBrush(Qt.NoBrush)

    def _hit_char(self, pos) -> int:
        """点选要准：优先取「真的包含这个点、且面积最小」的框。
        框常比字高（行带高度），只按中心最近会误选到隔壁很长的框。"""
        if self.locked is not None and 0 <= self.locked < len(self.rects):
            return self.locked
        best, best_area = -1, 1e18
        for i, item in enumerate(self.rects):
            if item.data(2) or item.data(1) == "nobox" or item.rect().width() <= 1 or item.rect().height() <= 1:
                continue
            r = item.rect()
            if r.contains(pos):
                area = r.width() * r.height()
                if area < best_area:
                    best, best_area = i, area
        if best >= 0:
            return best
        # 没命中：只有离得很近才算，别整页乱抓
        best, bestd = -1, 1e18
        for i, item in enumerate(self.rects):
            if item.data(2) or item.data(1) == "nobox" or item.rect().width() <= 1 or item.rect().height() <= 1:
                continue
            r = item.rect()
            cx, cy = (r.left() + r.right()) / 2, (r.top() + r.bottom()) / 2
            d = ((pos.x() - cx) ** 2 + (pos.y() - cy) ** 2) ** 0.5
            limit = max(18.0, min(r.width(), r.height()) * 0.5)
            if d < bestd and d <= limit:
                best, bestd = i, d
        return best

    def toggle_lock(self) -> int:
        """Enter：钉住当前框，之后点别处不会换选中，方便慢慢改这一个。"""
        if self.locked is not None:
            self.locked = None
            self.refresh_pens()
            return -1
        if self.current >= 0:
            self.locked = self.current
            self.refresh_pens()
            return self.locked
        return -1

    def refresh_pens(self) -> None:
        blue = QPen(QColor(70, 160, 255, 240), 2)
        blue.setCosmetic(True)
        for i, item in enumerate(self.rects):
            st = item.data(1) or "ok"
            if i in self.multi:
                item.setPen(blue)
                item.setVisible(True)
                continue
            item.setPen(self._pen_for(st, i == self.current, i == self.locked))

    def set_multi_mode(self, on: bool) -> None:
        self.multi_mode = bool(on)
        if on:
            self.show_boxes = True
        else:
            self.multi.clear()
        self.toggle_boxes(self.show_boxes)
        self.refresh_pens()

    def multi_toggle(self, idx: int, remove: bool = False) -> None:
        if remove:
            self.multi.discard(idx)
        else:
            self.multi.add(idx)
        self.refresh_pens()

    def multi_indices(self) -> list[int]:
        return sorted(i for i in self.multi if 0 <= i < len(self.rects))

    def _clear_drag(self) -> None:
        self._pressed = None
        self._move = None
        self._resize = None
        self._group = None
        self._pan = None
        self._moved = False

    def mouseMoveEvent(self, ev):
        if ev.buttons() == Qt.NoButton:
            # 松手事件丢了（点出窗口、弹框抢焦点等）时，这里兜底清掉，
            # 否则会一直按着上次的 rect0 跟着鼠标跑，看起来就是「框黏住了」。
            if (self._pressed or self._move or self._resize
                    or self._group or self._pan):
                self._clear_drag()
                self.viewport().setCursor(Qt.ArrowCursor)
                self.viewport().update()
        if self._pan is not None:
            origin, h0, v0 = self._pan
            d = ev.position() - origin
            self.horizontalScrollBar().setValue(h0 - int(d.x()))
            self.verticalScrollBar().setValue(v0 - int(d.y()))
            ev.accept()
            return
        if self._group is not None:
            origin, items = self._group
            cur = self.mapToScene(ev.position().toPoint())
            d = cur - origin
            if abs(d.x()) > 1 or abs(d.y()) > 1:
                self._moved = True
            for i, r0 in items:
                self.rects[i].setRect(r0.translated(d.x(), d.y()))
            self.viewport().update()
            return
        if self._band_start is not None and self._band_item is not None:
            cur = self.mapToScene(ev.position().toPoint())
            self._band_item.setRect(QRectF(self._band_start, cur).normalized())
            return
        if self._area_start is not None and self._area_item is not None:
            cur = self.mapToScene(ev.position().toPoint())
            self._area_item.setRect(QRectF(self._area_start, cur).normalized())
            return
        if self._resize:
            idx, edge = self._resize
            pos = self.mapToScene(ev.position().toPoint())
            d = pos - self._drag_origin
            if abs(d.x()) > 1 or abs(d.y()) > 1:
                self._moved = True
            r = QRectF(self._orig_rect)
            if edge & 1:
                r.setLeft(r.left() + d.x())
            if edge & 2:
                r.setRight(r.right() + d.x())
            if edge & 4:
                r.setTop(r.top() + d.y())
            if edge & 8:
                r.setBottom(r.bottom() + d.y())
            if r.width() < 3:
                r.setWidth(3)
            if r.height() < 3:
                r.setHeight(3)
            self.rects[idx].setRect(r)
            self.viewport().update()
            return
        if self._move:
            idx, origin, rect0 = self._move
            pos = self.mapToScene(ev.position().toPoint())
            d = pos - origin
            if abs(d.x()) > 1 or abs(d.y()) > 1:
                self._moved = True
            self.rects[idx].setRect(rect0.translated(d.x(), d.y()))
            self.viewport().update()
            return
        if self._pressed:
            idx, origin, rect0 = self._pressed
            pos = self.mapToScene(ev.position().toPoint())
            d = pos - origin
            if abs(d.x()) > 1 or abs(d.y()) > 1:
                self._moved = True
            self.rects[idx].setRect(rect0.translated(d.x(), d.y()))
            self.viewport().update()
            return
        item = self.itemAt(ev.position().toPoint())
        idx = int(item.data(0)) if isinstance(item, QGraphicsRectItem) and item.data(0) is not None else -1
        if idx != getattr(self, "_hover", -2):
            self._hover = idx
            self.hovered.emit(idx)
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):
        if getattr(self, "_hover", -2) != -1:
            self._hover = -1
            self.hovered.emit(-1)
        super().leaveEvent(ev)

    def dragMoved(self) -> bool:
        return bool(self._moved)

    def collect_chars(self, chars: list[dict]) -> list[dict]:
        """把场景里当前的框位置抄回字表——防止「拖了但没落库，一次重绘又弹回去」。"""
        if self.boxes_locked or len(self.rects) != len(chars):
            return [dict(c) for c in chars]
        out = []
        for c, r in zip(chars, self.rects):
            d = dict(c)
            if c.get("punct") or c.get("yolo_missing") or c.get("st") == "nobox":
                out.append(d)
                continue
            rr = r.rect()
            d["x0"], d["y0"] = int(round(rr.left())), int(round(rr.top()))
            d["x1"], d["y1"] = int(round(rr.right())), int(round(rr.bottom()))
            out.append(d)
        return out

    def mouseReleaseEvent(self, ev):
        try:
            self._mouse_release(ev)
        finally:
            self._clear_drag()

    def _mouse_release(self, ev):
        if self._pan is not None:
            self._pan = None
            self.viewport().setCursor(Qt.ArrowCursor)
            ev.accept()
            return
        if self._band_start is not None and self._band_item is not None:
            r = self._band_item.rect()
            self.scene_.removeItem(self._band_item)
            self._band_item = None
            self._band_start = None
            add = bool(ev.modifiers() & Qt.ShiftModifier)
            if not add:
                self.multi.clear()
            for i, item in enumerate(self.rects):
                if item.isVisible() and item.data(1) != "nobox" and item.rect().intersects(r):
                    self.multi.add(i)
            self.refresh_pens()
            self.statusMessage.emit(f"框选 {len(self.multi)} 个框") if hasattr(self, "statusMessage") else None
            return
        if self._area_start is not None and self._area_item is not None:
            r = self._area_item.rect()
            self.scene_.removeItem(self._area_item)
            self._area_item = None
            self._area_start = None
            if r.width() > 8 and r.height() > 8:
                sig = self.boxCreated if self.add_mode else self.areaSelected
                sig.emit(int(r.left()), int(r.top()), int(r.right()), int(r.bottom()))
            return
        if self._group is not None:
            if self._moved and not self.boxes_locked:
                self.boxesMoved.emit()
            return
        if self._resize:
            idx, _ = self._resize
            r = self.rects[idx].rect()
            self._resize = None
            self.boxChanged.emit(idx, int(r.left()), int(r.top()), int(r.right()), int(r.bottom()))
            return
        if self._pressed:
            idx, _, rect0 = self._pressed
            r = self.rects[idx].rect()
            self._pressed = None
            if self._moved:
                self.boxChanged.emit(idx, int(r.left()), int(r.top()), int(r.right()), int(r.bottom()))
            else:
                self.rects[idx].setRect(rect0)
                self.charClicked.emit(idx)
            return
        if self._move:
            idx, _, _ = self._move
            r = self.rects[idx].rect()
            self._move = None
            self.boxChanged.emit(idx, int(r.left()), int(r.top()), int(r.right()), int(r.bottom()))
            return
        super().mouseReleaseEvent(ev)

    def contextMenuEvent(self, ev):
        item = self.itemAt(ev.pos())
        if item is not None and item.data(1) == "unmatched":
            self.extraClicked.emit(item.data(4))
            return
        idx = int(item.data(0)) if isinstance(item, QGraphicsRectItem) and item.data(0) is not None else -1
        if idx < 0:
            # 框隐藏时也能右键：按位置找一个最近的字框
            idx = self._hit_char(self.mapToScene(ev.pos()))
        if idx >= 0:
            self.select(idx)
        self.contextRequested.emit(idx, ev.globalPos())

    def _edge_at(self, item: QGraphicsRectItem, p: QPointF) -> int | None:
        r = item.rect()
        tol = min(8 / max(0.05, self.transform().m11()), r.width() / 3, r.height() / 3)
        edge = 0
        if abs(p.x() - r.left()) < tol:
            edge |= 1
        if abs(p.x() - r.right()) < tol:
            edge |= 2
        if abs(p.y() - r.top()) < tol:
            edge |= 4
        if abs(p.y() - r.bottom()) < tol:
            edge |= 8
        return edge or None
