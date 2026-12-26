"""Read-only local telemetry preview. Only explicit button clicks request a panel change."""
from html import escape
from math import isfinite

from PySide6.QtCore import Qt, QDateTime, QRectF, QSignalBlocker, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStyle,
                               QStackedWidget, QStyleOptionComboBox, QStylePainter,
                               QVBoxLayout, QWidget)
import gauge
import overlay
from overlay_ui import CheckBox, OverlayEditor, StepBox


_STYLE = """
QDialog#meter {background:#10161f;}
QDialog#meter QWidget {font:14px "Microsoft JhengHei UI";color:#ebf4fb;}
QFrame#scope, QFrame#readings {background:#18232f;border:1px solid #304051;border-radius:15px;}
QFrame#readings {border-radius:12px;}
QFrame#rule {background:#304151;border:none;}
QDialog#meter QLabel#heading {font-size:22px;font-weight:700;}
QDialog#meter QLabel#muted {color:#abbfce;}
QDialog#meter QLabel#hint {font-size:13px;color:#a5bace;}
QDialog#meter QLabel#value {font:600 16px "Segoe UI";color:#eef9ff;}
QDialog#meter QLabel#clock {font:14px "Segoe UI";color:#b1c8d5;}
QDialog#meter QLabel#supplement {font-size:13px;color:#8ddfd0;}
QDialog#meter QPushButton {background:#263442;border:1px solid #374b60;
                          border-radius:8px;padding:5px 9px;font-weight:600;}
QDialog#meter QPushButton:hover {background:#34485a;border-color:#587086;}
QDialog#meter QPushButton:checked {background:#193f42;border-color:#4cbba8;color:#85efda;}
QDialog#meter QPushButton#period {padding:5px 3px;font-size:13px;}
QDialog#meter QPushButton#close {background:transparent;color:#b6c8d7;border:none;}
QDialog#meter QPushButton#close:hover {background:#243645;color:#92f0dd;}
QDialog#meter QPushButton#halt {color:#ffbdaf;background:#36282c;border-color:#714448;}
QDialog#meter QPushButton#halt:hover {background:#5a3034;}
QDialog#meter QPushButton#send {background:#63e5cb;color:#092a2c;border-color:#63e5cb;}
QDialog#meter QPushButton#send:hover {background:#86f5dc;}
QDialog#meter QPushButton:disabled, QDialog#meter QPushButton#send:disabled {
    background:#222d39;color:#8191a3;border-color:#2a3746;}
QDialog#meter QPushButton:focus {border:1px solid #a4f0e3;}
QComboBox {background:#1b2836;border:1px solid #384b60;border-radius:8px;padding:5px 9px;}
QComboBox:focus, QComboBox:hover {border-color:#61d6c2;}
QComboBox:disabled {color:#8191a3;}
QComboBox::drop-down {border:none;width:20px;}
QComboBox::down-arrow {image:none;width:0;height:0;}
QComboBox QAbstractItemView {background:#1f2e3d;color:#ebf4fb;padding:4px;border:1px solid #456075;
                            outline:none;selection-background-color:#285553;}
"""


def _label(text='', style='muted'):
    label = QLabel(text)
    label.setObjectName(style)
    label.setTextFormat(Qt.PlainText)
    return label


def _button(text, action=None, style=''):
    button = QPushButton(text)
    button.setObjectName(style)
    button.setCursor(Qt.PointingHandCursor)
    button.setAutoDefault(False)
    if action:
        button.clicked.connect(action)
    return button


def _number(x, unit):
    if x is None or not isfinite(x):
        return '—'
    return f'{x:.0f} {unit}'


def _memory(used, total):
    if total is None or not isfinite(total) or total <= 0:
        return '—'
    amount = '—' if used is None or not isfinite(used) else f'{max(0, used)/1024:.1f}'
    return f'{amount} / {total/1024:.1f} GiB'


class _Screen(QWidget):
    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.note = ''
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAccessibleName('水冷螢幕預覽')

    def show_image(self, image, note=''):
        self.image, self.note = image, note
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            size = min(self.width(), self.height(), 496) - 14
            r = QRectF((self.width()-size)/2, (self.height()-size)/2, size, size)
            disk = QPainterPath()
            disk.addEllipse(r)
            p.fillPath(disk, QColor('#0c131d'))
            if self.image.isNull():
                p.setPen(QColor('#a6bccd'))
                p.drawText(r, Qt.AlignCenter, self.note)
            else:
                p.setClipPath(disk)
                p.drawImage(r, self.image)
                p.setClipping(False)
            p.setPen(QPen(QColor('#537688'), 1.2))
            p.drawPath(disk)
            p.setPen(QPen(QColor('#2c4153'), 1.5))
            p.drawEllipse(r.adjusted(-4, -4, 4, 4))


class _CardList(QComboBox):
    def __init__(self):
        super().__init__()
        self.setAccessibleName('顯示卡')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        bounds = self.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, self)
        opt.currentText = self.fontMetrics().elidedText(opt.currentText, Qt.ElideMiddle, bounds.width()-5)
        with QStylePainter(self) as p:
            p.drawComplexControl(QStyle.CC_ComboBox, opt)
            p.drawControl(QStyle.CE_ComboBoxLabel, opt)
            x, y = self.width()-15, self.height()/2
            chevron = QPainterPath()
            chevron.moveTo(x-4, y-2)
            chevron.lineTo(x, y+2)
            chevron.lineTo(x+4, y-2)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor('#9ed5ce' if self.isEnabled() else '#758596'), 1.7))
            p.drawPath(chevron)


class _Status(QLabel):
    """Keep the full message for accessibility and the tooltip at small widths."""
    def paintEvent(self, event):
        r = self.contentsRect().adjusted(3, 0, -3, 0)
        text = ' '.join(self.text().splitlines())
        with QPainter(self) as p:
            p.setPen(QColor('#a5bace'))
            p.drawText(r, Qt.AlignVCenter | Qt.AlignLeft,
                       self.fontMetrics().elidedText(text, Qt.ElideRight, r.width()))


class MeterDialog(QDialog):
    cast = Signal(int, int, int)
    stop = Signal()

    def __init__(self, parent, index=0, mode=0, interval=30, active=False, name='',
                 layer=None, media_title='', motion=False, seconds=0, live=True):
        super().__init__(parent)
        self.setWindowTitle('硬體監看')
        self.setObjectName('meter')
        self.setStyleSheet(_STYLE)
        self.setWindowModality(Qt.WindowModal)
        self.index = index
        self.name = name if index >= 0 else ''
        self.mode = 2 if mode == 2 else int(index >= 0 and mode == 1)
        self.media_title = media_title
        self.motion, self.seconds = motion, seconds
        self._ready = False
        self._background_error = ''
        self._interval = interval if type(interval) is int and 1 <= interval <= 3600 else 30
        self._sample = self._names = None
        self._message = ''
        self._missing = False
        self._missing_keys = ()

        body = QHBoxLayout(self)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(18)
        scope = QFrame()
        scope.setObjectName('scope')
        body.addWidget(scope, 44)
        left = QVBoxLayout(scope)
        left.setContentsMargins(10, 8, 10, 11)
        left.setSpacing(5)
        self.pages = QStackedWidget()
        self.preview = _Screen()
        self.canvas = overlay.Canvas()
        if layer is not None:
            self.canvas.set_layer(layer)
        self.pages.addWidget(self.preview)
        self.pages.addWidget(self.canvas)
        left.addWidget(self.pages, 1)
        state = QHBoxLayout()
        self.connection = _label()
        self.clock = _label('', 'clock')
        state.addSpacing(4)
        state.addWidget(self.connection)
        state.addStretch()
        state.addWidget(self.clock)
        state.addSpacing(4)
        left.addLayout(state)
        self.status = _Status()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setObjectName('hint')
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setMargin(3)
        left.addWidget(self.status)

        right = QVBoxLayout()
        body.addLayout(right, 56)
        right.setSpacing(7)
        head = QHBoxLayout()
        head.addWidget(_label('硬體監看', 'heading'))
        head.addSpacing(4)
        self.activity = _label('', 'hint')
        head.addWidget(self.activity)
        head.addStretch()
        self.close_button = _button('關閉', self.reject, 'close')
        head.addWidget(self.close_button)
        right.addLayout(head)
        self.gpu = _CardList()
        self.gpu.currentIndexChanged.connect(self._select)
        self._row(right, '顯示卡').addWidget(self.gpu, 1)
        self.modes = self._choice(right, '版面', [(0, '總覽'), (1, '顯卡'), (2, '素材疊圖')], self.mode)
        self.modes.idClicked.connect(self._layout_changed)
        sensor = QHBoxLayout()
        sensor.setSpacing(7)
        sensor.addWidget(_label('CPU 溫度'))
        self.cpu_temp = _label('—', 'value')
        sensor.addWidget(self.cpu_temp)
        self.cpu_source = _Status()
        self.cpu_source.setTextFormat(Qt.PlainText)
        self.cpu_source.setObjectName('hint')
        self.cpu_source.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        sensor.addWidget(self.cpu_source, 1)
        right.addLayout(sensor)

        readings = self.readings = QFrame()
        readings.setObjectName('readings')
        grid = QGridLayout(readings)
        grid.setContentsMargins(13, 9, 13, 9)
        grid.setVerticalSpacing(5)
        grid.setHorizontalSpacing(12)
        self.cpu, self.ram, self.util, self.vram = [_label('—', 'value') for _ in range(4)]
        for i, (name, value) in enumerate(zip(('CPU', 'RAM', 'GPU', 'VRAM'),
                                                (self.cpu, self.ram, self.util, self.vram))):
            row, col = divmod(i, 2)
            grid.addWidget(_label(name), row, col*3)
            grid.addWidget(value, row, col*3+1, Qt.AlignRight)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(4, 2)
        divider = QFrame()
        divider.setObjectName('rule')
        divider.setFixedWidth(1)
        grid.addWidget(divider, 0, 2, 2, 1)
        rule = QFrame()
        rule.setObjectName('rule')
        rule.setFixedHeight(1)
        grid.addWidget(rule, 2, 0, 1, 5)
        extra = QHBoxLayout()
        extra.setSpacing(6)
        extra.addWidget(_label('NVIDIA 補充', 'supplement'))
        self.temperature, self.power = _label('—', 'value'), _label('—', 'value')
        for title, value in (('溫度', self.temperature), ('功耗', self.power)):
            extra.addStretch()
            extra.addWidget(_label(title))
            extra.addWidget(value)
        grid.addLayout(extra, 3, 0, 1, 5)
        right.addWidget(readings, 1)
        self.live = CheckBox('只傳數值')
        self.live.setMinimumWidth(84)
        self.live.setChecked(bool(live))
        self.live.setToolTip('持續更新只傳數值，保留面板上的背景。單次投放仍由電腦合成。')
        self.canvas.set_live(self.live.isChecked())
        self.live.toggled.connect(self._switch_live)
        self.editor = OverlayEditor(self.canvas, _CardList(), media_title, self.live)
        left.insertWidget(1, self.editor.scale_bar)
        self.editor.changed.connect(self._overlay_state)
        right.addWidget(self.editor, 1)
        self.periods = QButtonGroup(self)
        timing = self._row(right, '間隔')
        timing.setSpacing(4)
        for n in (1, 5, 15, 30, 60):
            preset = _button(f'{n} 秒', style='period')
            preset.setCheckable(True)
            self.periods.addButton(preset, n)
            preset.setChecked(self.interval == n)
            timing.addWidget(preset, 1)
        self.seconds_input = StepBox()
        self.seconds_input.setFixedWidth(91)
        self.seconds_input.setAccessibleName('自訂更新間隔，單位為秒')
        self.seconds_input.setToolTip('輸入 1 到 3600 秒，或使用上下鍵調整。')
        self.seconds_input.setRange(1, 3600)
        self.seconds_input.setSuffix(' 秒')
        self.seconds_input.setValue(self.interval)
        self.seconds_input.valueChanged.connect(self._interval_changed)
        self.periods.idClicked.connect(self.seconds_input.setValue)
        timing.addWidget(self.seconds_input)
        self.hint = _label('', 'hint')
        self.hint.setWordWrap(True)
        right.addWidget(self.hint)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.stop_button = _button('停止並熄屏', self.stop.emit, 'halt')
        self.once = _button('單次投放', lambda: self.cast.emit(self.index, self.mode, 0))
        self.repeat = _button('持續更新', lambda: self.cast.emit(self.index, self.mode, self.interval), 'send')
        for button in (self.stop_button, self.once, self.repeat):
            button.setMinimumHeight(38)
            actions.addWidget(button, 1)
        right.addLayout(actions)
        self.set_active(active)
        self._display_mode()
        self.present(None, '正在讀取硬體資料…')
        self.resize(818, 508 if self.mode == 2 else 434)

    @property
    def layer(self):
        return self.canvas.layer

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape and self.editor.cancel_scale():
            event.accept()
            return
        super().keyPressEvent(event)

    @property
    def interval(self):
        return self._interval

    @interval.setter
    def interval(self, seconds):
        self.seconds_input.setValue(seconds)

    def set_background(self, image, error=''):
        """Cache the latest cropped frame without redrawing unrelated controls."""
        ready = (not error and bool(self.media_title) and isinstance(image, QImage)
                 and image.size().toTuple() == (480, 480))
        if not ready and not error and isinstance(image, QImage) and not image.isNull() and self.media_title:
            error = '素材尺寸不符，請重新載入。'
        changed = (self._ready, self._background_error) != (ready, error)
        self._ready, self._background_error = ready, error
        self.canvas.set_background(image if ready else QImage())
        if changed and self.mode == 2:
            self._overlay_state()

    @staticmethod
    def _row(layout, title):
        row = QHBoxLayout()
        row.setSpacing(6)
        label = _label(title)
        label.setFixedWidth(50)
        row.addWidget(label)
        layout.addLayout(row)
        return row

    def _choice(self, layout, title, choices, checked):
        buttons = QButtonGroup(self)
        row = self._row(layout, title)
        for number, text in choices:
            button = _button(text)
            button.setCheckable(True)
            buttons.addButton(button, number)
            button.setChecked(number == checked)
            row.addWidget(button, 1)
        return buttons

    def set_active(self, active):
        self.active = bool(active)
        self.stop_button.setVisible(self.active)
        self.stop_button.setEnabled(self.active)
        self.activity.setText('持續更新中' if self.active else '本機預覽')
        self.activity.setStyleSheet('color:#74e8d3;' if self.active else '')
        self.close_button.setToolTip('關閉視窗，保留目前的面板設定。')

    def _layout_changed(self, mode):
        self.mode = mode
        self._display_mode()
        self._refresh()

    def _display_mode(self):
        editing = self.mode == 2
        self.editor.setVisible(editing)
        self.editor.scale_bar.setVisible(editing)
        self.editor.scale_bar.setEnabled(bool(self.media_title))
        self.readings.setVisible(not editing)
        self.setMinimumSize(740, 468 if editing else 380)
        self._hint()

    def _interval_changed(self, seconds):
        self._interval = seconds
        self.periods.setExclusive(False)
        for preset in self.periods.buttons():
            preset.setChecked(self.periods.id(preset) == seconds)
        self.periods.setExclusive(True)
        self._hint()

    def _switch_live(self):
        self.canvas.set_live(self.live.isChecked())
        self._hint()
        self._overlay_state()

    def _hint(self):
        rapid = '快速更新會頻繁寫入面板，實際間隔受 USB 速度限制。'
        text = '持續更新會定期傳送圖片，寫入面板儲存空間。'
        warning = self.interval < 15
        if self.mode == 2 and self.live.isChecked():
            text = '背景只傳一次，原廠字型和位置可能略有差異。\n面板時間取自裝置，單次投放仍由電腦合成。'
            warning = bool(self._missing_keys)
            if warning:
                text += '\n請取消勾選缺值項目，或取消「只傳數值」。'
        elif self.mode == 2 and self.motion:
            text = '依播放進度接續，每次更新會重傳影片，切換時可能短暫跳動。'
            if self.interval < 15:
                text += '\n' + rapid
        elif self.interval < 15:
            text = rapid
        self.hint.setStyleSheet('color:#f3ca8c;' if warning else '')
        self.hint.setText(text)

    def _cards(self, names):
        if names == self._names:
            return
        if self._names is None and not names and self.index == 0 and not self.name and not self.active:
            self.index = -1
            if self.mode == 1:
                self.mode = 0
                self.modes.button(0).setChecked(True)
        self._names = names
        if not self.name and 0 <= self.index < len(names):
            self.name = names[self.index]
        self._missing = self.index >= 0 and (self.index >= len(names) or names[self.index] != self.name)
        with QSignalBlocker(self.gpu):
            self.gpu.clear()
            for i, name in enumerate(names):
                self.gpu.addItem(f'GPU {i}　{name}', i)
                self.gpu.setItemData(i, escape(name), Qt.ToolTipRole)
            self.gpu.addItem('僅 CPU 與 RAM', -1)
            if self._missing:
                self.gpu.addItem(f'未連線　GPU {self.index}　{self.name}', None)
                self.gpu.setCurrentIndex(self.gpu.count()-1)
                self.gpu.model().item(self.gpu.currentIndex()).setEnabled(False)
            else:
                self.gpu.setCurrentIndex(self.gpu.findData(self.index))

    def _select(self):
        index = self.gpu.currentData()
        if index is None or self._sample is None:
            return
        self.index = index
        self.name = self._names[index] if index >= 0 else ''
        if index == -1 and self.mode == 1:
            self.mode = 0
            self.modes.button(0).setChecked(True)
        if self._missing:
            self._missing = False
            with QSignalBlocker(self.gpu):
                self.gpu.removeItem(self.gpu.count()-1)
        self._refresh()

    def present(self, sample, message):
        self._sample, self._message = sample, message
        if sample is not None:
            self._cards(tuple(card.name for card in sample.gpus))
        self._refresh()

    def _refresh(self):
        sample = self._sample
        connected = sample is not None
        self.gpu.setEnabled(connected)
        self.gpu.setToolTip(escape(self.gpu.currentText()))
        self.modes.button(1).setEnabled(self.index >= 0)
        valid = connected and not self._missing
        card = sample.gpus[self.index] if valid and self.index >= 0 else None
        used = (sample.total - sample.available if connected and sample.available is not None
                and sample.total is not None else None)
        self.cpu.setText(_number(sample.cpu, '%') if connected else '—')
        self.ram.setText(_memory(used, sample.total) if connected else '—')
        self.util.setText(_number(card.util, '%') if card else '—')
        self.vram.setText(_memory(card.used, card.total) if card else '—')
        self.temperature.setText(_number(card.temperature, '°C') if card else '—')
        self.power.setText(_number(card.power, 'W') if card else '—')
        temp = getattr(sample, 'cpu_temp', None)
        source = getattr(sample, 'cpu_source', '')
        if temp is None or not isfinite(temp) or temp < 0:
            self.cpu_temp.setText('—')
            detail = '請在 MSI Afterburner 啟用 CPU 溫度監測。'
        else:
            self.cpu_temp.setText(f'{int(temp + .5)} °C')
            detail = '來源　' + (source or '未提供')
        self.cpu_source.setText(detail)
        self.cpu_source.setToolTip(escape(detail))
        self.clock.setText(QDateTime.fromMSecsSinceEpoch(sample.stamp).toString('HH:mm:ss') if connected else '')
        provider=getattr(sample,'provider','ARGUS')
        self.connection.setText(f'●  {provider} 已連線' if connected else '●  等待監測資料')
        self.connection.setStyleSheet('color:#74e8d3;' if connected else 'color:#edc68f;')
        if self.mode == 2:
            self.canvas.set_sample(sample if valid else None, self.index if valid else -1)
            self._overlay_state()
            return
        self.pages.setCurrentWidget(self.preview)
        message = self._message or ('已取得最新資料' if connected else '等待硬體資料')
        note = '等待硬體資料'
        image = QImage()
        if connected and self._missing:
            note = '找不到所選顯卡'
            message = '所選顯卡已離線，請重新選擇或等待恢復。'
        if valid:
            try:
                image = gauge.render(sample, self.index, self.mode)
                valid = isinstance(image, QImage) and image.size().toTuple() == (480, 480)
            except Exception:
                valid = False
            if not valid:
                image = QImage()
                note = '暫時無法產生預覽'
                message = '請稍候再試，或切換其他版面。'
        self.preview.show_image(image, note)
        self._availability(message, valid)

    def _overlay_state(self):
        if self.mode != 2:
            return
        valid = False
        missing = ()
        if self._ready:
            self.pages.setCurrentWidget(self.canvas)
        else:
            self.pages.setCurrentWidget(self.preview)
            note = '正在準備素材' if self.media_title else '尚未加入素材'
            self.preview.show_image(QImage(), '素材暫時無法預覽' if self._background_error else note)
        if not self.media_title:
            message = '請先在主畫面加入圖片、GIF 或影片。'
        elif not self._ready:
            message = self._background_error or '正在準備素材預覽…'
        elif self._sample is None:
            message = self._message or '等待硬體資料'
        elif self._missing:
            message = '所選顯卡已離線，請重新選擇或等待恢復。'
        elif not any(item.enabled for item in self.layer.items):
            message = '請至少勾選一項要顯示的數值。'
        else:
            valid = True
            message = self._message or '已取得最新資料'
            if self.live.isChecked():
                missing = overlay.missing(self._sample, self.index, self.layer)
                if missing:
                    message = '缺少讀值　' + '、'.join(overlay.LABELS[key] for key in missing)
            shown=[i for i in self.layer.items if i.enabled]
            if not missing and any(overlay._box(a).intersects(overlay._box(b))
                                   for n,a in enumerate(shown) for b in shown[n+1:]):
                message = '部分數值重疊，請確認排版。'
        if missing != self._missing_keys:
            self._missing_keys = missing
            self.editor.mark_missing(missing)
            self._hint()
        self._availability(message, valid, not missing)

    def _availability(self, message, valid, repeat=True):
        self.status.setText(message)
        self.status.setToolTip(escape(message))
        self.once.setEnabled(valid)
        self.repeat.setEnabled(valid and repeat)
