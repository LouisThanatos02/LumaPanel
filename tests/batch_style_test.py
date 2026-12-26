"""Multi-selection style edits with isolated, offscreen Qt widgets."""
import os
import sys
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import overlay
from meter_ui import MeterDialog


def run(app):
    keys = ('cpu', 'gpu')
    initial = overlay.defaults().update('cpu', bg='#334455', size=24)
    initial = initial.update('gpu', bg='#123abc').pan(-30, 20, scale=70)
    dlg = MeterDialog(None, mode=2, layer=initial, media_title='example.png')
    dlg.resize(740, 468)
    dlg.open()
    app.processEvents()
    editor, canvas = dlg.editor, dlg.canvas
    commits = []
    editor.changed.connect(lambda: commits.append(editor.committed))

    def choose(button, value, confirm=True):
        button.click()
        picker = editor.picker
        assert picker and '2 項' in picker.windowTitle()
        picker.setCurrentColor(QColor(value))
        picker.accept() if confirm else picker.reject()
        app.processEvents()
        assert editor.picker is None and canvas.selection == keys

    try:
        # Changing the group while keeping the last item must refresh mixed states.
        canvas.select('gpu')
        canvas.select_many(keys)
        app.processEvents()
        assert editor.selector.currentText() == '已選 2 項'
        assert editor.font_size.text() == '混合'
        assert '混合' in editor.color.toolTip() and '混合' in editor.background.toolTip()
        if 'Microsoft JhengHei UI' in QFontDatabase.families():
            assert dlg.minimumSizeHint().width() <= 740 and dlg.minimumSizeHint().height() <= 468
            assert editor.help.fontMetrics().horizontalAdvance(editor.help.text()) <= editor.help.width()
        choose(editor.color, '#ff8800', False)
        assert not commits and dlg.layer == initial
        choose(editor.color, '#ff8800')
        result = initial.update('cpu', color='#ff8800').update('gpu', color='#ff8800')
        assert commits == [result] and '混合' not in editor.color.toolTip()
        choose(editor.color, '#ff8800')
        assert len(commits) == 1
        editor.undo.click()
        assert dlg.layer == initial and canvas.selection == keys
        editor.redo.click()
        assert dlg.layer == result and canvas.selection == keys

        editor.transparent.click()
        assert all(dlg.layer.get(k).bg == 'none' for k in keys)
        choose(editor.background, '#eeddcc')
        assert all(dlg.layer.get(k).bg == '#eeddcc' for k in keys)
        editor.undo.click()
        editor.transparent.click()
        assert dlg.layer == result and not editor.redo.isEnabled()
        canvas.select('cpu')
        editor.transparent.click()
        canvas.select_many(keys)
        assert editor.transparent.checkState() == Qt.PartiallyChecked
        editor.transparent.click()
        assert editor.transparent.checkState() == Qt.Checked
        editor.transparent.click()
        assert dlg.layer == result and editor.transparent.checkState() == Qt.Unchecked

        editor.font_size.stepDown()
        assert all(dlg.layer.get(k).size == 29 for k in keys)
        editor.undo.click()
        assert dlg.layer == result and editor.font_size.text() == '混合'
        editor.font_size.setFocus()
        editor.font_size.selectAll()
        QTest.keyClicks(editor.font_size, '25')
        QTest.keyClick(editor.font_size, Qt.Key_Return)
        assert all(dlg.layer.get(k).size == 25 for k in keys)
        before, count = dlg.layer, len(commits)
        editor.font_size.setValue(42)
        assert dlg.layer == before and len(commits) == count and editor.font_size.value() == 25
        editor.snap.click()
        editor.font_size.setValue(42)
        assert all(dlg.layer.get(k).size == 42 for k in keys)
        editor.undo.click()
        assert dlg.layer == before
        assert overlay.Layer.from_dict(dlg.layer.to_dict()) == before
        editor.selector.setCurrentIndex(editor.selector.findData('gpu'))
        assert canvas.selection == ('gpu',) and editor.selector.count() == len(overlay.KEYS)
        canvas.select(None)
        assert not editor.transparent.isEnabled() and not editor.font_size.isEnabled()
        editor._all()
        editor.transparent.click()
        assert all((i.bg == 'none') == i.enabled for i in dlg.layer.items)
        editor.undo.click()
        assert dlg.layer == before
        print('PASS group style edits, mixed states and atomic undo', app.devicePixelRatio())
    finally:
        dlg.close()
        app.processEvents()


if __name__ == '__main__':
    app = QApplication([])
    app.setStyle('Fusion')
    for font in ('msjh.ttc', 'msjhbd.ttc', 'segoeui.ttf', 'seguisb.ttf', 'bahnschrift.ttf'):
        QFontDatabase.addApplicationFont('C:/Windows/Fonts/' + font)
    run(app)
