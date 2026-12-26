"""Inspect a verified local loop and navigate its exact output-frame boundaries."""
from bisect import bisect_right
from itertools import accumulate

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QProgressBar,
                               QVBoxLayout, QWidget)
from review_ui import FPS, clock
from shelf_preview import ShelfPreview


class _MixPreview(ShelfPreview):
    """Retain the last requested cut while the verified copy is being prepared."""
    frameShown = Signal(int)

    def _time(self):
        super()._time()
        self.frameShown.emit(self._frame)

    def _clear(self):
        self._queued = None
        super()._clear()

    def jump(self, frame):
        if not self._source:
            self._queued = frame
            if not self._pending:
                self.toggle()
            return
        self.seek_frame(frame)
        with QSignalBlocker(self.slider):
            self.slider.setValue(frame)

    def _start(self, frame, still):
        if self._queued is not None:
            frame, self._queued = self._queued, None
            still = True
        super()._start(frame, still)


class MixPlayer(QWidget):
    errorOccurred = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        # The collection dialog can itself open the mix dialog.
        from shelf_ui import _Row, _button, _label
        self.index = -1
        self.bounds = ()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        box = QFrame()
        box.setObjectName('viewBox')
        inner = QVBoxLayout(box)
        inner.setContentsMargins(14, 10, 14, 14)
        self.preview = _MixPreview(None)
        inner.addWidget(self.preview)
        layout.addWidget(box, 1)
        right = QVBoxLayout()
        right.setSpacing(8)
        layout.addLayout(right, 1)
        heading = QHBoxLayout()
        self.current = _label('', 'teal')
        self.elapsed = _label('', 'muted')
        self.elapsed.setStyleSheet('font: 14px "Segoe UI";')
        heading.addWidget(self.current)
        heading.addStretch()
        heading.addWidget(self.elapsed)
        right.addLayout(heading)
        self.progress = QProgressBar()
        self.progress.setAccessibleName('目前段落進度')
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.setStyleSheet("""
            QProgressBar {background:#314252; border:0; border-radius:2px;}
            QProgressBar::chunk {background:#63dfc8; border-radius:2px;}
        """)
        right.addWidget(self.progress)
        self.segments = QListWidget()
        self.segments.setAccessibleName('輪播段落，點選跳到段首')
        self.segments.setItemDelegate(_Row(self.segments))
        self.segments.setUniformItemSizes(True)
        self.segments.setMouseTracking(True)
        self.segments.setCursor(Qt.PointingHandCursor)
        self.segments.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.segments.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        right.addWidget(self.segments, 1)
        controls = QHBoxLayout()
        self.prev = _button('上一段', lambda: self.jump((self.index - 1) % self.segments.count()))
        self.next = _button('下一段', lambda: self.jump((self.index + 1) % self.segments.count()))
        for button in (self.prev, self.next):
            button.setEnabled(False)
            button.setToolTip('暫停並跳到段首，可在首尾之間循環。')
            controls.addWidget(button)
        right.addLayout(controls)
        self.preview.frameShown.connect(self._sync)
        self.preview.errorOccurred.connect(self._error)
        self.segments.currentRowChanged.connect(self.jump)
        # Clicking the already highlighted row rewinds it too.
        self.segments.itemClicked.connect(self._clicked)

    def show_mix(self, library, entry, rows, counts):
        from shelf_ui import _Item
        self.shutdown()
        if (entry.suffix != '.mp4' or not 2 <= len(rows) == len(counts) <= 24
                or any(type(n) is not int or n <= 0 for n in counts)
                or sum(counts) != entry.frames):
            self.errorOccurred.emit('試看成品與段落長度不符，請返回編輯後重試。')
            return
        self.bounds = (0, *accumulate(counts))
        with QSignalBlocker(self.segments):
            for i, ((source, _), length) in enumerate(zip(rows, counts)):
                item = _Item(source)
                item.setText(f'{i+1:02}　{source.name}')
                item.setData(Qt.UserRole + 1, f'{length/FPS:.2f} 秒')
                kind = '圖片' if source.suffix == '.png' else '影片'
                start = clock(self.bounds[i])
                item.setData(Qt.UserRole + 2, f'{start}　·　{kind}')
                item.setToolTip(f'點選暫停並跳至 {start}\n{source.name}')
                self.segments.addItem(item)
        self.prev.setEnabled(True)
        self.next.setEnabled(True)
        self.preview.library = library
        self.preview.set_entry(entry)
        self.preview.toggle()

    def _sync(self, frame):
        if not self.bounds:
            return
        index = bisect_right(self.bounds, frame) - 1
        offset = frame - self.bounds[index]
        length = self.bounds[index+1] - self.bounds[index]
        if (self.index != index or self.segments.currentRow() != index
                or not self.segments.item(index).isSelected()):
            self.index = index
            self.current.setText(f'第 {index+1} / {self.segments.count()} 段')
            self.progress.setRange(0, max(1, length - 1))
            with QSignalBlocker(self.segments):
                self.segments.setCurrentRow(index)
                self.segments.scrollToItem(self.segments.item(index))
        self.elapsed.setText(f'{clock(offset)} / {clock(length)}')
        self.progress.setValue(offset if length > 1 else 1)

    def _clicked(self, item):
        # A newly selected row was already handled by currentRowChanged.
        i = self.segments.row(item)
        if i >= 0 and (i != self.index or not self.preview.paused
                       or self.preview.slider.value() != self.bounds[i]):
            self.jump(i)

    def jump(self, index):
        if not 0 <= index < self.segments.count():
            return
        frame = self.bounds[index]
        self.preview.jump(frame)
        self._sync(frame)
        self.elapsed.setText('定位中…')

    def _error(self, message):
        self._sync(0)
        self.errorOccurred.emit(message)

    def shutdown(self):
        self.preview.shutdown()
        self.preview.library = None
        self.bounds = ()
        self.index = -1
        with QSignalBlocker(self.segments):
            self.segments.clear()
        self.current.clear()
        self.elapsed.clear()
        self.progress.reset()
        self.prev.setEnabled(False)
        self.next.setEnabled(False)

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)
