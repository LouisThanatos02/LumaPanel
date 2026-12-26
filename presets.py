"""Overlay layouts and single-preset exchange. Never persist a frame or sensor sample."""
from dataclasses import replace
from html import escape
import json
from pathlib import Path
import unicodedata

from PySide6.QtCore import QIODevice, QLockFile, QRectF, QSaveFile, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QLinearGradient
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)
import overlay


def _builtins():
    base = overlay.defaults()

    def show(keys):
        return replace(base, items=tuple(replace(i, enabled=i.key in keys) for i in base.items))

    return {'中央留白': base, '精簡雙溫': show(('cpu_temp', 'gpu_temp')), '完整監看': show(overlay.KEYS)}


BUILTINS = _builtins()
_LIMIT = 1024 * 1024
_BAD = '私人範本檔異常，已保留原檔。仍可套用內建排版。'
_SUFFIX = '.lumapreset'
_FILTER = f'圓映排版範本 (*{_SUFFIX})'
_SHARE_LIMIT = 16 * 1024


def _title(raw):
    if not isinstance(raw, str):
        raise ValueError('名稱格式錯誤。')
    name = raw.strip()
    if not 1 <= len(name) <= 32 or not name.replace('\u3000', ' ').isprintable():
        raise ValueError('請輸入 1 到 32 個可見字元。')
    return name


def _key(name):
    return unicodedata.normalize('NFKC', name).casefold()


def _name(raw, taken):
    name = _title(raw)
    if _key(name) in {_key(other) for other in (*BUILTINS, *taken)}:
        raise ValueError('已有同名範本，請換個名稱。')
    return name


def _available(name, taken):
    used = {_key(other) for other in (*BUILTINS, *taken)}
    proposal, index = name, 1
    while _key(proposal) in used:
        index += 1
        number = f' ({index})'
        proposal = name[:32-len(number)].rstrip()+number
    return proposal


def _read(path):
    if path.is_symlink():
        raise ValueError(_BAD)
    try:
        with path.open('rb') as stream:
            data = stream.read(_LIMIT+1)
    except FileNotFoundError:
        return None
    if len(data) > _LIMIT:
        raise ValueError(_BAD)
    return data


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError(_BAD)
    return data


def _decode(raw):
    if raw is None:
        return {}
    doc = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique)
    if (not isinstance(doc, dict) or doc.keys() != {'version', 'presets'}
            or type(doc['version']) is not int or doc['version'] != 1
            or not isinstance(doc['presets'], list)):
        raise ValueError(_BAD)
    rows = {}
    for row in doc['presets']:
        if not isinstance(row, dict) or row.keys() != {'name', 'layer'}:
            raise ValueError(_BAD)
        name = _name(row['name'], rows)
        rows[name] = overlay.Layer.from_dict(row['layer'])
    return rows


def _write(path, raw):
    target = QSaveFile(str(path))
    if (not target.open(QIODevice.WriteOnly) or target.write(raw) != len(raw) or not target.commit()):
        raise OSError('save')


def _save(path, rows, previous):
    data = {'version': 1, 'presets': [{'name': n, 'layer': layer.to_dict()} for n, layer in rows.items()]}
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf8')
    if len(raw) > _LIMIT:
        raise ValueError('範本檔已滿，請先刪除不需要的私人範本。')
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(path)+'.lock')
    if not lock.tryLock(0):
        raise ValueError('無法鎖定範本檔，請稍後再試。')
    try:
        if _read(path) != previous:
            raise ValueError('範本檔已變更，請重新開啟範本視窗。')
        _write(path, raw)
        return raw
    finally:
        lock.unlock()


def _check_file(path):
    if path.suffix.lower() != _SUFFIX or ':' in path.name:
        raise ValueError(f'請選擇 {_SUFFIX} 排版範本檔。')
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('請直接選擇一般範本檔。')


def _import_file(path):
    _check_file(path)
    with path.open('rb') as stream:
        raw = stream.read(_SHARE_LIMIT+1)
    if len(raw) > _SHARE_LIMIT:
        raise ValueError('單一範本不能超過 16 KiB。')
    try:
        doc = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique)
        if (type(doc) is not dict or doc.keys() != {'format', 'version', 'name', 'layer'}
                or doc['format'] != 'LumaPanel.Preset' or type(doc['version']) is not int
                or doc['version'] != 1 or _title(doc['name']) != doc['name']):
            raise ValueError
        return doc['name'], overlay.Layer.from_dict(doc['layer'])
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError('無法匯入，請確認檔案是相容的圓映單一範本。') from None


def _export_file(path, name, layer):
    if not path.suffix:
        path = path.with_suffix(_SUFFIX)
        # The native file picker did not confirm replacement for an inferred path.
        if path.exists():
            raise ValueError('已有同名檔案，請換個檔名。')
    _check_file(path)
    doc = {'format': 'LumaPanel.Preset', 'version': 1, 'name': _title(name), 'layer': layer.to_dict()}
    _write(path, json.dumps(doc, ensure_ascii=False, indent=2).encode('utf8'))


_STYLE = """
QDialog#presets {background:#10161f;}
QDialog#presets QWidget {font:14px "Microsoft JhengHei UI";color:#ebf4fb;}
QDialog#presets QLabel#heading {font-size:21px;font-weight:700;}
QDialog#presets QLabel#note {font-size:13px;color:#a5bace;}
QDialog#presets QListWidget {background:#15202b;border:1px solid #304051;border-radius:10px;
    outline:none;padding:4px;}
QDialog#presets QListWidget:focus {border-color:#588e91;}
QDialog#presets QListWidget::item {padding:8px 9px;border:1px solid transparent;border-radius:6px;}
QDialog#presets QListWidget::item:hover {background:#213540;}
QDialog#presets QListWidget::item:selected {background:#193f42;color:#a3ffef;border-color:#4cbba8;}
QDialog#presets QPushButton {background:#263442;border:1px solid #3b4d60;
    border-radius:8px;padding:6px 10px;font-weight:600;}
QDialog#presets QPushButton:hover {background:#34485a;}
QDialog#presets QPushButton:focus {border-color:#a4f0e3;}
QDialog#presets QPushButton#apply {background:#63e5cb;color:#092a2c;border-color:#63e5cb;}
QDialog#presets QPushButton#apply:hover {background:#86f5dc;}
QDialog#presets QPushButton#remove:enabled {color:#ffb7a2;}
QDialog#presets QPushButton:disabled {background:#192432;color:#8191a3;border-color:#2a3746;}
QDialog#prompt {background:#18232f;color:#ebf4fb;}
QDialog#prompt QLabel {color:#ebf4fb;}
QDialog#prompt QLineEdit {background:#0f1823;color:#ebf4fb;border:1px solid #62d6c4;
    border-radius:6px;padding:6px;min-width:260px;selection-background-color:#285553;}
"""


class _Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(230, 230)
        self.setAccessibleName('排版預覽')
        self.layer = None

    def display(self, layer):
        self.layer = layer
        self.image = overlay.render(None, -1, layer)
        self.update()

    def paintEvent(self, event):
        if not self.layer:
            return
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            size = min(self.width(), self.height())-6
            p.translate((self.width()-size)/2, (self.height()-size)/2)
            p.scale(size/480, size/480)
            disk = QPainterPath()
            disk.addEllipse(QRectF(0, 0, 480, 480))
            p.fillPath(disk, QColor('#03060b'))
            p.setClipPath(disk)
            side = overlay.background_side(self.layer.scale)
            edge = (480-side)//2
            area = QRectF(edge+self.layer.bx, edge+self.layer.by, side, side)
            gradient = QLinearGradient(area.topLeft(), area.bottomRight())
            gradient.setColorAt(0, QColor('#225056'))
            gradient.setColorAt(1, QColor('#0f1d31'))
            p.fillRect(area, gradient)
            p.drawImage(0, 0, self.image)
            p.setClipping(False)
            p.setPen(QPen(QColor('#588e91'), 2))
            p.drawPath(disk)


class PresetDialog(QDialog):
    """Return a selected immutable Layer only on explicit application."""
    def __init__(self, parent, path: Path, current: overlay.Layer):
        super().__init__(parent)
        self.path = Path(path)
        self.current = current
        self.chosen = None
        self.setObjectName('presets')
        self.setWindowTitle('排版範本')
        self.setStyleSheet(_STYLE)
        self.resize(676, 424)
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 15, 18, 15)
        body.setSpacing(12)
        top = QHBoxLayout()
        title = QLabel('排版範本')
        title.setObjectName('heading')
        top.addWidget(title)
        top.addStretch()
        self.import_button = self._button('匯入…', self._import)
        self.import_button.setToolTip('從 .lumapreset 檔案新增私人範本。')
        self.export_button = self._button('匯出…', self._export)
        self.export_button.setToolTip('只匯出清單中選取的範本名稱與排版。')
        top.addWidget(self.import_button)
        top.addWidget(self.export_button)
        self.add = self._button('儲存目前排版…', self._add)
        self.add.setToolTip('將疊圖編輯器中的排版存為新的私人範本。')
        top.addWidget(self.add)
        body.addLayout(top)
        center = QHBoxLayout()
        center.setSpacing(18)
        column = QVBoxLayout()
        self.list = QListWidget()
        self.list.setAccessibleName('選取範本')
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.currentRowChanged.connect(self._select)
        self.list.itemDoubleClicked.connect(self._apply)
        column.addWidget(self.list, 1)
        management = QHBoxLayout()
        self.rename = self._button('改名…', self._rename)
        self.overwrite = self._button('更新排版…', self._overwrite)
        self.overwrite.setToolTip('以疊圖編輯器目前的排版覆蓋所選私人範本。')
        self.remove = self._button('刪除…', self._remove, 'remove')
        for button in (self.rename, self.overwrite, self.remove):
            management.addWidget(button)
        column.addLayout(management)
        center.addLayout(column, 1)
        right = QVBoxLayout()
        self.preview = _Preview()
        right.addWidget(self.preview, 1)
        self.info = QLabel()
        self.info.setObjectName('note')
        self.info.setAlignment(Qt.AlignCenter)
        right.addWidget(self.info)
        center.addLayout(right, 1)
        body.addLayout(center, 1)
        foot = QHBoxLayout()
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setObjectName('note')
        self.note.setTextFormat(Qt.PlainText)
        self.note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        foot.addWidget(self.note, 1)
        foot.addWidget(self._button('關閉', self.reject))
        self.apply = self._button('套用排版', self._apply, 'apply')
        foot.addWidget(self.apply)
        body.addLayout(foot)
        try:
            self.raw = _read(self.path)
            self.custom = _decode(self.raw)
        except (ValueError, OSError, TypeError, OverflowError, RecursionError):
            self.custom = {}
            self.add.setEnabled(False)
            self.import_button.setEnabled(False)
            self._notify(_BAD, True)
        else:
            self._notify('只儲存排版和背景構圖，不含素材與硬體讀值。')
        self._populate(next((n for n, v in self.custom.items() if v == current), None))
        self.list.setFocus()

    @staticmethod
    def _button(text, callback, style=''):
        button = QPushButton(text)
        button.setObjectName(style)
        button.setCursor(Qt.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(callback)
        return button

    def _notify(self, text, failed=False):
        self.note.setStyleSheet('color:#f3ca8c;' if failed else '')
        self.note.setText(text)

    def _populate(self, selected=None):
        self.list.clear()
        self.rows = {**BUILTINS, **self.custom}
        for name in self.rows:
            entry = QListWidgetItem(('內建' if name in BUILTINS else '私人')+'　'+name)
            entry.setToolTip(escape(name))
            entry.setData(Qt.UserRole, name)
            self.list.addItem(entry)
        self.list.setCurrentRow(list(self.rows).index(selected) if selected else 0)

    def _select(self, index):
        if index < 0:
            return
        self.name = self.list.item(index).data(Qt.UserRole)
        layout = self.rows[self.name]
        for button in (self.rename, self.overwrite, self.remove):
            button.setEnabled(self.name in self.custom)
        self.preview.display(layout)
        count = sum(item.enabled for item in layout.items)
        self.info.setText(f'顯示 {count} 項　·　背景 {layout.scale}%')

    def _apply(self):
        self.chosen = self.rows[self.name]
        self.accept()

    def _commit(self, rows, selected, message):
        try:
            raw = _save(self.path, rows, self.raw)
        except OSError:
            self._notify('無法寫入範本，請確認資料夾權限與可用空間。', True)
        except ValueError as exc:
            self._notify(str(exc), True)
        else:
            self.raw = raw
            self.custom = rows
            self._populate(selected)
            self._notify(message)

    def _ask_name(self, title, initial='', *, importing=False):
        prompt = QInputDialog(self)
        prompt.setObjectName('prompt')
        prompt.setWindowTitle(title)
        prompt.setLabelText('範本名稱（最多 32 字）')
        prompt.setTextValue(initial)
        prompt.setOkButtonText('匯入' if importing else '改名' if initial else '儲存')
        prompt.setCancelButtonText('取消')
        try:
            if not prompt.exec():
                return None
            return _name(prompt.textValue(), (n for n in self.custom if importing or n != initial))
        except ValueError as exc:
            self._notify(str(exc), True)
        finally:
            prompt.deleteLater()

    def _add(self):
        name = self._ask_name('儲存目前排版')
        if name:
            self._commit({**self.custom, name: self.current}, name, '目前排版已存為私人範本。')

    def _import(self):
        file, _ = QFileDialog.getOpenFileName(self, '匯入排版範本', '', _FILTER)
        if not file:
            return
        try:
            title, layer = _import_file(Path(file))
        except OSError:
            self._notify('無法讀取範本，請確認檔案與讀取權限。', True)
            return
        except ValueError as exc:
            self._notify(str(exc), True)
            return
        suggestion = _available(title, self.custom)
        name = self._ask_name('匯入私人範本' if suggestion == title else '已有同名範本，請確認新名稱',
                              suggestion, importing=True)
        if name:
            self._commit({**self.custom, name: layer}, name, '已匯入私人範本。按「套用排版」使用。')

    def _export(self):
        # A preset title may include path separators, reserved names or Windows wildcards.
        stem = ''.join('_' if ch in r'<>:"/\|?*' else ch for ch in self.name)
        file, _ = QFileDialog.getSaveFileName(self, '匯出選取的範本', f'圓映-{stem}{_SUFFIX}', _FILTER)
        if not file:
            return
        try:
            _export_file(Path(file), self.name, self.rows[self.name])
        except OSError:
            self._notify('無法匯出，請確認資料夾權限與可用空間。', True)
        except ValueError as exc:
            self._notify(str(exc), True)
        else:
            self._notify('已匯出所選範本的名稱與排版。')

    def _rename(self):
        name = self._ask_name('更改範本名稱', self.name)
        if name and name != self.name:
            rows = {name if n == self.name else n: v for n, v in self.custom.items()}
            self._commit(rows, name, '已更改範本名稱。')

    def _confirm(self, title, action):
        box = QMessageBox(QMessageBox.Question, title, '', QMessageBox.Yes | QMessageBox.No, self)
        box.setObjectName('prompt')
        box.setTextFormat(Qt.PlainText)
        box.setText(f'確定要{action}「{self.name}」嗎？')
        box.setDefaultButton(QMessageBox.No)
        box.button(QMessageBox.Yes).setText(title)
        box.button(QMessageBox.No).setText('取消')
        result = box.exec()
        box.deleteLater()
        return result == QMessageBox.Yes

    def _overwrite(self):
        if self._confirm('更新排版', '以編輯器目前的排版覆蓋'):
            self._commit({**self.custom, self.name: self.current}, self.name, '已更新私人範本。')

    def _remove(self):
        if self._confirm('刪除範本', '刪除'):
            self._commit({n: v for n, v in self.custom.items() if n != self.name}, None, '已刪除私人範本。')
