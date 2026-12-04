"""帮助窗口：上手流程 / 校对操作 / 快捷键（快捷键从动作里现取，不会过期）。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QTabWidget, QTextBrowser,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

STEPS = """<h3>三步开始</h3>
<ol>
  <li><b>新建日记本</b>：填书名、年份、学期（例如 第18本 / 2023 / 高三上）。</li>
  <li><b>导入照片</b>：选文件夹时按文件名里的数字排序，<code>18002</code> 排在 <code>18010</code> 前面。</li>
  <li><b>逐页校对</b>：点左边图上的字，右边会高亮；直接改右边的字即可，只动你改的那个。</li>
</ol>

<h3>一页改完的标准</h3>
<ul>
  <li>没有「待确认」的字（<code>Ctrl+U</code> 标的都处理掉）；</li>
  <li>框都对得上字（整页偏了就 <code>Ctrl+Alt+方向键</code> 整体挪）；</li>
  <li>没有「孤儿框」（删字留下的灰虚线框，可「页面 → 清掉本页空框」）。</li>
</ul>

<h3>不想再被改动</h3>
<p>改完点「完成本页校对」（Ctrl+Enter）会把这一页标成已完成；点错了再按一次就是「取消已完成」，可以接着改。
想把这一页的字全部收进字库，用「字库 → 整页入库（全部字）」。

这一页确认无误后，用「页面 → 锁定文字」「锁定字框」。锁定后重跑、拖动、删框都会被挡住；
要改先解锁。<b>锁定状态是按页存的，换页不会丢。</b></p>

<h3>导出</h3>
<p>「文件 → 导出 Markdown / 导出 Word」；还能「导出时合并成段落」（只按行首缩进分段）。
还有待确认字时会先问你一句。</p>
"""

EDITS = """<h3>改字（会改右边的文本）</h3>
<ul>
  <li>直接改右边：只动你改的那个字，别的框坐标一点不动。</li>
  <li>右键 → 改字 → 这个字是…：弹框输入，等价于直接改。</li>
  <li>右键 → 改字 → 与左右对调：两个字互换，框留在原地。</li>
  <li>右键 → 改字 → 英文框：连写成一个词（<code>foxy</code> 不会拆行）。</li>
</ul>

<h3>改框（不动文本）</h3>
<ul>
  <li>拖动框内部移动、拖四角改大小；<code>Del</code> 只删框，字留在右边。</li>
  <li>并入前一个字 / 删除此框 / 改为图表区（图表区导出时会按图片放回去）。</li>
  <li>选中一堆框：<code>Ctrl+E</code> 进「编辑截取」，框选多个后整组拖、整组删、按数字切分。</li>
</ul>

<h3>标注（只改状态）</h3>
<p>无法确认（存图 + 占位 △）、标记删除、错字保留、恢复正常；这四类都在「问题清单」里有单独一页。</p>

<h3>重跑的三件事</h3>
<ul>
  <li><b>重跑文字</b>：重新识别，覆盖右边文字，框不动。</li>
  <li><b>重跑框</b>：只重算坐标，<b>一个字都不改</b>；行结构不变。</li>
  <li><b>重跑整本</b>：整本重新识别文字（锁定文字的页会被跳过并提示）。</li>
</ul>
"""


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
