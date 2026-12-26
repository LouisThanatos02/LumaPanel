"""Offscreen layout-preset round trip and failure handling, with no hardware or personal data."""
import itertools
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path.cwd()))
from PySide6.QtCore import Qt, QLockFile, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox, QWidget

from meter_ui import MeterDialog
import overlay
import presets

app = QApplication.instance() or QApplication([])
app.setQuitOnLastWindowClosed(False)
app.setStyle('Fusion')
for font in ['msjh.ttc','msjhbd.ttc','segoeui.ttf','seguisb.ttf','bahnschrift.ttf']:
    QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+font)


def open_dialog(layer):
    dlg = presets.PresetDialog(parent, path, layer)
    dlg.open()
    app.processEvents()
    assert dlg.width() <= 740 and dlg.height() <= 468
    assert dlg.minimumSizeHint().width() <= 740 and dlg.minimumSizeHint().height() <= 468
    for child in dlg.findChildren(QWidget):
        if child.isVisible() and not child.isWindow():
            assert dlg.rect().contains(child.mapTo(dlg,child.rect().topLeft()))
            assert dlg.rect().contains(child.mapTo(dlg,child.rect().bottomRight()))
    assert dlg.chosen is None
    return dlg


def choose(button, answer):
    seen = []
    def reply():
        dlg = app.activeModalWidget()
        if isinstance(dlg, QInputDialog):
            if isinstance(answer, str):
                dlg.setTextValue(answer)
                dlg.accept()
            else:
                dlg.reject()
        elif isinstance(dlg, QMessageBox):
            seen.append(dlg.defaultButton() == dlg.button(QMessageBox.No))
            dlg.button(QMessageBox.Yes if answer else QMessageBox.No).click()
        else:
            if dlg:
                dlg.reject()
            return
        seen.append(True)
    QTimer.singleShot(0, reply)
    button.click()
    assert seen and all(seen), (button.text(), answer, seen)
    app.processEvents()


def valid():
    dlg = open_dialog(current)
    assert not path.exists()
    previews = set()
    for n, layer in enumerate(presets.BUILTINS.values()):
        dlg.list.setCurrentRow(n)
        app.processEvents()
        assert dlg.preview.layer == layer
        assert all(not b.isEnabled() for b in (dlg.rename, dlg.remove, dlg.overwrite))
        for a,b in itertools.combinations((i for i in layer.items if i.enabled),2):
            assert not overlay._box(a).intersects(overlay._box(b))
        im = dlg.preview.grab().toImage()
        previews.add(bytes(im.constBits()))
    assert len(previews) == 3
    choose(dlg.add, None)
    assert not path.exists()
    for bad in ('  ','中央留白','x'*33,'A\u200bB'):
        choose(dlg.add, bad)
        assert not path.exists()
    choose(dlg.add, ' 夜間模式 ')
    assert dlg.name == '夜間模式' and dlg.custom == {'夜間模式':current}
    assert dlg.preview.layer == current and dlg.chosen is None
    data = json.loads(path.read_bytes())
    assert data == {'version':1,'presets':[{'name':'夜間模式','layer':current.to_dict()}]}
    assert data['presets'][0]['layer']['version'] == 3
    choose(dlg.add, 'Demo')
    prior = path.read_bytes()
    choose(dlg.add, 'ＤＥＭＯ')
    choose(dlg.rename, '夜間模式')
    choose(dlg.rename, None)
    assert path.read_bytes() == prior and len(dlg.custom) == 2
    choose(dlg.rename, '午安')
    assert dlg.name == '午安' and set(dlg.custom) == {'午安','夜間模式'}
    dlg.reject()
    assert dlg.chosen is None
    dlg = open_dialog(overlay.defaults())
    assert dlg.custom['夜間模式'] == current
    dlg.list.setCurrentRow(len(presets.BUILTINS))
    prior = path.read_bytes()
    choose(dlg.overwrite, False)
    choose(dlg.remove, False)
    assert path.read_bytes() == prior
    choose(dlg.overwrite, True)
    assert dlg.custom['夜間模式'] == overlay.defaults()
    assert dlg.custom['午安'] == current
    choose(dlg.remove, True)
    assert '夜間模式' not in dlg.rows and dlg.custom == {'午安':current}
    index = list(dlg.rows).index('午安')
    dlg.list.setCurrentRow(index)
    dlg.apply.click()
    assert dlg.result() == QDialog.Accepted and dlg.chosen == current
    dlg = open_dialog(overlay.defaults())
    dlg.list.setCurrentRow(2)
    dlg.apply.click()
    assert dlg.chosen == presets.BUILTINS['完整監看']
    print('PASS actual naming and confirmation dialogs, v3 offsets, three nonoverlapping built-ins, CRUD and apply')


def failures():
    before = path.read_bytes()
    dlg = open_dialog(current)
    lock = QLockFile(str(path)+'.lock')
    assert lock.tryLock(0)
    try:
        choose(dlg.add, '加鎖中')
        assert path.read_bytes() == before and '加鎖中' not in dlg.custom
    finally:
        lock.unlock()
    with patch.object(presets, 'QSaveFile', side_effect=OSError):
        choose(dlg.add, '磁碟錯誤')
        assert path.read_bytes() == before and '磁碟錯誤' not in dlg.custom
    path.write_bytes(before+b'\n')
    choose(dlg.add, '已變更')
    assert path.read_bytes() == before+b'\n' and '已變更' not in dlg.custom
    dlg.reject()
    bad = json.loads(before)
    bad['presets'][0]['layer']['bx'] = 1
    for malformed in (b'bad', b'\xff', b'{}', b'{"version":2,"presets":[]}',
                      b'{"version":1,"version":1,"presets":[]}', b'x'*(1024*1024+1),
                      b'{"version":true,"presets":[]}', json.dumps(bad).encode('utf8')):
        path.write_bytes(malformed)
        dlg = open_dialog(current)
        assert not dlg.add.isEnabled() and not dlg.custom and dlg.apply.isEnabled()
        dlg.apply.click()
        assert dlg.chosen == overlay.defaults()
        assert path.read_bytes() == malformed
    path.write_bytes(before)
    assert list(path.parent.iterdir()) == [path]
    print('PASS corrupt, oversized, changed, duplicate-key and locked files protected, failed writes do not commit')


def integration():
    editor = parent.editor
    editor.preset_path = path
    base = parent.layer
    editor.templates.click()
    dlg = editor.preset_dialog
    dlg.list.setCurrentRow(list(dlg.rows).index('午安'))
    dlg.apply.click()
    app.processEvents()
    assert editor.preset_dialog is None and parent.layer == current
    assert editor.scale.value() == current.scale
    editor.undo.click()
    assert parent.layer == base
    editor.redo.click()
    assert parent.layer == current
    editor.templates.click()
    dlg = editor.preset_dialog
    assert dlg.name == '午安'
    dlg.list.setCurrentRow(0)
    QTest.keyClick(dlg, Qt.Key_Escape)
    app.processEvents()
    assert editor.preset_dialog is None and parent.layer == current
    print('PASS MeterDialog template selection, single undo/redo, Esc without applying')


parent = MeterDialog(None, mode=2)
parent.open()
try:
    with TemporaryDirectory() as root:
        path = Path(root)/'本機範本'/'presets.json'
        current = overlay.defaults().update('cpu',size=26,bg='none').pan(-58,12,scale=59)
        valid()
        failures()
        integration()
finally:
    parent.close()
print('PASS Qt scale',app.devicePixelRatio())
