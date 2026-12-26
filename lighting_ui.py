"""Explicit lighting controls. Opening this dialog never starts a device session."""
from html import escape
from time import monotonic

from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, QThread
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy,
                               QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

import ambient_media
import light_engine
import light_identity
import light_profiles
import light_styles
from light_editor import StyleDialog
import lighting
import panel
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
QLineEdit, QComboBox, QSpinBox {font:600 14px "Segoe UI"; padding:6px 9px;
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
        self.colors = light_styles.DEFAULT_COLORS
        self.brightness = 100
        self.floor = 6
        self.mode, self.color, self.speed = 'solid', '#62E3CB', 50
        self.clock = QTimer(self)
        self.clock.setInterval(50)
        self.clock.timeout.connect(self._tick)

    def _tick(self):
        self.phase = (self.phase + .004 + self.speed*.00025) % 1
        self.update()

    def set_style(self, mode, color, speed):
        self.mode, self.color, self.speed = mode, color, speed
        if mode in ('rainbow', 'breathe', 'gradient') and self.isVisible():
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
            base = QColor(light_styles.breath(self.color, self.phase, self.floor))
        elif self.mode == 'gradient':
            base = QColor(lighting.scaled_color(light_styles.gradient(self.colors, self.phase), self.brightness))
        glow = QRadialGradient(center, 108)
        glow.setColorAt(.64, QColor('#101722'))
        shade = base if self.mode != 'rainbow' else QColor('#6c89ce')
        glow.setColorAt(.84, shade.darker(220))
        glow.setColorAt(1, QColor('#00101722'))
        p.setBrush(glow)
        p.drawEllipse(center, 108, 108)
        p.setBrush(Qt.NoBrush)
        for i in range(48):
            c = QColor.fromHsvF((i/48+self.phase) % 1, .8, self.brightness/100) if self.mode == 'rainbow' else base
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
    def __init__(self, parent, preview, saved=None, controller=None):
        super().__init__(parent)
        self.setObjectName('rgb')
        self.setWindowTitle('圓映  ·  風扇 RGB')
        self.setStyleSheet(STYLE)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModal)
        self.worker = None
        self.engine = controller or light_engine.Controller(parent)
        self.preview = preview
        self.targets = []
        self.sensors = []
        self.backend = 'windows'
        self.saved = saved if saved is not None else {}
        self.preferences = light_profiles.clean(self.saved.get('look', {}))
        self.ambient = light_identity.ambient_supported()
        self.allow_background = dict(self.saved.get('background', {}))
        self.signal_ok = lighting.signal_ready()
        self.zones = []
        self.zoned = False
        self.mode = 'solid'
        self.shade = self.saved.get('color', '#62E3CB')
        self.output = self.shade
        self.valid = True
        self.resize(804, 568)
        self.setMinimumWidth(746)
        page = QVBoxLayout(self)
        page.setContentsMargins(22, 18, 22, 18)
        page.setSpacing(14)
        self.windows = button('Windows 原生', lambda: self._source('windows'))
        self.aura = button('ASUS Aura', lambda: self._source('aura'))
        self.sync = button('SignalRGB', lambda: self._source('signal'))
        self.single = button('OpenRGB', lambda: self._source('zone'))
        self.routes = {'windows':self.windows, 'aura':self.aura, 'signal':self.sync, 'zone':self.single}
        for b in self.routes.values():
            b.setCheckable(True)
        self.hub = button('TUF 接線說明', self._hub_help)
        self.hub.setObjectName('text')
        page.addLayout(row(label('風扇 RGB', 'title'), self.hub, None, *self.routes.values()))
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
        self.personalize = button('個人化與設定檔…', self._customize)
        self.personalize.setToolTip('三色漸變、溫度色階、呼吸下限、追色飽和度與定時停止')
        left.addWidget(self.personalize)
        self.editor = QWidget()
        right = QVBoxLayout(self.editor)
        right.setContentsMargins(0,0,0,0)
        right.setSpacing(7)
        area.addWidget(self.editor, 1)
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
        group = QWidget()
        self.sources.addWidget(group)
        top = QVBoxLayout(group)
        top.setContentsMargins(0, 0, 0, 0)
        self.target = self._combo('燈控裝置', '先讀取，再選擇裝置')
        self.scan = button('讀取裝置', lambda: self._discover(self.backend))
        line = row(self.target, self.scan)
        line.setStretch(0, 1)
        top.addLayout(line)
        self.scope = label('', 'scope', True)
        top.addWidget(self.scope)
        top.addStretch()
        self.sources.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.effect_hint = label('', 'good')
        self.background = QPushButton('背景連動')
        self.background.setAutoDefault(False)
        self.background.setCheckable(True)
        self.background.setCursor(Qt.PointingHandCursor)
        self.background.setStyleSheet('font-size:13px; padding:4px 10px;')
        self.background.toggled.connect(self._background_changed)
        right.addLayout(row(self.effect_hint, None, self.background))
        self.styles = {}
        effects = row()
        for key, text in (('solid', '恆亮'), ('breathe', '呼吸'), ('rainbow', '彩虹'), ('off', '熄燈')):
            b = button(text, lambda checked=False, k=key: self._mode(k))
            self.styles[key] = b
            b.setCheckable(True)
            effects.addWidget(b)
        right.addLayout(effects)
        self.follow = QWidget()
        links = row()
        links.setContentsMargins(0, 0, 0, 0)
        self.follow.setLayout(links)
        for key in ('gradient','media','temperature'):
            b = button(light_engine.MODES[key], lambda checked=False, k=key:self._mode(k))
            self.styles[key] = b
            b.setCheckable(True)
            links.addWidget(b)
        right.addWidget(self.follow)
        self.options = QStackedWidget()
        self.options.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum)
        right.addWidget(self.options)
        manual = QWidget()
        self.options.addWidget(manual)
        form = QVBoxLayout(manual)
        form.setContentsMargins(0,0,0,0)
        self.code = QLineEdit(self.shade)
        self.code.setAccessibleName('六位 RGB 色碼')
        self.code.setMaxLength(32)
        self.code.setPlaceholderText('#62E3CB')
        self.pick = button('選擇顏色…', self._pick)
        self.manual_color = QWidget()
        color_row = row(label('燈色'), self.code, self.pick)
        color_row.setContentsMargins(0,0,0,0)
        self.manual_color.setLayout(color_row)
        form.addWidget(self.manual_color)
        self.stripe = button('編輯三色漸變…', self._customize)
        form.addWidget(self.stripe)
        self.speed = self._slider(form, '變化速度', self.saved.get('speed', 50), '')
        media = QWidget()
        self.options.addWidget(media)
        form = QVBoxLayout(media)
        form.setContentsMargins(0,0,0,0)
        self.media_source = QComboBox()
        self.media_source.setAccessibleName('素材追色來源')
        self.media_source.addItem('跟隨面板投放  ·  切換成品時更新', True)
        self.media_source.addItem('目前編輯畫面  ·  使用當下構圖與片段', False)
        self.media_source.setCurrentIndex(0 if self.engine.picture is not None else 1)
        form.addWidget(self.media_source)
        form.addWidget(label('每秒取色 5 次，依本機時間估算影片位置。', 'caption', True))
        heat = QWidget()
        self.options.addWidget(heat)
        form = QVBoxLayout(heat)
        form.setContentsMargins(0,0,0,0)
        self.sensor = self._combo('溫度來源','請選擇 CPU 或 GPU')
        self.query = button('讀取感測器', lambda:self._discover('sensor'))
        line = row(self.sensor,self.query)
        line.setStretch(0,1)
        form.addLayout(line)
        self.low, self.high = QSpinBox(), QSpinBox()
        for edit, name, initial in ((self.low,'低溫',self.preferences['low']),
                                    (self.high,'高溫',self.preferences['high'])):
            edit.setRange(0, 150)
            edit.setSuffix(' °C')
            edit.setAccessibleName(name+'色階')
            edit.setValue(initial)
        gradient = QFrame()
        gradient.setMinimumWidth(46)
        gradient.setFixedHeight(9)
        self.gradient = gradient
        line = row(label('低溫'),self.low,gradient,label('高溫'),self.high)
        line.setStretch(2,1)
        form.addLayout(line)
        self.level = self._slider(right, '色彩亮度', self.saved.get('level', 100), '%')
        self.level.setMinimum(0)
        self.level.setValue(self.saved.get('level', 100))
        right.addStretch()
        self.summary = label('', 'caption', True)
        right.addWidget(self.summary)
        self.notice = label('', 'caption', True)
        self.notice.setMinimumHeight(42)
        self.notice.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.close_button = button('關閉', self.reject)
        self.apply = button('', self._apply)
        self.apply.setObjectName('action')
        self.apply.setMinimumWidth(128)
        self.trial = button('僅預覽', lambda:self._native_start(True))
        self.halt = button('停止連動', lambda:self.engine.stop())
        self.halt.setObjectName('action')
        self.to_tray = button('縮到系統匣', self._to_tray)
        footer = row(self.notice, self.close_button, self.trial, self.apply, self.to_tray, self.halt)
        footer.setStretch(0, 1)
        page.addLayout(footer)
        self.code.textChanged.connect(self._update)
        self.level.valueChanged.connect(self._update)
        self.speed.valueChanged.connect(self._update)
        self.zone.currentIndexChanged.connect(self._update)
        for field in (self.target,self.sensor,self.media_source):
            field.currentIndexChanged.connect(self._update)
        for field in (self.low,self.high):
            field.valueChanged.connect(self._update)
        self.engine.changed.connect(self._running)
        self.engine.updated.connect(self._live)
        self._palette()
        self._source(self.saved.get('backend', 'windows'))
        self._mode(self.saved.get('mode', 'solid'))
        self._running()

    @staticmethod
    def _combo(name, placeholder):
        box = QComboBox()
        box.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        box.setAccessibleName(name)
        box.setPlaceholderText(placeholder)
        return box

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

    def _background_changed(self):
        enabled = self.background.isChecked()
        if self.backend == 'aura' or self.ambient:
            self.allow_background[self.backend] = enabled
            self.background.setText('背景連動 · 開' if enabled else '背景連動 · 關')
        else:
            self.background.setText('背景連動 · 需註冊')
        name = 'Windows 動態光源' if self.backend == 'windows' else 'ASUS Aura'
        self.effect_hint.setText(name + ('  ·  可縮到系統匣' if enabled else '  ·  僅前景控制'))

    def _to_tray(self):
        if self.engine.active and self.engine.worker.program.background and getattr(self.parent(), 'tray', None):
            self.reject()
            self.parent().background()

    def _palette(self):
        cold, mid, hot = self.preferences['colors']
        stops = f'qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {cold},stop:0.5 {mid},stop:1 {hot})'
        self.gradient.setStyleSheet(f'border-radius:4px;background:{stops};')
        self.stripe.setStyleSheet(f'QPushButton {{background:{stops};border:1px solid #597485;}}')
        self.stripe.setText('')
        self.stripe.setAccessibleName('編輯三色漸變')
        self.stripe.setToolTip(f'編輯三色漸變  ·  {cold}  →  {mid}  →  {hot}')
        self.stripe.setFixedHeight(32)

    def _summary(self):
        pref = self.preferences
        timer = f" · {pref['timer']} 分後停止" if self.native and pref['timer'] else ''
        note = {'breathe': f"呼吸最低亮度 {pref['floor']}%",
                'media': f"追色飽和度 {pref['saturation']}%",
                'gradient': '點選色帶可改色，三色依序循環。',
                'temperature': '可在「個人化」調整低、中、高溫對應的燈色。'}
        default = '僅預覽不接管燈具。所有模式都不調整轉速。'
        self.summary.setText((note.get(self.mode,default) if self.native else '所有模式都不調整風扇轉速。') + timer)

    def _customize(self):
        if self.engine.active or self.worker or not self.native:
            return
        if not self.valid:
            self._notify('請先輸入完整的六位色碼。', 'bad')
            return
        options = dict(self.preferences, mode=self.mode, color=self.shade,
                       brightness=self.level.value(), speed=self.speed.value(),
                       low=self.low.value(), high=self.high.value())
        try:
            dialog = StyleDialog(self, options, panel.HOME/'light-profiles.json')
        except RuntimeError as exc:
            self._notify(str(exc), 'bad')
            return
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            pref = self.preferences = dialog.values
        finally:
            dialog.deleteLater()
        self._palette()
        self.code.setText(pref['color'])
        self.level.setValue(pref['brightness'])
        self.speed.setValue(pref['speed'])
        self.low.setValue(pref['low'])
        self.high.setValue(pref['high'])
        self._mode(pref['mode'])
        self._remember()

    def _source(self, backend):
        self.backend = backend
        self.native = backend in light_engine.BACKENDS
        self.zoned = backend == 'zone'
        self.targets = []
        self.target.clear()
        self.sources.setCurrentIndex(2 if self.native else int(self.zoned))
        for key, b in self.routes.items():
            b.setChecked(key == backend)
        self.follow.setVisible(self.native)
        self.personalize.setVisible(self.native)
        self.background.setVisible(self.native)
        supported = backend == 'aura' or (backend == 'windows' and self.ambient)
        self.background.setEnabled(supported)
        self.background.blockSignals(True)
        self.background.setChecked(supported and self.allow_background.get(backend, True))
        self.background.blockSignals(False)
        self.background.setToolTip('切換程式或縮到系統匣時保持連動。' if supported else
                                   'Windows 需要已註冊的背景版。詳見使用說明。')
        self.trial.setVisible(self.native and not self.engine.active)
        self.styles['breathe'].setEnabled(not self.zoned)
        self.styles['rainbow'].setEnabled(not self.zoned)
        if self.native:
            if backend == 'windows':
                self.scope.setText('套用整個燈具。請在 Windows「動態光源」確認背景控制優先順序。'
                                   if self.ambient else
                                   '單檔版僅限前景。背景連動需註冊 Windows 背景版，或另選 ASUS Aura。')
            else:
                self.scope.setText('需 ASUS Lighting Service。會接管所有 Aura 燈具，停止或失敗時可能全部恢復預設。')
            self._background_changed()
            self.apply.setText('啟用燈效')
        else:
            self.effect_hint.setText('單區燈色  ·  需 Direct 模式' if self.zoned else '同步燈效')
            self.apply.setText('套用至燈區' if self.zoned else '套用同步燈效')
            if self.mode in ('temperature','media','gradient'):
                self.mode = 'solid'
        self._mode('solid' if self.zoned and self.mode in ('breathe', 'rainbow') else self.mode)

    def _mode(self, key):
        self.mode = key
        for name, b in self.styles.items():
            b.setChecked(name == key)
        editable = key in ('solid', 'breathe')
        self.options.setCurrentIndex({'media':1, 'temperature':2}.get(key,0))
        for widget in (self.code, self.pick):
            widget.setEnabled(editable)
        self.level.setEnabled(editable or self.native and key != 'off')
        self.speed.setEnabled(key == 'breathe' or self.native and key in ('rainbow','gradient'))
        self.manual_color.setVisible(key != 'gradient')
        self.stripe.setVisible(key == 'gradient')
        self._summary()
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
        if self.engine.active:
            self._live()
            return
        raw = self.code.text().strip()
        if not raw.startswith('#'):
            raw = '#' + raw
        try:
            self.shade = lighting.scaled_color(raw, 100)
            self.output = lighting.scaled_color(raw, self.level.value())
            self.valid = True
        except ValueError:
            self.valid = self.mode not in ('solid', 'breathe')
        display = light_engine.MODES[self.mode] if self.mode not in ('solid', 'breathe') else (
            self.output if self.valid else '色碼未完成')
        self.preview_label.setText('燈環預覽   ·   ' + display)
        self.ring.brightness = self.level.value() if self.native else 100
        self.ring.floor = self.preferences['floor'] if self.native else 6
        self.ring.colors = tuple(self.preferences['colors'])
        self.ring.set_style(self.mode, '#000000' if self.mode == 'off' else self.output, self.speed.value())
        if self.native:
            self._native_ready()
            return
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

    def _native_ready(self):
        target = self.target.currentData()
        self.target.setToolTip('<qt>'+escape(target.title)+'</qt>' if target else '')
        problem = '' if self.valid else '請輸入六位色碼，例如 #62E3CB。'
        if self.mode == 'temperature':
            sensor = self.sensor.currentData()
            problem = sensor.reason if sensor else '請先讀取感測器並選擇溫度來源。'
            if self.low.value() >= self.high.value():
                problem = '低溫色階必須小於高溫色階。'
        if self.mode == 'media':
            if self.media_source.currentData():
                if self.engine.picture is None:
                    problem = '尚無可追色的投放成品。可切換至「目前編輯畫面」。'
            elif self.preview is None or self.preview.clip is None:
                problem = '請先在主畫面載入圖片、GIF 或影片。'
        can_preview = not self.worker and not problem
        self.trial.setEnabled(can_preview)
        self.apply.setEnabled(bool(can_preview and target and not target.reason))
        if not self.worker:
            if problem or (target and target.reason):
                self._notify(problem or target.reason, 'bad' if target or not self.valid else 'caption')
            elif not target:
                self._notify('讀取並選擇裝置後即可啟用。也能直接按「僅預覽」，不接管燈具。')
            else:
                self._notify('按啟用並確認後才會送色。可從這裡或系統匣停止連動。')

    def _discover(self, kind):
        if self.worker or self.engine.active:
            return
        field = self.sensor if kind == 'sensor' else self.target
        field.clear()
        self._start(light_engine.Discover(kind, self))

    def _native_start(self, preview=False):
        if self.worker or self.engine.active or not self.native:
            return
        if not (self.trial if preview else self.apply).isEnabled():
            return
        follow = self.mode == 'media' and bool(self.media_source.currentData())
        job = light_engine.Program('preview' if preview else self.backend,
                None if preview else self.target.currentData(), self.mode,
                self.shade, self.level.value(), self.speed.value(),
                self.sensor.currentData() if self.mode == 'temperature' else None,
                self.low.value(), self.high.value(), follow,
                colors=tuple(self.preferences['colors']), floor=self.preferences['floor'],
                saturation=self.preferences['saturation'], timer=self.preferences['timer'],
                background=not preview and self.background.isEnabled() and self.background.isChecked())
        if not preview:
            if not job.target or job.target.reason:
                return
            detail = light_engine.MODES[self.mode]
            if self.mode == 'media':
                detail += ' · ' + self.media_source.currentText()
            if self.mode == 'temperature' and job.sensor:
                detail += f' · {job.sensor.title}  {job.low}–{job.high} °C'
            if self.mode in ('solid','breathe'):
                detail += ' · ' + self.output
            message = f'{job.target.title}\n{detail}\n\n'
            if self.backend == 'windows':
                message += '將接管所選 Windows 燈具的所有燈珠，可能包含多組風扇。'
            else:
                message += ('ASUS Aura 會接管全部 Aura 裝置。只對唯一可辨識的主機板燈條送色。'
                            '即使找不到唯一燈條而中止，釋放時也可能讓所有 Aura 裝置恢復預設燈效。'
                            '\n請先儲存原效果並退出其他燈控程式。')
            message += '\n\n' + ('切換程式或縮到系統匣後仍會連動。' if job.background
                                  else '離開前景後會停止並交還控制權。')
            if job.timer:
                message += f' {job.timer} 分鐘後停止。'
            if not self._confirm(message):
                return
        picture = None
        if self.mode == 'media' and not follow:
            clip = self.preview.clip
            if clip is None:
                self._update()
                return
            seconds = max(0., getattr(self.parent(), '_position', 0.)-clip.start)
            picture = light_engine.Picture(ambient_media.Source.from_clip(clip, self.preview.view),
                                           monotonic()-seconds)
        self._remember()
        try:
            self.engine.start(job, picture)
        except RuntimeError as exc:
            self._notify(str(exc), 'bad')

    def _running(self):
        active = self.engine.active
        self.editor.setEnabled(not active)
        self.personalize.setEnabled(not active)
        self.to_tray.setVisible(bool(active and self.engine.worker.program.background
                                     and getattr(self.parent(), 'tray', None)))
        self.to_tray.setEnabled(active and not self.engine.worker.cancel.is_set())
        self.ring.setEnabled(not active)
        for b in (*self.routes.values(), *self.chips):
            b.setEnabled(not active)
        self.halt.setVisible(active)
        self.halt.setEnabled(active and not self.engine.worker.cancel.is_set())
        self.apply.setVisible(not active)
        self.trial.setVisible(not active and self.native)
        if active:
            self._live()
        else:
            if self.engine.error:
                self.target.clear()
            self._update()
            if self.engine.message:
                self._notify(self.engine.message, 'bad' if self.engine.error else 'caption')

    def _live(self):
        if self.engine.active:
            if self.engine.color:
                self.ring.set_style('solid', self.engine.color, 50)
                self.preview_label.setText((self.engine.detail+'  '+self.engine.color).strip())
            elif self.engine.worker.waiting:
                self.preview_label.setText('等待 Windows 交還燈控權')
            self._notify(self.engine.message,'scope' if self.engine.worker.waiting else 'good')

    def _choose(self, color):
        if self.engine.active:
            return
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
        layout.addWidget(label('3. Windows 11 可先到「個人化 → 動態光源」查看燈具，再回來按「讀取裝置」。主機板未提供 LampArray 時可改試 ASUS Aura。請一次只使用一套燈控。', 'caption', True))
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
        for w in (self.body, *self.routes.values(), self.close_button, self.apply, self.trial):
            w.setEnabled(False)
        if isinstance(worker, light_engine.Discover):
            self._notify('正在讀取感測器…' if worker.kind == 'sensor' else '正在讀取裝置，不會套用燈效…')
        else:
            self._notify('正在讀取本機燈區…' if worker.zone is None else '正在核對目標並傳送燈色…')
        worker.finished.connect(self._finished)
        worker.start()

    def _finished(self):
        worker = self.worker
        self.worker = None
        for w in (self.body, *self.routes.values(), self.close_button):
            w.setEnabled(True)
        worker.deleteLater()
        if isinstance(worker, light_engine.Discover):
            field = self.sensor if worker.kind == 'sensor' else self.target
            field.blockSignals(True)
            field.clear()
            for item in worker.targets:
                field.addItem(item.title, item)
            field.setCurrentIndex(-1)
            field.blockSignals(False)
            self._update()
            if worker.error:
                self._notify(worker.error, 'bad')
            elif not worker.targets:
                self._notify('未找到相容裝置。請檢查系統支援與設定。', 'bad')
            else:
                self._notify('請從清單選擇溫度來源。' if worker.kind == 'sensor'
                             else '請從清單選擇裝置。尚未接管燈控。','good')
            return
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
                          mode=self.mode, zoned=self.zoned, backend=self.backend)
        if self.native:
            self.saved.update(look=dict(self.preferences), background=dict(self.allow_background))
            if self.low.value() < self.high.value():
                self.saved['look'].update(low=self.low.value(), high=self.high.value())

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
        if not self.apply.isEnabled() or self.worker or self.engine.active:
            return
        if self.native:
            self._native_start()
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
            if self.engine.active and self.engine.worker.program.backend == 'preview':
                self.engine.stop()
            super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
        else:
            super().closeEvent(event)
