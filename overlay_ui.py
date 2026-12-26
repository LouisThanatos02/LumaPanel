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


def _swatch(color, mixed=False):
    icon = QPixmap(32, 32)
    icon.fill(Qt.transparent)
    with QPainter(icon) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#9fb4c4'), 2))
        p.setBrush(QColor(color) if not mixed and color != 'none' else Qt.NoBrush)
        p.drawRoundedRect(2, 2, 28, 28, 7, 7)
        if mixed:
            p.setPen(QPen(QColor('#dce4ef'), 3, Qt.SolidLine, Qt.RoundCap))
            for x in (9, 16, 23):
                p.drawPoint(x, 16)
        elif color == 'none':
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
            if self.checkState() == Qt.PartiallyChecked:
                p.setPen(QPen(QColor('#102c30'), 2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(5, int(y), 11, int(y))
            elif self.isChecked():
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


class _FontBox(StepBox):
    """Mixed sizes use a display-only sentinel, never a layer value."""
    def display(self, size, mixed=False):
        with QSignalBlocker(self):
            self._anchor = size
            self.setMinimum(17 if mixed else 18)
            self.setSpecialValueText('混合' if mixed else '')
            self.setValue(17 if mixed else size)

    def stepEnabled(self):
        if self.value() == 17 and self.specialValueText():
            return self.StepEnabledFlag.StepUpEnabled | self.StepEnabledFlag.StepDownEnabled
        return super().stepEnabled()

    def stepBy(self, steps):
        if self.value() == 17 and self.specialValueText():
            self.setValue(max(18, min(48, self._anchor + steps)))
        else:
            super().stepBy(steps)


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
        self._backgrounds = {i.key: i.bg for i in canvas.layer.items if i.bg != 'none'}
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
        self.font_size = _FontBox()
        self.font_size.setAccessibleName('字級')
        self.font_size.setToolTip('設定投放字級，也能在圓形預覽拉動元件的邊緣或角落。')
        self.font_size.setRange(18, 48)
        self.font_size.setFixedWidth(73)
        self.font_size.setSuffix(' px')
        self.font_size.setKeyboardTracking(False)
        self.font_size.valueChanged.connect(self._resize)
        style.addWidget(self.font_size)
        self.color = _button('字色', lambda: self._pick('color'))
        self.background = _button('底色', lambda: self._pick('bg'))
        self.transparent = CheckBox('透明')
        self.transparent.setMinimumWidth(52)
        self.transparent.clicked.connect(self._toggle_background)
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
        self.help.setToolTip('拉邊角縮放，按 Alt 暫停吸附。多選後可整組移動、排列及調整樣式。'
                             '色塊內的三點或透明框內的短線表示各項設定不同。')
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
        self._select_first()
        self._record(reset=True)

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
        self._selected(self.canvas.selected)
        self.arrange.setEnabled(not self.move_bg.isChecked())
        for mode, action in self.alignment.items():
            action.setEnabled(n>=(3 if mode.startswith('space') else 2))
        self.help.setText('拖動背景中' if self.move_bg.isChecked() else
                          f'已選 {n} 項，批次調整' if n>1 else '拖曳框選或 Ctrl 多選')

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
        self.font_size.display(size)

    def _selected(self, key):
        for control in (self.font_size, self.color, self.background, self.transparent):
            control.setEnabled(bool(key))
        items = [self.canvas.layer.get(k) for k in self.canvas.selection]
        count = len(items)
        for k, check in self.checks.items():
            with QSignalBlocker(check):
                check.setChecked(self.canvas.layer.get(k).enabled)
        with QSignalBlocker(self.selector):
            if count > 1:
                if self.selector.count() == len(_LABELS):
                    self.selector.addItem('')
                self.selector.setItemText(len(_LABELS), f'已選 {count} 項')
                self.selector.setCurrentIndex(len(_LABELS))
            else:
                if self.selector.count() > len(_LABELS):
                    self.selector.removeItem(len(_LABELS))
                self.selector.setCurrentIndex(self.selector.findData(key) if key else -1)
        if not key:
            return
        item = items[-1]
        mixed = any(i.size != item.size for i in items)
        self.font_size.display(item.size, mixed)
        self.font_size.setToolTip(f'字級不同，輸入數字統一字級。箭頭從最後選取的 {item.size} px 調整。'
                                  if mixed else '設定選取數值的字級。單選時也可拉動邊緣或角落。')
        clear = sum(i.bg == 'none' for i in items)
        partial = 0 < clear < count
        with QSignalBlocker(self.transparent):
            self.transparent.setTristate(partial)
            self.transparent.setCheckState(Qt.PartiallyChecked if partial else
                                           Qt.Checked if clear else Qt.Unchecked)
        self.transparent.setToolTip('部分透明。點一下全部透明，再點一下還原各項底色。'
                                    if partial else '隱藏選取數值的底色，取消時還原各項底色。')
        for button, field in ((self.color, 'color'), (self.background, 'bg')):
            value = getattr(item, field)
            mixed = any(getattr(i, field) != value for i in items)
            button.setIcon(_swatch(value, mixed))
            detail = '混合' if mixed else '透明' if value == 'none' else value
            button.setToolTip(f'{button.text()}　{detail}。套用至選取的 {count} 項。')

    def _choose(self):
        self.move_bg.setChecked(False)
        self.canvas.select(self.selector.currentData())
        if self.canvas.isVisible():
            self.canvas.setFocus()

    def _update(self, key, *, enabled):
        self.move_bg.setChecked(False)
        self.canvas.select(key)
        self.canvas.set_layer(self.canvas.layer.update(key, enabled=enabled))
        self._selected(key)
        self._record()

    def _resize(self, size):
        keys = self.canvas.selection
        if not keys or size < 18:
            return
        if len(keys) == 1:
            candidate = self.canvas.resize_selected(size)
            blocked = candidate.get(keys[0]).size != size
        else:
            original = candidate = self.canvas.layer
            for key in keys:
                candidate = candidate.update(key, size=size)
            blocked = self.canvas.snapping and not overlay._clear(original, candidate, keys)
            if blocked:
                candidate = original
        if blocked:
            QToolTip.showText(self.font_size.mapToGlobal(self.font_size.rect().bottomLeft()),
                              '空間不足，請先移開元件、縮小字級或關閉吸附。', self.font_size)
        self._apply_style(candidate)

    def _apply_style(self, layer):
        self.move_bg.setChecked(False)
        self.canvas.set_layer(layer)
        self._selected(self.canvas.selected)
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

    def _snapshot(self):
        return self._applied, self.canvas.selection, self._backgrounds.copy()

    def _record(self, *_, reset=False):
        # Canvas commits one edit at mouse release, independent of frame updates.
        if self._applied == self.canvas.layer:
            return
        self._undo.append(self._snapshot())
        if reset:
            self._backgrounds.clear()
        del self._undo[:-100]
        self._redo.clear()
        self._commit()

    def _restore(self, source, destination):
        if not source:
            return
        destination.append(self._snapshot())
        layer, selected, self._backgrounds = source.pop()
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
        self._backgrounds.update((i.key, i.bg) for i in self._applied.items if i.bg != 'none')
        self._sync_scale()
        self.undo.setEnabled(bool(self._undo))
        self.redo.setEnabled(bool(self._redo))
        self.changed.emit()

    def _toggle_background(self, transparent):
        layer = self.canvas.layer
        for key in self.canvas.selection:
            layer = layer.update(key, bg='none' if transparent else self._backgrounds.get(key, '#08121e'))
        self._apply_style(layer)

    def _pick(self, field):
        keys = self.canvas.selection
        if not keys or self.picker:
            return
        key = keys[-1]
        item = self.canvas.layer.get(key)
        initial = item.color if field == 'color' else self._backgrounds.get(key, '#08121e')
        picker = self.picker = QColorDialog(QColor(initial), self)
        picker.setAttribute(Qt.WA_DeleteOnClose)
        target = _LABELS[key] if len(keys) == 1 else f'已選 {len(keys)} 項'
        picker.setWindowTitle(target + (' 字色' if field == 'color' else ' 底色'))

        def apply_color(color):
            if self.canvas.selection != keys:
                return
            layer = self.canvas.layer
            for k in keys:
                layer = layer.update(k, **{field: color.name()})
            self._apply_style(layer)

        picker.colorSelected.connect(apply_color)
        picker.finished.connect(self._closed)
        picker.open()

    def _closed(self):
        self.picker = None

    def _reset(self):
        self.move_bg.setChecked(False)
        self.canvas.set_layer(overlay.defaults())
        self._select_first()
        self._record(reset=True)
