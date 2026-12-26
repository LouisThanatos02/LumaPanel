"""Edit a visual style without taking control of a lamp or changing its target."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QSizePolicy, QSlider, QSpinBox, QVBoxLayout)

import light_profiles
from light_engine import MODES


_PALETTES = {
    '冷暖色階': ('#22CCFF', '#FFCE32', '#FF4038'),
    '極光': ('#63F5C4', '#30A9FF', '#AD79FF'),
    '落日': ('#FFC661', '#FF644C', '#A23C97'),
    '櫻花': ('#FF9CBE', '#FFE4DC', '#C1A7FF'),
    '深海': ('#0B236E', '#008DCA', '#48F4E0'),
}


def _label(text, style='caption'):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setObjectName(style)
    return label


def _button(text, action):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(action)
    return button


class StyleDialog(QDialog):
    def __init__(self, parent, settings, path):
        super().__init__(parent)
        self.setObjectName('rgb')
        self.setWindowTitle('圓映  ·  個人化燈效')
        self.resize(524, 500)
        self.path = path
        self.values = light_profiles.clean(settings)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(_label('三色配色', 'head'))
        header.addWidget(_label('點色塊調整三色漸變與溫度色階'), 1)
        self.palette_box = QComboBox()
        self.palette_box.setAccessibleName('內建配色')
        self.palette_box.setPlaceholderText('自訂配色')
        self.palette_box.addItems(list(_PALETTES))
        self.palette_box.activated.connect(self._palette)
        header.addWidget(self.palette_box)
        layout.addLayout(header)

        row = QHBoxLayout()
        self.chips = []
        for index, title in enumerate(('低溫', '中間', '高溫')):
            chip = _button('', lambda checked=False, i=index: self._choose(i))
            chip.setAccessibleName(f'選擇第 {index+1} 色，{title}色')
            chip.setMinimumHeight(38)
            self.chips.append(chip)
            row.addWidget(chip, 1)
        layout.addLayout(row)
        self.strip = QFrame()
        self.strip.setFixedHeight(8)
        layout.addWidget(self.strip)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setColumnStretch(1, 1)
        self.fields = {}
        for i, (key, title, maximum) in enumerate((
                ('floor', '呼吸最低亮度', 100),
                ('saturation', '追色飽和度', 200),
                ('timer', '定時停止', 480))):
            slider = QSlider(Qt.Horizontal)
            field = QSpinBox()
            for w in (slider, field):
                w.setRange(0, maximum)
                w.setAccessibleName(title)
            if key == 'timer':
                field.setSpecialValueText('不計時')
                field.setSuffix(' 分鐘')
                slider.setPageStep(30)
            else:
                field.setSuffix(' %')
            slider.valueChanged.connect(field.setValue)
            field.valueChanged.connect(slider.setValue)
            field.setButtonSymbols(QSpinBox.NoButtons)
            field.setMinimumWidth(96)
            grid.addWidget(_label(title), i, 0)
            grid.addWidget(slider, i, 1)
            grid.addWidget(field, i, 2)
            self.fields[key] = field
        layout.addLayout(grid)

        card = QFrame()
        card.setObjectName('well')
        layout.addWidget(card)
        content = QVBoxLayout(card)
        content.setSpacing(7)
        self.summary = _label('', 'good')
        content.addWidget(self.summary)
        self.name = QComboBox()
        self.name.setEditable(True)
        self.name.setInsertPolicy(QComboBox.NoInsert)
        self.name.setCompleter(None)
        self.name.setAccessibleName('燈效預設名稱')
        self.name.lineEdit().setPlaceholderText('輸入名稱或選擇預設')
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.name.setStyleSheet('QComboBox QLineEdit {background: transparent; border: none; padding: 0;}')
        self.load = _button('載入', self._load)
        self.save = _button('儲存', self._save)
        self.remove = _button('刪除', self._delete)
        actions = QHBoxLayout()
        actions.addWidget(self.name, 1)
        for button in (self.load, self.save, self.remove):
            actions.addWidget(button)
        content.addLayout(actions)
        content.addWidget(_label('預設含模式、色碼、亮度、速度和溫度範圍。儲存及刪除立即生效。'))
        self.name.editTextChanged.connect(self._buttons)

        self.status = _label('載入只會更新這裡的設定。按「帶回編輯器」後才會回填，不會啟動燈具。')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.count = _label('')
        footer.addWidget(self.count, 1)
        footer.addWidget(_button('取消', self.reject))
        self.apply = _button('帶回編輯器', self.accept)
        self.apply.setObjectName('action')
        footer.addWidget(self.apply)
        layout.addLayout(footer)
        self._fill(self.values)
        try:
            self.profiles = light_profiles.load(path)
            self._refresh('')
        except RuntimeError as exc:
            self.profiles = {}
            self.count.setText('預設無法讀取')
            self._notice(str(exc), True)
            for field in (self.name, self.load, self.save, self.remove):
                field.setEnabled(False)

    def _notice(self, message, error=False):
        self.status.setStyleSheet('color:#ffc09e;' if error else 'color:#82e7d4;')
        self.status.setText(message)

    def _fill(self, values):
        self.values = light_profiles.clean(values)
        v = self.values
        mode = v['mode']
        details = [MODES[mode]]
        if mode in ('solid','breathe'):
            details.append(v['color'])
        if mode != 'off':
            details.append(f"亮度 {v['brightness']}%")
        if mode in ('gradient','breathe','rainbow'):
            details.append(f"速度 {v['speed']}")
        if mode == 'temperature':
            details.append(f"{v['low']}–{v['high']} °C")
        self.summary.setText('   ·   '.join(details))
        self._colors(v['colors'])
        for key, field in self.fields.items():
            field.setValue(v[key])

    def _colors(self, colors):
        self.values['colors'] = list(colors)
        index = next((i for i, p in enumerate(_PALETTES.values()) if tuple(colors) == p), -1)
        self.palette_box.setCurrentIndex(index)
        for chip, color, title in zip(self.chips, colors, ('低', '中', '高')):
            channels = QColor(color).getRgbF()[:3]
            linear = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels)
            luminance = sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))
            ink = '#000000' if luminance > .179 else '#ffffff'
            chip.setText(f'{title}   {color}')
            chip.setStyleSheet(f'QPushButton {{background:{color};color:{ink};border:2px solid {color};}}'
                               f'QPushButton:hover, QPushButton:focus {{border-color:{ink};}}')
        a, b, c = colors
        self.strip.setStyleSheet('border-radius:4px;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,'
                                 f'stop:0 {a},stop:0.5 {b},stop:1 {c});')

    def _palette(self, index):
        self._colors(_PALETTES[self.palette_box.itemText(index)])

    def _choose(self, index):
        colors = self.values['colors'].copy()
        selected = QColorDialog.getColor(QColor(colors[index]), self, f'選擇第 {index + 1} 色')
        if selected.isValid():
            colors[index] = selected.name().upper()
            self._colors(colors)

    def _settings(self):
        return light_profiles.clean({**self.values, **{k: f.value() for k, f in self.fields.items()}})

    def _buttons(self):
        name = self.name.currentText().strip()
        self.load.setEnabled(name in self.profiles)
        self.remove.setEnabled(name in self.profiles)
        self.save.setEnabled(bool(name))

    def _refresh(self, name):
        self.name.clear()
        self.name.addItems(list(self.profiles))
        self.name.setCurrentIndex(self.name.findText(name))
        self.count.setText(f'我的預設   {len(self.profiles)} / 12')
        self._buttons()

    def _load(self):
        name = self.name.currentText().strip()
        self._fill(self.profiles[name])
        self._notice('已載入預設。帶回編輯器後可先按「僅預覽」確認效果。')

    def _confirm(self, action, name):
        box = QMessageBox(QMessageBox.Question, '燈效預設', '', parent=self)
        box.setTextFormat(Qt.PlainText)
        box.setText(f'確定要{action}「{name}」嗎？')
        button = box.addButton(action, QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton('取消', QMessageBox.RejectRole))
        box.exec()
        return box.clickedButton() == button

    def _write(self, profiles, name):
        try:
            light_profiles.save(self.path, profiles, previous=self.profiles)
        except RuntimeError as exc:
            self._notice(str(exc), True)
            return
        self.profiles = profiles
        self._refresh(name)
        self._notice('已儲存燈效預設。' if name else '已刪除預設，編輯中的燈效維持不變。')

    def _save(self):
        name = self.name.currentText().strip()
        if name in self.profiles and not self._confirm('覆寫', name):
            return
        self._write({**self.profiles, name: self._settings()}, name)

    def _delete(self):
        name = self.name.currentText().strip()
        if self._confirm('刪除', name):
            self._write({k: v for k, v in self.profiles.items() if k != name}, '')

    def accept(self):
        self.values = self._settings()
        super().accept()
