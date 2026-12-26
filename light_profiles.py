"""Local RGB looks. Profiles store colors and timings, never a control grant."""
import json
from pathlib import Path
import re
import unicodedata

from PySide6.QtCore import QIODevice, QLockFile, QSaveFile


_MODES = ('solid', 'breathe', 'rainbow', 'gradient', 'media', 'off', 'temperature')
_RANGES = {
    'brightness': (0, 100, 100), 'speed': (1, 100, 50),
    'low': (0, 150, 40), 'high': (0, 150, 80), 'floor': (0, 100, 6),
    'saturation': (0, 200, 100), 'timer': (0, 480, 0),
}
_LIMIT = 32 * 1024
_INVALID = '燈效設定檔格式異常，已保留原檔。'
_IO = '無法儲存燈效，請確認資料夾可寫入。'


def _color(value):
    if type(value) is not str or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise RuntimeError('請輸入 #RRGGBB 格式的燈色。')
    return value.upper()


def clean(settings):
    """Extract only supported visual settings, filling missing controls with defaults."""
    if not isinstance(settings, dict):
        raise RuntimeError(_INVALID)
    mode = settings.get('mode', 'solid')
    if type(mode) is not str or mode not in _MODES:
        raise RuntimeError('請選擇支援的燈效模式。')
    colors = settings.get('colors', ('#22CCFF', '#FFCE32', '#FF4038'))
    if type(colors) not in (list, tuple) or len(colors) != 3:
        raise RuntimeError('漸層色盤需要三個燈色。')
    row = dict(mode=mode, color=_color(settings.get('color', '#62E3CB')),
               colors=[_color(c) for c in colors])
    for key, (low, high, default) in _RANGES.items():
        value = settings.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise RuntimeError('燈效數值超出範圍。')
        row[key] = value
    if row['low'] >= row['high']:
        raise RuntimeError('高溫須大於低溫。')
    return row


def _profiles(profiles, *, from_disk=False):
    if not isinstance(profiles, dict):
        raise RuntimeError(_INVALID)
    if len(profiles) > 12:
        raise RuntimeError('最多可儲存 12 組燈效。')
    result, names = {}, set()
    for name, settings in profiles.items():
        if (type(name) is not str or not 1 <= len(name) <= 32 or name != name.strip()
                or not name.replace('\u3000', ' ').isprintable()):
            raise RuntimeError('請輸入 1 到 32 個可見字元作為燈效名稱。')
        key = unicodedata.normalize('NFKC', name).casefold()
        if key in names:
            raise RuntimeError('已有同名燈效，請換個名稱。')
        names.add(key)
        row = clean(settings)
        if from_disk and row.keys() != settings.keys():
            raise RuntimeError(_INVALID)
        result[name] = row
    return result


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise RuntimeError(_INVALID)
    return obj


def load(path):
    """Reject malformed or unknown formats, including duplicate JSON keys."""
    try:
        path = Path(path)
        if path.is_symlink():
            raise RuntimeError(_INVALID)
        with path.open('rb') as stream:
            raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise RuntimeError(_INVALID)
        doc = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique)
        if (not isinstance(doc, dict) or doc.keys() != {'version', 'profiles'}
                or type(doc['version']) is not int or doc['version'] != 1):
            raise RuntimeError(_INVALID)
        return _profiles(doc['profiles'], from_disk=True)
    except FileNotFoundError:
        return {}
    except (ValueError, TypeError, RecursionError):
        raise RuntimeError(_INVALID) from None
    except OSError:
        raise RuntimeError('無法讀取燈效設定檔，請確認檔案權限。') from None


def save(path, profiles, *, previous=None):
    """If supplied, previous is the unmodified snapshot returned by load()."""
    doc = {'version': 1, 'profiles': _profiles(profiles)}
    raw = json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(path) + '.lock')
        if not lock.tryLock(0):
            raise RuntimeError('燈效設定檔正在使用中，請稍後再試。')
        try:
            current = load(path)
            if previous is not None and previous != current:
                raise RuntimeError('燈效設定檔已變更，請重新載入。')
            target = QSaveFile(str(path))
            if (not target.open(QIODevice.WriteOnly) or target.write(raw) != len(raw)
                    or not target.commit()):
                raise RuntimeError(_IO)
        finally:
            lock.unlock()
    except (TypeError, ValueError, OSError):
        raise RuntimeError(_IO) from None
