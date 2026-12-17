"""主工作区的配色、矢量图标和工具栏。"""
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPalette, QColor, QFont
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget, QSizePolicy, QToolButton, QLabel

PATHS = {
    "prev": "M15 5 8 12l7 7",
    "next": "M9 5l7 7-7 7",
    "save": "M4 3h12l5 5v13H4z M8 3v6h8V3 M8 21v-7h9v7",
    "undo": "M9 4 3 10l6 6 M3 10h11q7 0 7 9",
    "redo": "M15 4l6 6-6 6 M21 10H10q-7 0-7 9",
    "draw": "M3 8V3h5 M16 3h5v5 M3 16v5h5 M21 16v5h-5 M7 12h10 M12 7v10",
    "multi": "M3 3h12v12H3z M17 9h4v12H9v-4",
    "eye": "M2 12Q12 -3 22 12 12 27 2 12Z M9 12a3 3 0 1 0 6 0 3 3 0 1 0-6 0",
    "detect": "M2 8V3h5 M17 3h5v5 M2 16v5h5 M22 16v5h-5 M7 8h10v8H7z",
    "book": "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
    "done": "M4 12l5 5L20 6",
    "panel": "M3 4h18v16H3z M14 4v16",
    "lock": "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
    "filter": "M3 5h18l-7 8v6l-4 2v-8z",
}


def icon(name):
    result = QIcon()
    for state, color in ((QIcon.Off, "#dedfe2"), (QIcon.On, "#90caff")):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"/></svg>'
        pix = QPixmap(48, 48)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        QSvgRenderer(svg.encode()).render(painter)
        painter.end()
        pix.setDevicePixelRatio(2)
        result.addPixmap(pix, QIcon.Normal, state)
    return result


def apply_theme():
    app = QApplication.instance()
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    pal = QPalette()
    for role, value in {
        "Window": "#292a2d", "WindowText": "#e1e2e5", "Base": "#212225",
        "AlternateBase": "#2b2d31", "Text": "#e9eaec", "Button": "#37383c",
        "ButtonText": "#eceef1", "Highlight": "#325d88", "HighlightedText": "#ffffff",
        "PlaceholderText": "#979da7", "ToolTipBase": "#17181b", "ToolTipText": "#ffffff",
        "Link": "#80bcff", "Light": "#494b50", "Dark": "#18191b", "Mid": "#434549",
    }.items():
        pal.setColor(getattr(QPalette, role), QColor(value))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor("#85888f"))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)


def tool(action, glyph="", label=False):
    button = QToolButton()
    if glyph:
        action.setIcon(icon(glyph))
    button.setDefaultAction(action)
    button.setIconSize(QSize(18, 18))
    if label:
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if glyph else Qt.ToolButtonTextOnly)
    button.setAutoRaise(True)
    return button


def toolbar(bar, window, actions):
    window.label_tools = []
    bar.setObjectName("workbar")
    bar.setIconSize(QSize(18, 18))
    for entry in actions:
        if entry is None:
            bar.addSeparator()
        elif entry == "space":
            space = QWidget()
            space.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            bar.addWidget(space)
        elif entry == "page":
            window.page_number = QLabel("—")
            window.page_number.setAlignment(Qt.AlignCenter)
            window.page_number.setMinimumWidth(57)
            bar.addWidget(window.page_number)
        else:
            action, glyph, label = entry
            action.setIcon(icon(glyph))
            bar.addAction(action)
            button = bar.widgetForAction(action)
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if label else Qt.ToolButtonIconOnly)
            if label and glyph != "done":
                window.label_tools.append(button)
            if glyph == "done":
                button.setObjectName("finish")
                window.finish = button


STYLE = """
QMainWindow { background:#191a1d; }
QMenuBar { background:#242528; padding:3px 6px; border-bottom:1px solid #161719; }
QMenuBar::item { padding:4px 10px; border-radius:4px; }
QMenuBar::item:selected, QToolButton:hover { background:#424448; }
QMenu { background:#303135; padding:5px; border:1px solid #4b4d52; }
QMenu::item { padding:6px 28px 6px 25px; border-radius:3px; }
QMenu::item:selected { background:#2765ab; color:white; }
QMenu::separator { height:1px; background:#48494e; margin:5px 8px; }
QToolBar#workbar { padding:6px 10px; spacing:4px; border:0; border-bottom:1px solid #151619; background:#303135; }
QToolBar::separator { background:#4b4d50; width:1px; margin:5px 7px; }
QToolButton { border:none; border-radius:4px; padding:6px; }
QToolButton:checked { background:#24496d; color:#b9deff; }
QToolButton:pressed { background:#202124; }
QToolButton#finish { background:#176ad4; color:white; padding:7px 13px; border-radius:5px; }
QToolButton#finish:hover { background:#277be8; }
QToolButton#finish[complete="true"] { background:#22493e; color:#a1ebc9; }
QToolButton#finish:disabled { background:#404248; color:#92969e; }
QWidget#sidebar, QWidget#strip, QWidget#paneTitle { background:#292a2d; }
QLabel#title { color:#e7e9ed; font-weight:600; padding:0 4px; }
QLabel#muted { color:#a8b0ba; padding:0 4px; }
QPushButton { border:1px solid #505259; background:#393b40; border-radius:4px; padding:5px 11px; }
QPushButton:hover { background:#494c52; border-color:#676b72; }
QPushButton:pressed { background:#24262a; }
QPushButton:disabled { background:#303135; color:#80858d; border-color:#404247; }
QLineEdit { background:#1e1f22; border:1px solid #414348; border-radius:4px; padding:6px; }
QLineEdit:focus { border:1px solid #5b9cea; }
QTreeWidget#pages { background:#292a2d; border:none; outline:none; }
QTreeWidget#pages::item { padding:4px 0; border-radius:3px; }
QTreeWidget#pages::item:hover { background:#37393d; }
QTreeWidget#pages::item:selected { background:#344e6e; color:#eef7ff; }
QTextEdit#transcript { background:#242529; color:#e4e5e7; border:none; padding:12px; selection-background-color:#edc162; selection-color:#181a1e; }
QGraphicsView#canvas { border:none; }
QSplitter::handle { background:#18191b; }
QSplitter::handle:hover { background:#508dd8; }
QStatusBar { background:#25262a; border-top:1px solid #17181a; padding:3px 9px; color:#bdc2c9; }
QStatusBar::item { border:0; }
QStatusBar QLabel { color:#bdc2c9; padding:1px 5px; }
QDockWidget::title { background:#303135; padding:7px; }
QScrollBar:vertical { background:#212225; width:11px; margin:0; }
QScrollBar:horizontal { background:#212225; height:11px; margin:0; }
QScrollBar::handle { background:#55575c; border-radius:3px; margin:2px; min-width:24px; min-height:24px; }
QScrollBar::handle:hover { background:#777a80; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:none; }
QToolTip { color:#f0f1f3; background:#16171a; border:1px solid #474a51; padding:5px; }
"""
