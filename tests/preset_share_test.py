"""Check portable layout files with Qt, temporary folders and synthetic data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog

import overlay
import presets


def check_import(dialog, path, proposed, answer):
    seen = []

    def reply():
        prompt = app.activeModalWidget()
        if isinstance(prompt, QInputDialog):
            seen.append(prompt.textValue())
            if answer is None:
                prompt.reject()
            else:
                prompt.setTextValue(answer)
                prompt.accept()

    with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
        QTimer.singleShot(0, reply)
        dialog.import_button.click()
    assert seen == [proposed]


def verify(root):
    local = root/'local.json'
    first = overlay.defaults().pan(-20, 40, scale=52)
    second = overlay.defaults().update('gpu_temp', bg='none', color='#f0087d')
    title = '雨/晴:*'
    presets._save(local, {'不公開': first, title: second}, None)
    dialog = presets.PresetDialog(None, local, first)
    dialog.open()
    app.processEvents()
    target = root/'選取的排版.lumapreset'
    dialog.list.setCurrentRow(list(dialog.rows).index(title))
    with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(target.with_suffix('')), '')) as save:
        dialog.export_button.click()
        assert save.call_args.args[2] == '圓映-雨_晴__.lumapreset'
    raw = target.read_bytes()
    assert json.loads(raw) == {'format': 'LumaPanel.Preset', 'version': 1,
                               'name': title, 'layer': second.to_dict()}
    assert presets._import_file(target) == (title, second)
    before = local.read_bytes()
    with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(target.with_suffix('')), '')):
        dialog.list.setCurrentRow(0)
        dialog.export_button.click()
        assert target.read_bytes() == raw
    check_import(dialog, target, title+' (2)', None)
    check_import(dialog, target, title+' (2)', '不公開')
    assert local.read_bytes() == before and dialog.chosen is None
    check_import(dialog, target, title+' (2)', title+' (2)')
    assert dialog.name == title+' (2)' and dialog.preview.layer == second
    assert dialog.chosen is None and dialog.current == first
    assert presets._decode(local.read_bytes()) == {'不公開': first, title: second, title+' (2)': second}
    assert presets._available('Ａ'*32, ['a'*32, 'Ａ'*28+' (2)']) == 'Ａ'*28+' (3)'
    assert presets._available('中央留白', []) == '中央留白 (2)'
    before = local.read_bytes()
    for bad in (b'\xff', b'[]', b'{}', b'['*5000, b' '*16384+raw,
                raw.replace(b'"format"', b'"name":"x","format"'),
                raw.replace(b'"version": 1', b'"version": true'),
                raw.replace(b'"version": 1', b'"version": 2', 1),
                raw.replace(b'"name":', b'"path":"hidden","name":'),
                raw.replace(b'"key":', b'"sensor":0,"key":'),
                raw.replace(b'"items":', b'"picture":"hidden","items":')):
        assert raw != bad
        target.write_bytes(bad)
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(target), '')):
            dialog.import_button.click()
        assert local.read_bytes() == before and dialog.chosen is None
        assert any(s in dialog.note.text() for s in ('無法匯入', '16 KiB'))
    with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(local), '')):
        dialog.export_button.click()
        assert local.read_bytes() == before
    dialog.apply.click()
    assert dialog.chosen == second
    local.write_bytes(b'bad')
    broken = presets.PresetDialog(None, local, first)
    assert not broken.import_button.isEnabled() and broken.export_button.isEnabled()
    broken.reject()
    assert local.read_bytes() == b'bad'
    for i, layout in enumerate((overlay.defaults(), first.pan(0, 0), first)):
        file = root/f'排版{i}.LUMAPRESET'
        presets._export_file(file, '中央留白', layout)
        assert presets._import_file(file) == ('中央留白', layout)
    print('PASS selected layout only, private data excluded, v1-v3, naming, malformed files and apply')


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with TemporaryDirectory() as folder:
        verify(Path(folder))
