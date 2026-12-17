"""帮助窗口：上手流程 / 校对操作 / 快捷键（快捷键从动作里现取，不会过期）。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QTabWidget, QTextBrowser,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

STEPS = """<h3>导入与校对</h3>
<p>在「文件」中新建日记本，再通过「文件 → 导入」添加照片或文件夹。点击目录切换页面。</p>
<p>点击原稿上的字框，右侧正文会高亮对应文字。需要输入时，点击正文。使用 Ctrl+U 标记待识别字，在「字库 → △ 待识别」查看字图。</p>
<h3>完成本页校对</h3>
<p>按 Ctrl+Enter 标记当前页已完成。默认跳到下一待校页，可在「页面」菜单关闭自动翻页。若要重新校对，点击「取消完成」。</p>
<p>原稿和正文标题栏的锁分别保护字框和文字。校对进度与训练集独立，点击「确认字框」才会纳入训练集。</p>
<h3>面板与导出</h3>
<p>在「视图」中打开字形预览或检查器。通过「文件 → 导出」保存 Markdown 或 Word 文档。</p>"""

EDITS = """<h3>字框操作</h3>
<ul>
<li>点击「YOLO 检测」重新检测本页，现有字框会被替换。手动校准后建议使用「按位置重新编号」，保留字框位置与正文。</li>
<li>右键原稿，选择「画字框」并拖动，按 Esc 退出。拖动已有框可移动，拖边缘可调整大小。</li>
<li>选框后按 Del 删除。开启「框字联动」会同时删除文字，关闭后只删除框。正文内按 Del 编辑文字。</li>
<li>Ctrl+E 开启多选，Shift 单击移出选区，Ctrl+Shift+S 拆分字框。Ctrl+Z 撤销。</li>
<li>独立校框窗口、按行重排、整页 OCR 重建均在「字框 → 兼容工具」。</li>
</ul>
<h3>识别与训练</h3>
<p>「页面 → 重新识别本页文字」替换文字。校准字框后，点击「确认字框」。通过「字框 → 训练 YOLO」导出或训练。</p>"""


def _shortcuts(parent) -> list[tuple[str, str]]:
    rows = []
    for act in parent.findChildren(QAction):
        seq = act.shortcut().toString()
        if not seq:
            continue
        text = act.text().replace("&", "").strip()
        if not text:
            continue
        rows.append((seq, text))
    rows.sort(key=lambda r: (r[1], r[0]))
    return rows


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("帮助 — Foxy-OCR")
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._browser(STEPS), "上手")
        tabs.addTab(self._browser(EDITS), "校对操作")
        tabs.addTab(self._table(_shortcuts(parent)), "快捷键")
        lay.addWidget(tabs)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        box.accepted.connect(self.accept)
        lay.addWidget(box)

    @staticmethod
    def _browser(html: str) -> QTextBrowser:
        b = QTextBrowser()
        b.setOpenExternalLinks(False)
        b.setHtml(html)
        return b

    @staticmethod
    def _table(rows: list[tuple[str, str]]) -> QTreeWidget:
        t = QTreeWidget()
        t.setColumnCount(2)
        t.setHeaderLabels(["快捷键", "动作"])
        t.setRootIsDecorated(False)
        t.setUniformRowHeights(True)
        for seq, text in rows:
            QTreeWidgetItem(t, [seq, text])
        t.setColumnWidth(0, 180)
        return t
