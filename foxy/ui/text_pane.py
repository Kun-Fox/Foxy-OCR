"""右侧文本：可编辑，光标移动/点击时通知主窗口做字-框联动。"""
from __future__ import annotations

from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QTextCursor, QColor, QTextCharFormat, QFont, QPalette
from PySide6.QtWidgets import QTextEdit, QMenu


class TextPane(QTextEdit):
    cursorMoved = Signal(int)      # 光标在纯文本中的位置
    textEdited = Signal()
    charContext = Signal(int)      # 右键某个字（位置）
    returnPressed = Signal()       # Enter：钉住/解除当前框

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(QFont("Microsoft YaHei", 15))
        self.setLineWrapMode(QTextEdit.WidgetWidth)
        self.setTabChangesFocus(True)
        self.setPlaceholderText("识别结果会出现在这里…")
        # 选中字用黄色（默认的蓝底在暗色主题里太不显眼）
        pal = self.palette()
        pal.setColor(QPalette.Highlight, QColor(255, 214, 102))
        pal.setColor(QPalette.HighlightedText, QColor(20, 20, 20))
        self.setPalette(pal)
        self._suppress = False
        self.cursorPositionChanged.connect(self._on_cursor)
        self.textChanged.connect(self._on_text)

    def set_page_text(self, text: str) -> None:
        self._suppress = True
        self.setPlainText(text)
        self._suppress = False

    def keyPressEvent(self, ev) -> None:  # noqa: N802
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and not (ev.modifiers() & Qt.ShiftModifier):
            self.returnPressed.emit()
            ev.accept()
            return
        super().keyPressEvent(ev)

    def _on_cursor(self) -> None:
        if not self._suppress:
            self.cursorMoved.emit(self.textCursor().position())

    def _on_text(self) -> None:
        if not self._suppress:
            self.textEdited.emit()

    def highlight(self, start: int, length: int) -> None:
        self._suppress = True
        cur = QTextCursor(self.document())
        cur.setPosition(max(0, start))
        cur.setPosition(max(0, start) + max(1, length), QTextCursor.KeepAnchor)
        self.setTextCursor(cur)
        self._suppress = False

    def set_hover(self, start: int, length: int = 1) -> None:
        """图上悬停时，用白底标出对应文字，不动光标（黄色留给"选中"）。"""
        sel = QTextEdit.ExtraSelection()
        cur = QTextCursor(self.document())
        cur.setPosition(max(0, start))
        cur.setPosition(max(0, start) + max(0, length), QTextCursor.KeepAnchor)
        sel.cursor = cur
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(255, 255, 255))
        sel.format = fmt
        self.setExtraSelections([sel] if length > 0 else [])

    def clear_hover(self) -> None:
        self.setExtraSelections([])

    def cursor_pos(self) -> int:
        return self.textCursor().position()

    def set_cursor_pos(self, pos: int) -> None:
        self._suppress = True
        cur = QTextCursor(self.document())
        cur.setPosition(max(0, min(pos, len(self.toPlainText()))))
        self.setTextCursor(cur)
        self.ensureCursorVisible()
        self._suppress = False

    def contextMenuEvent(self, ev) -> None:
        pos = self.cursorForPosition(ev.pos()).position()
        self.charContext.emit(pos)
        menu = self.createStandardContextMenu()
        menu.exec(ev.globalPos())
