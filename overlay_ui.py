"""Small control panel for the immutable overlay displayed by Canvas."""
from html import escape
from PySide6.QtCore import Qt, QRectF, QSignalBlocker, Signal, QEvent
from PySide6.QtGui import (QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QSizePolicy, QSpinBox, QStyle,
                               QStyleOptionSpinBox, QVBoxLayout, QSlider, QWidget, QMenu, QToolTip)
import overlay
import presets


_LABELS = {'cpu': 'CPU', 'cpu_temp': 'CPU 溫度', 'ram': 'RAM', 'gpu': 'GPU',
           'gpu_temp': 'GPU 溫度', 'power': '功耗', 'vram': 'VRAM', 'time': '時間'}
_STYLE = """
QFrame#readings QPushButton {padding:4px 5px;font-size:13px;}
QFrame#readings QCheckBox {spacing:5px;font-size:13px;}
"""
_SPIN_STYLE = """
QSpinBox {background:#101b27;border:1px solid #3b5266;padding:4px;
          border-radius:6px;selection-background-color:#316d72;}
QSpinBox:focus {border-color:#61d6c2;}
QSpinBox::up-button, QSpinBox::down-button {
    width:18px;border:none;border-radius:4px;background:#273a4b;}
QSpinBox::up-arrow, QSpinBox::down-arrow {image:none;width:0;height:0;}
"""


def _button(text, action):
    widget = QPushButton(text)
    widget.setCursor(Qt.PointingHandCursor)
    widget.setAutoDefault(False)
    widget.clicked.connect(action)
    return widget


def _swatch(color):
    icon = QPixmap(32, 32)
    icon.fill(Qt.transparent)
    with QPainter(icon) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#9fb4c4'), 2))
        p.setBrush(QColor(color) if color != 'none' else Qt.NoBrush)
        p.drawRoundedRect(2, 2, 28, 28, 7, 7)
        if color == 'none':
            p.drawLine(5, 27, 27, 5)
    return QIcon(icon)


class CheckBox(QCheckBox):
    """Use a visible check mark even with the dark Fusion palette."""
    missing = False

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            y = self.height()/2
            outline = '#e8ffff' if self.hasFocus() or self.underMouse() else '#94b8cc'
            highlight = '#f3ca8c' if self.missing else '#64dfc8'
            p.setPen(QPen(QColor(highlight if self.isChecked() else outline), 1.2))
            p.setBrush(QColor(highlight if self.isChecked() else '#12212f'))
            p.drawRoundedRect(QRectF(1, y-7, 14, 14), 3, 3)
            if self.isChecked():
                path = QPainterPath()
                path.moveTo(4.5, y)
                path.lineTo(7, y+2.5)
                path.lineTo(11.5, y-2.5)
                p.setPen(QPen(QColor('#102c30'), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(path)
            p.setPen(QColor(highlight if self.missing or self.hasFocus() else '#e1eef7'))
            p.drawText(self.rect().adjusted(21, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self.text())


class StepBox(QSpinBox):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(_SPIN_STYLE)

    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        with QPainter(self) as p:
            p.setPen(QPen(QColor('#effffc'), 1.8))
            for part, direction in ((QStyle.SC_SpinBoxUp, -1), (QStyle.SC_SpinBoxDown, 1)):
                c = self.style().subControlRect(QStyle.CC_SpinBox, option, part, self).center()
                p.drawLine(c.x()-3, c.y()-direction, c.x(), c.y()+2*direction)
                p.drawLine(c.x(), c.y()+2*direction, c.x()+3, c.y()-direction)


class OverlayEditor(QFrame):
    changed = Signal()

    def __init__(self, canvas, selector, title, live):
        super().__init__()
        self.setObjectName('readings')
        self.setStyleSheet(_STYLE)
        self.canvas = canvas
        self._applied = canvas.layer
        self._undo = []
        self._redo = []
        self._backgrounds = {}
        self.picker = None
        self.preset_path = None
        self.preset_dialog = None
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(10, 8, 10, 8)
        heading = QHBoxLayout()
        self.media = QLabel()
        self.media.setTextFormat(Qt.PlainText)
        self.media.setObjectName('supplement')
        self.media.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._title = title or '請先在主畫面加入素材'
        self.media.setToolTip(escape(self._title))
        self.media.setText(self._title)
        heading.addWidget(self.media, 1)
        self.templates = _button('範本', self._presets)
        self.templates.setToolTip('套用內建排版，或儲存自己的數值位置和背景大小。')
        heading.addWidget(self.templates)
        self.undo = _button('復原', lambda: self._restore(self._undo, self._redo))
        self.redo = _button('重做', lambda: self._restore(self._redo, self._undo))
        for button, keys in ((self.undo, 'Ctrl+Z'), (self.redo, 'Ctrl+Y')):
            button.setEnabled(False)
            button.setToolTip(f'{button.text()}疊圖調整　{keys}')
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.WindowShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(button.click)
            heading.addWidget(button)
        self.reset = _button('重設', self._reset)
        self.reset.setToolTip('還原全部數值與背景大小、位置。')
        heading.addWidget(self.reset)
        layout.addLayout(heading)
        self.checks = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(6)
        self.selector = selector
        selector.setPlaceholderText('選取數值')
        selector.setAccessibleName('編輯數值')
        selector.setToolTip('選取要調整字級和配色的數值，也可以直接點選預覽。')
        for n, key in enumerate(('cpu', 'cpu_temp', 'gpu', 'gpu_temp', 'ram', 'vram', 'power', 'time')):
            check = CheckBox(_LABELS[key])
            check.setCursor(Qt.PointingHandCursor)
            check.setToolTip('顯示' + overlay.LABELS[key])
            check.toggled.connect(lambda on, k=key: self._update(k, enabled=on))
            self.checks[key] = check
            grid.addWidget(check, n//4, n%4)
            selector.addItem(_LABELS[key], key)
        layout.addLayout(grid)
        style = QHBoxLayout()
        style.setSpacing(5)
        selector.currentIndexChanged.connect(self._choose)
        style.addWidget(selector, 1)
        self.font_size = StepBox()
        self.font_size.setAccessibleName('字級')
        self.font_size.setToolTip('設定投放字級，也能在圓形預覽拉動元件的邊緣或角落。')
        self.font_size.setRange(18, 48)
        self.font_size.setFixedWidth(73)
        self.font_size.setSuffix(' px')
        self.font_size.setKeyboardTracking(False)
        self.font_size.valueChanged.connect(lambda n: self._update(selector.currentData(), size=n))
        style.addWidget(self.font_size)
        self.color = _button('字色', lambda: self._pick('color'))
        self.background = _button('底色', lambda: self._pick('bg'))
        self.transparent = CheckBox('透明')
        self.transparent.setMinimumWidth(52)
        self.transparent.setToolTip('隱藏選取數值的半透明底色。')
        self.transparent.toggled.connect(self._toggle_background)
        for widget in (self.color, self.background, self.transparent):
            style.addWidget(widget)
        layout.addLayout(style)
        self.snap = CheckBox('吸附')
        self.snap.setToolTip('拖近其他數值時，吸附在外側並對齊。按住 Alt 自由移動。')
        self.snap.setChecked(canvas.snapping)
        self.snap.toggled.connect(canvas.set_snapping)
        self.arrange = _button('排列', lambda: None)
        self.arrange.setToolTip('從空白處拖曳框選，或 Ctrl 加點選。選兩項可對齊，三項可均分間距。')
        menu = QMenu(self.arrange)
        menu.setStyleSheet('QMenu{background:#1b2936;color:#edf6ff;padding:4px;border:1px solid #41556b;}'
                           'QMenu::item{padding:6px 18px;}QMenu::item:selected{background:#235850;}'
                           'QMenu::item:disabled{color:#798897;}QMenu::separator{height:1px;background:#374b60;}')
        menu.addAction('全選顯示中的元件',self._all)
        self.alignment = {}
        for mode, text in (('left','靠左'),('hcenter','水平置中'),('right','靠右'),
                           ('top','置頂'),('vcenter','垂直置中'),('bottom','置底'),
                           ('space_x','水平等距'),('space_y','垂直等距')):
            if mode in ('left','top','space_x'):menu.addSeparator()
            self.alignment[mode]=menu.addAction(text,lambda checked=False,m=mode:self._align(m))
        self.arrange.setMenu(menu)
        self.arrange.setMinimumWidth(57)
        self.arrange.setStyleSheet('QPushButton {padding-right:16px;}')
        self.help = QLabel('拖曳框選或 Ctrl 多選')
        self.help.setToolTip('拉邊角縮放，按 Alt 暫停吸附。選取多個元件後可整組移動，或用「排列」對齊。')
        self.help.setObjectName('hint')
        help_line = QHBoxLayout()
        help_line.setSpacing(9)
        help_line.addWidget(self.snap)
        help_line.addWidget(self.arrange)
        help_line.addWidget(self.help, 1)
        help_line.addWidget(live)
        layout.addLayout(help_line)
        self.scale_bar = QWidget()
        tools = QVBoxLayout(self.scale_bar)
        tools.setContentsMargins(0,0,0,0)
        tools.setSpacing(4)
        bar = QHBoxLayout()
        tools.addLayout(bar)
        bar.setContentsMargins(3,0,3,0)
        bar.setSpacing(8)
        bar.addWidget(QLabel('背景大小'))
        self.scale = QSlider(Qt.Horizontal)
        self.scale.setAccessibleName('背景大小')
        self.scale.setRange(25,100)
        self.scale.setPageStep(5)
        self.scale.setValue(canvas.layer.scale)
        self.scale.setStyleSheet("""
            QSlider::groove:horizontal {height:5px;background:#364b5c;border-radius:2px;}
            QSlider::sub-page:horizontal {background:#62d6c4;border-radius:2px;}
            QSlider::handle:horizontal {background:#9bf4df;width:14px;margin:-5px 0;border-radius:7px;}
            QSlider::handle:horizontal:hover {background:#edfffc;}
        """)
        bar.addWidget(self.scale,1)
        self.scale_value = StepBox()
        self.scale_value.setAccessibleName('背景百分比')
        self.scale_value.setRange(25,100)
        self.scale_value.setSuffix('%')
        self.scale_value.setFixedWidth(75)
        self.scale_value.setKeyboardTracking(False)
        self.scale_value.setValue(canvas.layer.scale)
        bar.addWidget(self.scale_value)
        pan = QHBoxLayout()
        pan.setSpacing(5)
        self.move_bg = _button('移動背景',lambda:None)
        self.move_bg.setCheckable(True)
        self.move_bg.toggled.connect(self._pan_mode)
        self.center_bg = _button('置中',self._center)
        self.offset = QLabel()
        self.offset.setObjectName('hint')
        self.offset.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        pan.addWidget(self.move_bg)
        pan.addWidget(self.center_bg)
        pan.addWidget(self.offset,1)
        tools.addLayout(pan)
        self.scale_bar.setToolTip('先縮小背景，再按「移動背景」拖動素材。空白補黑，數值維持原位。')
        self.scale.valueChanged.connect(self._scale)
        self.scale.installEventFilter(self)
        self.scale_value.valueChanged.connect(self.scale.setValue)
        self.scale.sliderReleased.connect(self._record)
        canvas.selectedChanged.connect(self._selected)
        canvas.sizePreview.connect(self._preview_size)
        canvas.selectionChanged.connect(self._selection)
        canvas.backgroundPreview.connect(self._offset)
        canvas.changed.connect(self._record)
        self._select_first()
        self._sync_scale()
        self._selection()

    @property
    def committed(self):
        return self._applied

    def _presets(self):
        if not self.preset_path:return
        dlg=self.preset_dialog=presets.PresetDialog(self,self.preset_path,self._applied)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.finished.connect(self._preset_finished)
        dlg.open()

    def _preset_finished(self,result):
        chosen=self.preset_dialog.chosen
        self.preset_dialog=None
        if not result or chosen is None:return
        self.move_bg.setChecked(False)
        self.canvas.set_layer(chosen)
        self._backgrounds.clear()
        self._select_first()
        self._record()

    def _all(self):
        self.move_bg.setChecked(False)
        self.canvas.select_many([i.key for i in self.canvas.layer.items if i.enabled])
        self.canvas.setFocus()

    def _align(self,mode):
        if not self.canvas.align(mode):
            QToolTip.showText(self.arrange.mapToGlobal(self.arrange.rect().bottomLeft()),
                              '位置未變。請確認空間足夠，或按住 Alt 自由調整。',self.arrange)
        self.canvas.setFocus()

    def _selection(self):
        n=len(self.canvas.selection)
        self.arrange.setEnabled(not self.move_bg.isChecked())
        for mode, action in self.alignment.items():
            action.setEnabled(n>=(3 if mode.startswith('space') else 2))
        self.help.setText('拖動背景中' if self.move_bg.isChecked() else
                          f'已選 {n} 項，可整組移動' if n>1 else '拖曳框選或 Ctrl 多選')

    def _pan_mode(self,on):
        self.canvas.set_background_mode(on)
        self.move_bg.setText('完成移動' if on else '移動背景')
        self._selection()
        self.canvas.setFocus()

    def _offset(self,x,y):
        self.offset.setText(f'X {x:+d}   Y {y:+d}' if self.scale.value()<100 else '縮小後可移動')
        self.center_bg.setEnabled(bool(x or y))

    def _center(self):
        self.canvas.set_layer(self.canvas.layer.pan(0,0))
        self._record()

    def _sync_scale(self):
        for control in (self.scale, self.scale_value):
            with QSignalBlocker(control):
                control.setValue(self._applied.scale)
        if self._applied.scale==100:self.move_bg.setChecked(False)
        self.move_bg.setEnabled(self._applied.scale<100)
        self._offset(self._applied.bx,self._applied.by)

    def cancel_scale(self):
        if not self.scale.isSliderDown():return False
        with QSignalBlocker(self.scale):
            self.scale.setSliderDown(False)
        self.canvas.set_layer(self._applied)
        self._sync_scale()
        return True

    def eventFilter(self,obj,event):
        if obj is self.scale and self.scale.isSliderDown():
            if event.type()==QEvent.KeyPress and event.key()==Qt.Key_Escape:
                self.cancel_scale()
                event.accept()
                return True
            if event.type() in (QEvent.Hide,QEvent.WindowDeactivate):
                self.cancel_scale()
        return super().eventFilter(obj,event)

    def mark_missing(self, keys):
        for key, check in self.checks.items():
            check.missing = key in keys
            name = overlay.LABELS[key]
            check.setToolTip(f'{name}缺少讀值，請取消勾選或關閉「只傳數值」。'
                             if check.missing else '顯示' + name)
            check.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.media.setText(self.media.fontMetrics().elidedText(self._title, Qt.ElideMiddle, self.media.width()))

    def _select_first(self):
        item = next((i for i in self.canvas.layer.items if i.enabled), self.canvas.layer.items[0])
        self.canvas.select(item.key)
        self._selected(item.key)

    def _preview_size(self, size):
        with QSignalBlocker(self.font_size):
            self.font_size.setValue(size)

    def _selected(self, key):
        for control in (self.font_size, self.color, self.background, self.transparent):
            control.setEnabled(bool(key))
        if not key:
            with QSignalBlocker(self.selector):
                self.selector.setCurrentIndex(-1)
            return
        item = self.canvas.layer.get(key)
        for k, check in self.checks.items():
            with QSignalBlocker(check):
                check.setChecked(self.canvas.layer.get(k).enabled)
        with QSignalBlocker(self.selector):
            self.selector.setCurrentIndex(self.selector.findData(key))
        self._preview_size(item.size)
        with QSignalBlocker(self.transparent):
            self.transparent.setChecked(item.bg == 'none')
        if item.bg != 'none':
            self._backgrounds[key] = item.bg
        self.color.setIcon(_swatch(item.color))
        self.background.setIcon(_swatch(item.bg))
        self.color.setToolTip(f'文字顏色　{item.color}')
        self.background.setToolTip('設定半透明底色')

    def _choose(self):
        self.move_bg.setChecked(False)
        self.canvas.select(self.selector.currentData())
        if self.canvas.isVisible():
            self.canvas.setFocus()

    def _update(self, key, **changes):
        self.move_bg.setChecked(False)
        self.canvas.select(key)
        if 'size' in changes:
            self.canvas.set_layer(self.canvas.resize_selected(changes['size']))
            if self.canvas.layer.get(key).size!=changes['size']:
                QToolTip.showText(self.font_size.mapToGlobal(self.font_size.rect().bottomLeft()),
                                  '已達相鄰元件邊界，請先移開或關閉吸附。',self.font_size)
        else:self.canvas.set_layer(self.canvas.layer.update(key, **changes))
        self._selected(key)
        self._record()

    def _scale(self, value):
        with QSignalBlocker(self.scale_value):
            self.scale_value.setValue(value)
        before=self._applied
        updated=before.pan(before.bx,before.by,scale=value)
        self.canvas.set_layer(updated)
        self._offset(updated.bx,updated.by)
        if not self.scale.isSliderDown():
            self._record()

    def _record(self):
        # Canvas commits one edit at mouse release, independent of frame updates.
        if self._applied == self.canvas.layer:
            return
        self._undo.append((self._applied, self.canvas.selection))
        del self._undo[:-100]
        self._redo.clear()
        self._commit()

    def _restore(self, source, destination):
        if not source:
            return
        destination.append((self._applied, self.canvas.selection))
        layer, selected = source.pop()
        self.canvas.set_layer(layer)
        if selected:
            if len(selected)>1:self.canvas.select_many(selected)
            else:self.canvas.select(selected[0])
            self._selected(self.canvas.selected)
        else:
            self._select_first()
        self._commit()

    def _commit(self):
        self._applied = self.canvas.layer
        self._sync_scale()
        self.undo.setEnabled(bool(self._undo))
        self.redo.setEnabled(bool(self._redo))
        self.changed.emit()

    def _toggle_background(self, transparent):
        key = self.selector.currentData()
        self._update(key, bg='none' if transparent else self._backgrounds.get(key, '#08121e'))

    def _pick(self, field):
        key = self.selector.currentData()
        item = self.canvas.layer.get(key)
        initial = item.color if field == 'color' else self._backgrounds.get(key, '#08121e')
        picker = self.picker = QColorDialog(QColor(initial), self)
        picker.setAttribute(Qt.WA_DeleteOnClose)
        picker.setWindowTitle(_LABELS[key] + (' 字色' if field == 'color' else ' 底色'))
        picker.colorSelected.connect(lambda color: self._update(key, **{field: color.name()}))
        picker.finished.connect(self._closed)
        picker.open()

    def _closed(self):
        self.picker = None

    def _reset(self):
        self.move_bg.setChecked(False)
        self.canvas.set_layer(overlay.defaults())
        self._backgrounds.clear()
        self._select_first()
        self._record()
