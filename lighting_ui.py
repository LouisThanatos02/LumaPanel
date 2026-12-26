"""RGB controls are separate from the panel and never run on a timer."""
from html import escape
from math import cos, pi

from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, QThread
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy,
                               QSlider, QStackedWidget, QVBoxLayout, QWidget)

import lighting
import rgb_zone


STYLE = """
QDialog#rgb { background:#10161f; }
QFrame#well {background:#17212d; border:1px solid #2e3c4d; border-radius:18px;}
QLabel#caption {color:#adbfce; font-size:13px;}
QLabel#scope {color:#f5c494; font-size:13px;}
QLabel#good {color:#82e7d4; font-size:13px;}
QLabel#bad {color:#ffc09e; font-size:13px;}
QPushButton {padding:6px 10px; border-radius:9px; font-size:14px;}
QPushButton#action {background:#63e5cb; color:#092a2c; border:none; font-weight:bold; padding:9px 18px;}
QPushButton#action:hover {background:#94f4df;}
QPushButton#action:disabled {background:#304554; color:#9bafbe;}
QLineEdit, QComboBox {font:600 14px "Segoe UI"; padding:6px 9px;
  background:#182532; border:1px solid #3a5060; border-radius:8px;}
QLineEdit:focus, QComboBox:focus {border-color:#67e8d1;}
QLineEdit:disabled, QComboBox:disabled {color:#8294a4;}
QComboBox QAbstractItemView {background:#1c2938;selection-background-color:#285352;}
QMessageBox { background:#182331; }
QSlider::handle:horizontal:disabled {background:#617486;}
QSlider::sub-page:horizontal:disabled {background:#435467;}
"""


def label(text, name='caption', wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text, call):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(call)
    return b


def row(*items):
    box = QHBoxLayout()
    box.setSpacing(8)
    for w in items:
        if w is None:
            box.addStretch(1)
        else:
            box.addWidget(w)
    return box


class Ring(QWidget):
    """Illustrative ring. Sampling reads only the underlying crop, never UI pixels."""
    def __init__(self, image, choose):
        super().__init__()
        self.image, self.choose = image, choose
        self.show_frame = not image.isNull()
        if self.show_frame:
            self.setCursor(Qt.CrossCursor)
            self.setToolTip('點一下畫面上的位置取色。')
        self.setFixedSize(216, 216)
        self.phase = 0
        self.mode, self.color, self.speed = 'solid', '#62E3CB', 50
        self.clock = QTimer(self)
        self.clock.setInterval(50)
        self.clock.timeout.connect(self._tick)

    def _tick(self):
        self.phase = (self.phase + .004 + self.speed*.00025) % 1
        self.update()

    def set_style(self, mode, color, speed):
        self.mode, self.color, self.speed = mode, color, speed
        if mode in ('rainbow', 'breathe') and self.isVisible():
            self.clock.start()
        else:
            self.clock.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.set_style(self.mode, self.color, self.speed)

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if self.show_frame and event.button() == Qt.LeftButton:
            p = event.position() - QPointF(108, 108)
            if p.x()**2 + p.y()**2 < 78**2:
                x = int((p.x()+78)*self.image.width()/156)
                y = int((p.y()+78)*self.image.height()/156)
                pixel = self.image.pixelColor(x, y)
                if pixel.alpha() >= 128:
                    self.choose(pixel.name())
                    return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.translate(108, 108)
        center = QPointF()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#0a1019'))
        p.drawEllipse(center, 101, 101)
        base = QColor(self.color)
        if self.mode == 'breathe':
            power = .52 + .48*cos(self.phase*2*pi)
            base = QColor.fromRgbF(*(n*power for n in base.getRgbF()[:3]))
        glow = QRadialGradient(center, 108)
        glow.setColorAt(.64, QColor('#101722'))
        shade = base if self.mode != 'rainbow' else QColor('#6c89ce')
        glow.setColorAt(.84, shade.darker(220))
        glow.setColorAt(1, QColor('#00101722'))
        p.setBrush(glow)
        p.drawEllipse(center, 108, 108)
        p.setBrush(Qt.NoBrush)
        for i in range(48):
            c = QColor.fromHsvF((i/48+self.phase) % 1, .8, 1.) if self.mode == 'rainbow' else base
            p.setPen(QPen(c, 7, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(-91, -91, 182, 182), i*120, 41)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#0a1019'))
        p.drawEllipse(center, 81, 81)
        if self.show_frame:
            p.drawImage(QRectF(-78, -78, 156, 156), self.image)
        else:
            blade = QPainterPath()
            blade.moveTo(0, -14)
            blade.cubicTo(-6, -42, 19, -82, 52, -42)
            blade.cubicTo(26, -39, 27, -7, 0, -14)
            p.setBrush(QColor('#2c3b4e'))
            for _ in range(7):
                p.drawPath(blade)
                p.rotate(360/7)
            p.setBrush(QColor('#1b2837'))
            p.drawEllipse(center, 26, 26)
            p.setPen(QPen(QColor('#7191a3'), 2))
            p.drawEllipse(center, 14, 14)
        p.end()


class ZoneTask(QThread):
    def __init__(self, parent, zone=None, color=None):
        super().__init__(parent)
        self.zone, self.color = zone, color
        self.zones, self.error = [], ''

    def run(self):
        try:
            if self.zone is None:
                self.zones = rgb_zone.list_zones()
            else:
                rgb_zone.apply(self.zone, self.color)
        except RuntimeError as exc:
            self.error = str(exc) or '請確認本機 OpenRGB SDK 伺服器已啟動。'
        except Exception:
            self.error = '無法操作燈區，請檢查 OpenRGB 連線與裝置，再重新讀取。'


class LightingDialog(QDialog):
    def __init__(self, parent, preview, saved=None):
        super().__init__(parent)
        self.setObjectName('rgb')
        self.setWindowTitle('圓映  ·  風扇 RGB')
        self.setStyleSheet(STYLE)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModal)
        self.worker = None
        self.saved = saved if saved is not None else {}
        self.signal_ok = lighting.signal_ready()
        self.zones = []
        self.zoned = False
        self.mode = 'solid'
        self.shade = self.saved.get('color', '#62E3CB')
        self.output = self.shade
        self.valid = True
        self.resize(698, 500)
        self.setMinimumWidth(655)
        page = QVBoxLayout(self)
        page.setContentsMargins(22, 18, 22, 18)
        page.setSpacing(14)
        self.sync = button('SignalRGB  ·  同步', lambda: self._source(False))
        self.single = button('OpenRGB  ·  分區', lambda: self._source(True))
        for b in (self.sync, self.single):
            b.setCheckable(True)
        self.hub = button('TUF 接線說明', self._hub_help)
        self.hub.setObjectName('text')
        page.addLayout(row(label('風扇 RGB', 'title'), self.hub, None, self.sync, self.single))
        self.body = QWidget()
        area = QHBoxLayout(self.body)
        area.setSpacing(20)
        area.setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.body, 1)
        box = QFrame()
        box.setObjectName('well')
        box.setFixedWidth(256)
        area.addWidget(box)
        left = QVBoxLayout(box)
        left.setSpacing(6)
        left.setContentsMargins(12, 10, 12, 14)
        image = lighting.snapshot(preview)
        colors = lighting.palette(image)
        if preview is None or preview.clip is None or preview.frame.isNull():
            image = type(image)()
        self.ring = Ring(image, self._choose)
        left.addStretch()
        left.addWidget(self.ring, 0, Qt.AlignCenter)
        self.preview_label = label('', 'good')
        left.addWidget(self.preview_label, 0, Qt.AlignCenter)
        left.addStretch()
        self.chips = []
        left.addWidget(label('素材取色  ·  也可點選畫面' if colors else '常用色彩'), 0, Qt.AlignCenter)
        swatches = row(None)
        for color in (colors + ['#62E3CB', '#729BFF', '#C488FF', '#FF817B', '#FFCC7B'])[:5]:
            b = button('', lambda checked=False, c=color: self._choose(c))
            b.setFixedSize(31, 28)
            b.setStyleSheet('QPushButton {padding:0; border-radius:8px; border:1px solid #536676;'
                            'background:'+color+';} QPushButton:hover,QPushButton:focus {border:2px solid white;}')
            b.setToolTip(color)
            b.setAccessibleName('套用顏色 ' + color)
            swatches.addWidget(b)
            self.chips.append(b)
        swatches.addStretch()
        left.addLayout(swatches)
        right = QVBoxLayout()
        right.setSpacing(10)
        area.addLayout(right, 1)
        self.sources = QStackedWidget()
        right.addWidget(self.sources)
        group = QWidget()
        self.sources.addWidget(group)
        top = QVBoxLayout(group)
        top.setContentsMargins(0, 0, 0, 0)
        self.detection = label('', 'head')
        self.detect = button('重新偵測', self._detect)
        self.devices = button('裝置設定 ↗', self._devices)
        self.devices.setToolTip('開啟 SignalRGB 的裝置頁，確認風扇所在的 ARGB 通道。')
        top.addLayout(row(self.detection, None, self.detect, self.devices))
        top.addWidget(label('會改變所有參與同步的裝置。使用集線器時，在「裝置設定」確認主機板的 5V ARGB 通道。', 'scope', True))
        top.addStretch()
        group = QWidget()
        self.sources.addWidget(group)
        top = QVBoxLayout(group)
        top.setContentsMargins(0, 0, 0, 0)
        self.zone = QComboBox()
        self.zone.setMinimumContentsLength(10)
        self.zone.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.zone.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.zone.setAccessibleName('指定風扇燈區')
        self.refresh = button('讀取燈區', self._scan)
        select = row(self.zone, self.refresh)
        select.setStretch(0, 1)
        top.addLayout(select)
        top.addWidget(label('先啟用本機 OpenRGB SDK 伺服器，請勿同時用其他程式控制同一顆燈控晶片。', 'scope', True))
        top.addStretch()
        self.sources.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        right.addSpacing(3)
        self.effect_hint = label('', 'good')
        right.addWidget(self.effect_hint)
        self.styles = {}
        effects = row()
        for key, text in (('solid', '恆亮'), ('breathe', '呼吸'), ('rainbow', '彩虹'), ('off', '熄燈')):
            b = button(text, lambda checked=False, k=key: self._mode(k))
            self.styles[key] = b
            b.setCheckable(True)
            effects.addWidget(b)
        right.addLayout(effects)
        self.code = QLineEdit(self.shade)
        self.code.setAccessibleName('六位 RGB 色碼')
        self.code.setMaxLength(32)
        self.code.setPlaceholderText('#62E3CB')
        self.pick = button('選擇顏色…', self._pick)
        right.addLayout(row(label('燈色'), self.code, self.pick))
        self.level = self._slider(right, '色彩亮度', self.saved.get('level', 100), '%')
        self.speed = self._slider(right, '呼吸速度', self.saved.get('speed', 50), '')
        right.addStretch()
        right.addWidget(label('燈環僅供預覽。調色不會投放素材或調整風扇轉速。', 'caption', True))
        self.notice = label('', 'caption', True)
        self.notice.setMinimumHeight(42)
        self.notice.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.close_button = button('關閉', self.reject)
        self.apply = button('', self._apply)
        self.apply.setObjectName('action')
        self.apply.setMinimumWidth(128)
        footer = row(self.notice, self.close_button, self.apply)
        footer.setStretch(0, 1)
        page.addLayout(footer)
        self.code.textChanged.connect(self._update)
        self.level.valueChanged.connect(self._update)
        self.speed.valueChanged.connect(self._update)
        self.zone.currentIndexChanged.connect(self._update)
        self._source(self.saved.get('zoned', False))
        if not self.zoned:
            self._mode(self.saved.get('mode', 'solid'))

    def _slider(self, box, title, value, suffix):
        widget = QSlider(Qt.Horizontal)
        widget.setAccessibleName(title)
        widget.setRange(1, 100)
        widget.setValue(value)
        amount = label(str(value) + suffix)
        amount.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        amount.setFixedWidth(46)
        widget.valueChanged.connect(lambda v: amount.setText(str(v) + suffix))
        name = label(title)
        name.setFixedWidth(62)
        box.addLayout(row(name, widget, amount))
        return widget

    def _source(self, zoned):
        self.zoned = zoned
        self.sources.setCurrentIndex(int(zoned))
        self.sync.setChecked(not zoned)
        self.single.setChecked(zoned)
        self.styles['breathe'].setEnabled(not zoned)
        self.styles['rainbow'].setEnabled(not zoned)
        self.effect_hint.setText('單區燈色  ·  需 Direct 模式' if zoned else '同步燈效')
        self.apply.setText('套用至燈區' if zoned else '套用同步燈效')
        self._mode(self.mode if self.styles[self.mode].isEnabled() else 'solid')

    def _mode(self, key):
        self.mode = key
        for name, b in self.styles.items():
            b.setChecked(name == key)
        editable = key in ('solid', 'breathe')
        for widget in (self.code, self.level, self.pick):
            widget.setEnabled(editable)
        self.speed.setEnabled(key == 'breathe')
        self._update()

    def _notify(self, text, kind='caption'):
        self.notice.setText(text)
        self.notice.setToolTip(text)
        self.notice.setObjectName(kind)
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)

    def _target(self):
        index = self.zone.currentIndex()
        return self.zones[index] if 0 <= index < len(self.zones) else None

    def _update(self, *_):
        raw = self.code.text().strip()
        if not raw.startswith('#'):
            raw = '#' + raw
        try:
            self.shade = lighting.scaled_color(raw, 100)
            self.output = lighting.scaled_color(raw, self.level.value())
            self.valid = True
        except ValueError:
            self.valid = self.mode in ('rainbow', 'off')
        display = {'rainbow':'彩虹', 'off':'熄燈'}.get(self.mode, self.output if self.valid else '色碼未完成')
        self.preview_label.setText('燈環預覽   ·   ' + display)
        self.ring.set_style(self.mode, '#000000' if self.mode == 'off' else self.output, self.speed.value())
        self.detection.setText('已偵測 SignalRGB' if self.signal_ok else '未偵測到')
        self.devices.setEnabled(self.signal_ok)
        target = self._target()
        self.zone.setToolTip('<qt>'+escape(target.title)+'</qt>' if target else '')
        self.zone.setPlaceholderText('選擇風扇所在燈區' if self.zones else '尚未讀取燈區')
        ready = (target is not None and not target.reason) if self.zoned else self.signal_ok
        self.apply.setEnabled(bool(self.valid and ready and not self.worker))
        if self.worker:
            return
        if not self.valid:
            self._notify('請輸入六位色碼，例如 #62E3CB。', 'bad')
        elif self.zoned:
            if target is None:
                self._notify('請先讀取並選擇風扇所在的燈區。共用分接線的風扇會一起變色。')
            else:
                self._notify(target.reason or '僅送出所選燈區的靜態燈色。', 'bad' if target.reason else 'caption')
        elif self.signal_ok:
            self._notify('按下套用並確認後，會開啟 SignalRGB 並取代目前同步燈效。')
        else:
            self._notify('找不到 SignalRGB 的啟動連結。仍可預覽或切換到 OpenRGB。', 'bad')

    def _choose(self, color):
        self.code.setText(color.upper())
        if self.mode not in ('solid', 'breathe'):
            self._mode('solid')

    def _pick(self):
        color = QColorDialog.getColor(QColor(self.shade), self, '選擇燈色')
        if color.isValid():
            self._choose(color.name())

    def _detect(self):
        self.signal_ok = lighting.signal_ready()
        self._update()

    def _hub_help(self):
        info = QDialog(self)
        info.setWindowTitle('TUF 控制器與集線器')
        info.setObjectName('rgb')
        info.setFixedWidth(474)
        layout = QVBoxLayout(info)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        layout.addWidget(label('讓整組風扇跟著主機板變色', 'head'))
        layout.addWidget(label('主機板 5V ARGB   →   TUF 控制器   →   風扇組', 'good'))
        layout.addWidget(label('1. 先確認控制器的同步線已接至主機板 5V 三針 ARGB。只有電源或 PWM 轉速線無法接收燈效。', 'caption', True))
        layout.addWidget(label('如需調整接線，先關機並切斷電源。5V ARGB 不可接到 12V 四針 RGB。', 'scope', True))
        layout.addWidget(label('2. 若是 TF120 三入組附的四鍵控制盒，可長按 MODE 三秒切換主機板同步。其他型號請依該款手冊操作。', 'caption', True))
        layout.addWidget(label('3. 在 SignalRGB 裝置頁選主機板，確認集線器所在的 ARGB 接頭。可用 Pulse Device 辨識通道，再回來套用燈色。', 'caption', True))
        layout.addWidget(label('共用同一條同步訊號的風扇會一起變色。OpenRGB 分區只適用於可獨立定址的燈區。', 'good', True))
        layout.addWidget(button('知道了', info.accept), 0, Qt.AlignRight)
        info.exec()

    def _devices(self):
        try:
            lighting.send_signal('devices')
            self._notify('已請 Windows 開啟 SignalRGB 裝置設定。')
        except RuntimeError as error:
            self._notify(str(error), 'bad')

    def _scan(self):
        if self.worker or not self.zoned:
            return
        self.zones = []
        self.zone.clear()
        self._start(ZoneTask(self))

    def _start(self, worker):
        self.worker = worker
        for w in (self.body, self.single, self.sync, self.close_button, self.apply):
            w.setEnabled(False)
        self._notify('正在讀取本機燈區…' if worker.zone is None else '正在核對目標並傳送燈色…')
        worker.finished.connect(self._finished)
        worker.start()

    def _finished(self):
        worker = self.worker
        self.worker = None
        for w in (self.body, self.single, self.sync, self.close_button):
            w.setEnabled(True)
        worker.deleteLater()
        if worker.error:
            self.zones = []
            self.zone.clear()
            self._update()
            self._notify(worker.error, 'bad')
        elif worker.zone is None:
            self.zones = worker.zones
            self.zone.addItems([zone.title for zone in self.zones])
            self.zone.setCurrentIndex(-1)
            self._update()
            if not self.zones:
                self._notify('OpenRGB 沒有回報可選燈區，請檢查裝置和 LED 數量。', 'bad')
        else:
            self._remember()
            self._update()
            self._notify('已向 OpenRGB 送出燈區指令。請確認實際燈色。', 'good')

    def _remember(self):
        self.saved.update(color=self.shade, level=self.level.value(), speed=self.speed.value(),
                          mode=self.mode, zoned=self.zoned)

    def _confirm(self, text):
        dialog = QMessageBox(QMessageBox.Question, '確認燈效範圍', '', parent=self)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText(text)
        apply = dialog.addButton('套用燈效', QMessageBox.AcceptRole)
        cancel = dialog.addButton('取消', QMessageBox.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        return dialog.clickedButton() == apply

    def _apply(self):
        if not self.apply.isEnabled() or self.worker:
            return
        color = '#000000' if self.mode == 'off' else self.output
        text = self.styles[self.mode].text()
        if self.mode in ('solid', 'breathe'):
            text += '  ' + color
        if self.zoned:
            zone = self._target()
            if zone and not zone.reason and self._confirm(f'{zone.title}\n\n套用「{text}」？同一燈區或分接線上的燈會一起變色。'):
                self._start(ZoneTask(self, zone, color))
        elif self._confirm(f'啟動 SignalRGB 並套用「{text}」？\n\n所有同步裝置都可能變色，包括風扇、鍵盤與記憶體。請先退出其他燈控程式。'):
            try:
                lighting.send_signal(self.mode, color, self.speed.value())
            except RuntimeError as error:
                self._notify(str(error), 'bad')
                return
            self._remember()
            self._notify('已請 Windows 交給 SignalRGB。請確認實際燈色。', 'good')

    def reject(self):
        if self.worker is None:
            super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
        else:
            super().closeEvent(event)
