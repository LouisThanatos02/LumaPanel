"""Profile persistence is local and independent of lighting hardware."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QLockFile
import light_profiles as looks


def rejects(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except RuntimeError as e:
        assert str(e)
    else:
        raise AssertionError('expected invalid settings to be rejected')


def test_settings():
    base = looks.clean({})
    assert base == dict(mode='solid', color='#62E3CB', brightness=100, speed=50,
                        colors=['#22CCFF', '#FFCE32', '#FF4038'], low=40, high=80,
                        floor=6, saturation=100, timer=0)
    for mode in ('solid', 'breathe', 'rainbow', 'gradient', 'media', 'off', 'temperature'):
        assert looks.clean({'mode': mode}) == dict(base, mode=mode)
    for key, low, high in (('brightness', 0, 100), ('speed', 1, 100), ('floor', 0, 100),
                           ('saturation', 0, 200), ('timer', 0, 480)):
        for value in (low, high):
            assert looks.clean({key: value})[key] == value
        for value in (low - 1, high + 1, True, 1.0, '10', None):
            rejects(looks.clean, {key: value})
    for data in (None, [], {'mode': 'signal'}, {'color': '#ff00ff\n'}, {'colors': ['#FF22DD']},
                 {'colors': [1, 2, 3]}, {'colors': 'abc'}, {'low': 80}, {'high': 20},
                 {'low': -1}, {'high': 151}):
        rejects(looks.clean, data)
    colors = ['#00aaaa', '#00bbcc', '#000000']
    row = looks.clean(dict(colors=colors, low=0, high=150))
    colors.clear()
    assert row['colors'] == ['#00AAAA', '#00BBCC', '#000000']


def test_storage(path):
    assert looks.load(path) == {}
    data = {'極光': dict(mode='gradient', color='#0099ff', backend='windows',
                      device=object(), background=True, permission='allow', path='private',
                      sensor=object(), follow_cast=True)}
    looks.save(path, data, previous={})
    saved = looks.load(path)
    assert saved == {'極光': dict(looks.clean({}), mode='gradient', color='#0099FF')}
    original = path.read_bytes()
    assert json.loads(original) == {'version': 1, 'profiles': saved}
    for name in ('', '  ', ' X', 'X\nY', 'X' * 33, '\ud800', None):
        rejects(looks.save, path, {name: {}})
    rejects(looks.save, path, {'Moon': {}, 'ＭＯＯＮ': {}})
    rejects(looks.save, path, {str(i): {} for i in range(13)})
    rejects(looks.save, path, {'夜': {'timer': False}})
    rejects(looks.save, path, {}, previous={})
    lock = QLockFile(str(path) + '.lock')
    assert lock.tryLock(0)
    try:
        rejects(looks.save, path, {})
    finally:
        lock.unlock()
    with patch.object(looks, 'QSaveFile') as save_file:
        save_file.return_value.write.return_value = 1
        rejects(looks.save, path, {})
        save_file.return_value.commit.assert_not_called()
    assert original == path.read_bytes()
    looks.save(path, {str(i): {'speed': 10 + i} for i in range(12)}, previous=saved)
    assert len(looks.load(path)) == 12
    looks.save(path, {})
    assert looks.load(path) == {}


def test_bad_file(path):
    extra = dict(looks.clean({}), background=True)
    for raw in (b'', b'\xff', b'{}', b'[' * 2000, b'x' * 33000,
                b'{"profiles": {}, "version": 1, "version": 1}',
                b'{"profiles": {}, "version": true}',
                b'{"profiles": {}, "version": 2}',
                b'{"profiles": {"x": {}}, "version": 1}',
                json.dumps({'version': 1, 'profiles': {'x': extra}}).encode()):
        path.write_bytes(raw)
        rejects(looks.load, path)
        rejects(looks.save, path, {})
        assert raw == path.read_bytes()


if __name__ == '__main__':
    test_settings()
    with TemporaryDirectory() as tmp:
        file = Path(tmp) / 'nested' / '燈效.json'
        test_storage(file)
        test_bad_file(file)
