"""Exercise the lighting style editor without opening a device or writing live data."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

import light_profiles
from light_editor import StyleDialog


def editing(path):
    initial = {'mode': 'temperature', 'color': '#abc123', 'brightness': 62,
               'speed': 25, 'low': 35, 'high': 88, 'target': 'ignored'}
    original = light_profiles.clean(initial)
    dialog = StyleDialog(None, initial, path)
    dialog.show()
    app.processEvents()
    assert not dialog.save.isEnabled() and not dialog.remove.isEnabled()
    assert not dialog.grab().isNull()
    before = dialog.values['colors'].copy()
    dialog.palette_box.activated.emit(1)
    assert before != dialog.values['colors']
    palette = dialog.values['colors'].copy()
    with patch('light_editor.QColorDialog.getColor', return_value=QColor()):
        dialog.chips[0].click()
    assert dialog.values['colors'] == palette
    with patch('light_editor.QColorDialog.getColor', return_value=QColor('#a4b502')):
        dialog.chips[2].click()
    assert dialog.values['colors'] == palette[:2] + ['#A4B502']
    assert dialog.palette_box.currentIndex() == -1 and '#A4B502' in dialog.strip.styleSheet()
    for key, value in [('floor', 0), ('saturation', 200), ('timer', 480)]:
        dialog.fields[key].setValue(value)
    assert light_profiles.clean(initial) == original and not path.exists()
    name = '<b>海邊</b>'
    dialog.name.setEditText(' ' + name + ' ')
    dialog.save.click()
    expected = dict(original, colors=palette[:2] + ['#A4B502'], floor=0, saturation=200, timer=480)
    assert light_profiles.load(path) == {name: expected}
    assert dialog.name.currentText() == name and dialog.load.isEnabled()
    dialog.fields['timer'].setValue(15)
    with patch.object(QMessageBox, 'exec', autospec=True, return_value=0) as prompt:
        dialog.save.click()
        dialog.remove.click()
        assert prompt.call_count == 2
    assert light_profiles.load(path) == {name: expected}
    with patch.object(dialog, '_confirm', return_value=True) as prompt:
        dialog.save.click()
        prompt.assert_called_once_with('覆寫', name)
    expected['timer'] = 15
    assert light_profiles.load(path) == {name: expected}
    dialog.reject()
    assert dialog.result() == QDialog.Rejected and light_profiles.clean(initial) == original

    dialog = StyleDialog(None, {'mode': 'gradient'}, path)
    dialog.name.setCurrentIndex(0)
    assert dialog.values['mode'] == 'gradient'
    dialog.load.click()
    assert dialog.values == expected and dialog.fields['timer'].value() == 15
    assert dialog.summary.textFormat() == Qt.PlainText and '35–88' in dialog.summary.text()
    with patch.object(dialog, '_confirm', return_value=True) as prompt:
        dialog.remove.click()
        prompt.assert_called_once_with('刪除', name)
    assert light_profiles.load(path) == {} and dialog.values == expected
    dialog.apply.click()
    assert dialog.result() == QDialog.Accepted and dialog.values == expected


def errors(path):
    rows = {str(i): {} for i in range(12)}
    light_profiles.save(path, rows)
    dialog = StyleDialog(None, {}, path)
    dialog.name.setEditText('第十三組')
    dialog.save.click()
    assert '12' in dialog.status.text() and len(dialog.profiles) == 12
    light_profiles.save(path, {'別的設定': {}})
    dialog.name.setCurrentIndex(0)
    with patch.object(dialog, '_confirm', return_value=True):
        dialog.remove.click()
    assert '已變更' in dialog.status.text() and list(light_profiles.load(path)) == ['別的設定']
    dialog.reject()

    path.write_bytes(b'bad')
    dialog = StyleDialog(None, {}, path)
    assert not any(b.isEnabled() for b in (dialog.name, dialog.save, dialog.remove, dialog.load))
    dialog.fields['timer'].setValue(30)
    dialog.apply.click()
    assert dialog.values['timer'] == 30 and path.read_bytes() == b'bad'


if __name__ == '__main__':
    app = QApplication([])
    with TemporaryDirectory() as scratch:
        path = Path(scratch) / 'styles.json'
        editing(path)
        errors(path)
    print('PASS lighting styles, edit, load, consent, delete, stale and invalid data')
