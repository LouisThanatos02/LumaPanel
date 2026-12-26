"""Black-box 8-handle overlay resize acceptance. No hardware, files or services."""
from dataclasses import replace
from math import hypot
import os
from pathlib import Path
import sys
from types import SimpleNamespace

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, os.environ.get('PYTHONPATH',str(Path.cwd())))
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import overlay
from meter_ui import MeterDialog


DOWN, MOVE, UP = QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease
HANDLES = ((-1, 0), (1, 0), (0, -1), (0, 1),
           (-1, -1), (1, -1), (-1, 1), (1, 1))


def sample(cpu=42):
    gpu = SimpleNamespace(name='Test GPU', util=15, used=1024, total=8192,
                          temperature=56, power=128)
    return SimpleNamespace(stamp=1799904345000, cpu=cpu, cpu_temp=51, cpu_source='Mock',
                           total=32768, available=16384, gpus=(gpu,))


def fixture(x=240, y=220, peer=None):
    layer = replace(overlay.defaults(), scale=75)
    for key in overlay.KEYS:
        layer = layer.update(key, enabled=False)
    layer = layer.update('cpu', x=x, y=y, size=30, enabled=True)
    if peer:
        # A 40 px resize ends 10–12 px from this enabled neighbour.
        # Position snapping would move the supposedly stationary opposite side.
        sy = peer[1]
        layer = layer.update('gpu', x=240, y=220+(sy*62 if sy else 56), size=20, enabled=True)
    return layer


def mouse(canvas, event_type, point):
    side = min(canvas.width(), canvas.height())-12
    pos = QPointF((canvas.width()-side)/2, (canvas.height()-side)/2) + point*(side/480)
    event = QMouseEvent(event_type, pos, canvas.mapToGlobal(pos),
                        Qt.NoButton if event_type == MOVE else Qt.LeftButton,
                        Qt.NoButton if event_type == UP else Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(canvas, event)
    app.processEvents()


def handle_point(layer, direction, opposite=False):
    box = overlay._box(layer.get('cpu'))
    factor = -.5 if opposite else .5
    return box.center() + QPointF(box.width()*direction[0], box.height()*direction[1])*factor


def target(before, direction, size):
    delta = size-before.get('cpu').size
    return handle_point(before, direction) + QPointF(5*direction[0], 1.48*direction[1])*delta


def verify(canvas, before, direction, expected=None):
    new = canvas.layer
    item = new.get('cpu')
    assert canvas.selected == 'cpu'
    assert new == before.update('cpu', x=item.x, y=item.y, size=item.size), (direction, item)
    assert 18 <= item.size <= 48
    if expected is not None:
        assert item.size == expected, (direction, expected, item)
    box = overlay._box(item)
    assert abs(box.width()-item.size*5) < 1e-6 and abs(box.height()-item.size*1.48) < 1e-6
    diff = handle_point(new, direction, True)-handle_point(before, direction, True)
    error = max(abs(diff.x()), abs(diff.y()))
    assert error <= .500001, (direction, diff, item)
    for x in (box.left(), box.right()):
        for y in (box.top(), box.bottom()):
            assert hypot(x-240, y-240) <= 226+1e-6, (direction, x, y, item)
    return error


def handles():
    c = overlay.Canvas()
    c.resize(492, 492)
    c.set_sample(sample(), 0)
    c.show()
    c.select('cpu')
    edits = []
    c.changed.connect(edits.append)
    app.processEvents()
    errors = []
    for direction in HANDLES:
        initial = fixture(peer=direction)
        c.set_layer(initial)
        edits.clear()
        start = handle_point(initial, direction)
        mouse(c, DOWN, start)
        mouse(c, UP, start)
        assert c.layer == initial and not edits
        mouse(c, DOWN, start)
        for size in (34, 40, 29, 40):
            mouse(c, MOVE, target(initial, direction, size))
            errors.append(verify(c, initial, direction, size))
            assert not edits
        preview = c.layer
        mouse(c, UP, target(initial, direction, 40))
        assert c.layer == preview and edits == [preview]
        verify(c, initial, direction, 40)
        # The new handle location must work immediately after a previous release.
        mouse(c, DOWN, handle_point(preview, direction))
        mouse(c, UP, target(preview, direction, 30))
        verify(c, preview, direction, 30)
        assert c.layer == initial and edits == [preview, initial]
    print('Eight handles, near neighbours, no-op click, continuous resize and release OK',
          'max anchor error', round(max(errors), 4))

    for direction in HANDLES:
        initial = fixture()
        c.set_layer(initial)
        edits.clear()
        mouse(c, DOWN, handle_point(initial, direction))
        for requested, expected in ((8, 18), (56, 48), (30, 30), (40, 40)):
            mouse(c, MOVE, target(initial, direction, requested))
            verify(c, initial, direction, expected)
        mouse(c, UP, target(initial, direction, 40))
        resized = c.layer
        centre = overlay._box(resized.get('cpu')).center()
        moved = centre+QPointF(13, -9)
        mouse(c, DOWN, centre)
        mouse(c, MOVE, moved)
        mouse(c, UP, moved)
        assert c.layer == resized.update('cpu', x=int(moved.x()), y=int(moved.y()))
        assert edits == [resized, c.layer]
    print('18–48 clamping, return from extremes and centre drag after resize OK')

    boundary_sizes = []
    for direction in HANDLES:
        sx, sy = direction
        initial = fixture(240+sx*100, 220 if sx else 240+sy*150)
        c.set_layer(initial)
        goal = target(initial, direction, 48)
        mouse(c, DOWN, handle_point(initial, direction))
        mouse(c, MOVE, goal)
        verify(c, initial, direction)
        mouse(c, UP, goal)
        verify(c, initial, direction)
        size = c.layer.get('cpu').size
        assert 30 < size < 48, (direction, size)
        boundary_sizes.append(size)
    c.close()
    print('Eight outward resizes preserve opposite anchors inside safe circle OK', boundary_sizes)


def dialog(live):
    direction = (1, 1)
    initial = fixture(peer=direction)
    dlg = MeterDialog(None, mode=2, layer=initial, media_title='模擬素材.png', live=live)
    sent = []
    dlg.cast.connect(lambda *event: sent.append(event))
    bg = QImage(480, 480, QImage.Format_RGB32)
    bg.fill(QColor('#182b51'))
    dlg.open()
    dlg.set_background(bg)
    dlg.present(sample(), '模擬')
    app.processEvents()
    c, panel = dlg.canvas, dlg.editor
    assert c.selected == 'cpu' and panel.snap.isChecked() and not panel.undo.isEnabled()
    start, end = handle_point(initial, direction), target(initial, direction, 40)
    for cancel in ('Escape', 'hide', 'disable'):
        mouse(c, DOWN, start)
        mouse(c, MOVE, end)
        verify(c, initial, direction, 40)
        assert panel.font_size.value() == 40, panel.font_size.value()
        if cancel == 'Escape':
            QTest.keyClick(c, Qt.Key_Escape)
        elif cancel == 'hide':
            dlg.modes.button(0).click()
            dlg.modes.button(2).click()
        else:
            c.setEnabled(False)
            c.setEnabled(True)
        mouse(c, UP, end)
        assert dlg.isVisible() and dlg.layer == initial and panel.font_size.value() == 30
        assert not panel.undo.isEnabled()
    mouse(c, DOWN, start)
    mouse(c, MOVE, target(initial, direction, 35))
    assert panel.font_size.value() == 35, panel.font_size.value()
    dlg.present(sample(56), '更新')
    dlg.set_background(bg)
    mouse(c, MOVE, end)
    preview = dlg.layer
    verify(c, initial, direction, 40)
    assert not panel.undo.isEnabled() and panel.font_size.value() == 40
    mouse(c, UP, end)
    assert dlg.layer == preview and panel.font_size.value() == 40, panel.font_size.value()
    assert panel.undo.isEnabled() and not panel.redo.isEnabled()
    panel.undo.click()
    assert dlg.layer == initial and panel.font_size.value() == 30
    assert not panel.undo.isEnabled() and panel.redo.isEnabled()
    panel.redo.click()
    assert dlg.layer == preview and panel.font_size.value() == 40
    assert not panel.redo.isEnabled() and not sent
    dlg.close()
    print('Escape/hide/disable, refresh, size field and one-step undo/redo OK', live)


def compact():
    """Integer mouse input on a small badge in the actual dialog."""
    initial = fixture().update('cpu', size=18)
    dlg = MeterDialog(None, mode=2, layer=initial, media_title='測試背景.png')
    dlg.open()
    bg = QImage(480, 480, QImage.Format_RGB32)
    bg.fill(QColor('#102438'))
    dlg.set_background(bg)
    dlg.present(sample(), '模擬')
    app.processEvents()
    c, panel = dlg.canvas, dlg.editor
    assert c.isVisible() and c.isEnabled()
    side = min(c.width(), c.height())-12
    def pixel(point):
        return (QPointF((c.width()-side)/2, (c.height()-side)/2) + point*(side/480)).toPoint()
    def drag(a, b):
        QTest.mousePress(c, Qt.LeftButton, Qt.NoModifier, pixel(a))
        QTest.mouseMove(c, pixel(b))
        QTest.mouseRelease(c, Qt.LeftButton, Qt.NoModifier, pixel(b))
        app.processEvents()
    for direction in HANDLES:
        drag(handle_point(initial, direction), target(initial, direction, 28))
        verify(c, initial, direction)
        size = c.layer.get('cpu').size
        assert abs(size-28) <= 1 and panel.font_size.value() == size, (direction, size)
        panel.undo.click()
        assert dlg.layer == initial and not panel.undo.isEnabled()
    drag(QPointF(240, 220), QPointF(255, 235))
    moved = dlg.layer.get('cpu')
    assert moved.x > 240 and moved.y > 220 and moved.size == 18
    print('Integer mouse input on minimum badge, eight handles and centre OK', c.size())
    dlg.close()


if __name__ == '__main__':
    QApplication.setAttribute(Qt.AA_DontUseNativeDialogs)
    app = QApplication([])
    app.setStyle('Fusion')
    app.setQuitOnLastWindowClosed(False)
    handles()
    dialog(False)
    dialog(True)
    compact()
    print('RESIZE UI PASS', app.devicePixelRatio())
