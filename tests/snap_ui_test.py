"""Offscreen drag acceptance for the 480 px overlay. Synthetic data only."""
import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, os.environ.get('PYTHONPATH',str(Path.cwd())))
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox
import overlay
from meter_ui import MeterDialog


def fixture(anchor=True):
    layer = overlay.defaults()
    for key in overlay.KEYS:
        layer = layer.update(key, enabled=False)
    # Different widths and fractional half-extents. Off-centre on both axes.
    layer = layer.update('cpu', x=225, y=219, enabled=anchor, size=20)
    return layer.update('power', x=275, y=339, enabled=True, size=23)


def sample(power=160):
    card = SimpleNamespace(name='Test GPU', util=12, used=1024, total=8192,
                           temperature=54, power=power)
    return SimpleNamespace(stamp=1799904345000, cpu=33.5, cpu_temp=58,
                           cpu_source='Mock CPU', available=8192, total=16384, gpus=(card,))


def at(canvas, xy):
    side = min(canvas.width(), canvas.height()) - 12
    return QPointF((canvas.width()-side)/2 + xy[0]*side/480,
                   (canvas.height()-side)/2 + xy[1]*side/480)


def mouse(canvas, kind, xy, modifiers=Qt.NoModifier):
    local = at(canvas, xy)
    event = QMouseEvent(kind, local, canvas.mapToGlobal(local),
                        Qt.NoButton if kind == MOVE else Qt.LeftButton,
                        Qt.NoButton if kind == UP else Qt.LeftButton, modifiers)
    QApplication.sendEvent(canvas, event)
    app.processEvents()


DOWN, MOVE, UP = QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease
START = (275, 339)
FAR = (305, 315)
# Anchor centre (225,219), widths 100 and 126.5, heights 29.6 and 34.04.
# Gaps ~12 and ~4. Aim 3 px off centre including competing nearby edge guides.
NEAR = {'left': (100, 222), 'right': (350, 216), 'top': (228, 175), 'bottom': (222, 263)}
INNER = {'left': (108, 216), 'right': (342, 222), 'top': (222, 183), 'bottom': (228, 255)}


def invariant(layer, before):
    moving = layer.get('power')
    assert before.update('power', x=moving.x, y=moving.y) == layer, layer
    for item in layer.items:
        if item.enabled:
            r = overlay._box(item)
            for x in (r.left(), r.right()):
                for y in (r.top(), r.bottom()):
                    assert math.hypot(x-240, y-240) <= 226 + 1e-6, (item, x, y)


def snapped(layer, before, direction):
    invariant(layer, before)
    a, b = map(overlay._box, (layer.get('cpu'), layer.get('power')))
    gap, offset = {
        'left': (a.left()-b.right(), a.center().y()-b.center().y()),
        'right': (b.left()-a.right(), a.center().y()-b.center().y()),
        'top': (a.top()-b.bottom(), a.center().x()-b.center().x()),
        'bottom': (b.top()-a.bottom(), a.center().x()-b.center().x()),
    }[direction]
    assert abs(gap-8) <= .500001 and abs(offset) <= .5, (direction, gap, offset, a, b)
    return round(gap, 3)


def free(layer, before, expected):
    invariant(layer, before)
    item = layer.get('power')
    assert (item.x, item.y) == expected, (item, expected)


def directions():
    c = overlay.Canvas()
    c.resize(492, 492)
    c.set_sample(sample(), 0)
    edits = []
    c.changed.connect(edits.append)
    c.show()
    app.processEvents()
    initial = fixture()
    gaps = {}
    for direction, goal in NEAR.items():
        c.set_layer(initial)
        edits.clear()
        mouse(c, DOWN, START)
        assert c.selected == 'power'
        mouse(c, MOVE, goal)
        snapped(c.layer, initial, direction)
        mouse(c, MOVE, INNER[direction])
        snapped(c.layer, initial, direction)
        mouse(c, MOVE, FAR)
        free(c.layer, initial, FAR)
        mouse(c, MOVE, goal)
        preview = c.layer
        gaps[direction] = snapped(preview, initial, direction)
        assert not edits
        mouse(c, UP, goal)
        assert c.layer == preview and edits == [preview]
        # Arrow keys must allow a final manual adjustment even beside a snap point.
        moved = c.layer.get('power')
        QTest.keyClick(c, Qt.Key_Right)
        free(c.layer, preview, (moved.x+1, moved.y))
    equal_height = initial.update('power', size=20)
    for direction, goal in (('left', (108, 222)), ('right', (342, 216))):
        c.set_layer(equal_height)
        mouse(c, DOWN, START)
        mouse(c, MOVE, goal)
        mouse(c, UP, goal)
        snapped(c.layer, equal_height, direction)
    print('Four sides, centre alignment, detach/re-enter, one commit and arrows OK', gaps)

    for alt, enabled in ((True, True), (False, False)):
        before = fixture(enabled)
        c.set_layer(before)
        edits.clear()
        goal = NEAR['right']
        mouse(c, DOWN, START)
        if alt:
            mouse(c, MOVE, goal)
            snapped(c.layer, before, 'right')
            QTest.keyPress(c, Qt.Key_Alt)
            free(c.layer, before, goal)
            QTest.keyRelease(c, Qt.Key_Alt)
            snapped(c.layer, before, 'right')
        mod = Qt.AltModifier if alt else Qt.NoModifier
        mouse(c, MOVE, goal, mod)
        free(c.layer, before, goal)
        mouse(c, UP, goal, mod)
        free(c.layer, before, goal)
        assert edits == [c.layer]
        # A later selection click without any drag must not change the position.
        mouse(c, DOWN, goal)
        mouse(c, UP, goal)
        free(c.layer, before, goal)
        assert len(edits) == 1
    print('Alt during drag and release, disabled anchor, click-only selection OK')

    for cancel, restore in ((c.hide, c.show),
                            (lambda: c.setEnabled(False), lambda: c.setEnabled(True))):
        c.set_layer(initial)
        edits.clear()
        mouse(c, DOWN, START)
        mouse(c, MOVE, NEAR['bottom'])
        snapped(c.layer, initial, 'bottom')
        cancel()
        restore()
        app.processEvents()
        mouse(c, UP, NEAR['bottom'])
        assert not edits and c.layer == initial
    print('Hide and disable during drag discard preview and ignore late release OK')

    for goal in ((406, 220), (6, 6), (474, 6), (6, 474), (474, 474)):
        edge = initial.update('cpu', x=290)
        c.set_layer(edge)
        mouse(c, DOWN, START)
        mouse(c, MOVE, goal)
        invariant(c.layer, edge)
        mouse(c, UP, goal)
        invariant(c.layer, edge)
        assert c.layer != edge
    c.close()
    print('Unsafe neighbour position and four corner drags remain in safe circle OK')


def dialog(live):
    before = fixture()
    dlg = MeterDialog(None, mode=2, layer=before, media_title='測試背景.png', live=live)
    sent = []
    dlg.cast.connect(lambda *args: sent.append(args))
    dlg.open()
    bg = QImage(480, 480, QImage.Format_RGB32)
    bg.fill(QColor('#182536'))
    dlg.set_background(bg)
    dlg.present(sample(), '測試')
    app.processEvents()
    c, panel = dlg.canvas, dlg.editor
    assert isinstance(panel.snap, QCheckBox)
    assert panel.snap.isChecked() and panel.snap.isVisible() and panel.snap.isEnabled()
    assert dlg.layer == before and not panel.undo.isEnabled()
    # Real integer widget coordinates in the resized dialog, including DPI scaling.
    press, goal = [at(c, xy).toPoint() for xy in (START, NEAR['top'])]
    def drag():
        QTest.mousePress(c, Qt.LeftButton, Qt.NoModifier, press)
        QTest.mouseMove(c, goal)
        app.processEvents()
    def release():
        QTest.mouseRelease(c, Qt.LeftButton, Qt.NoModifier, goal)
        app.processEvents()

    drag()
    snapped(dlg.layer, before, 'top')
    QTest.keyClick(c, Qt.Key_Escape)
    release()
    assert dlg.isVisible() and dlg.layer == before and not panel.undo.isEnabled()
    QTest.mouseClick(panel.snap, Qt.LeftButton, Qt.NoModifier, QPoint(8, panel.snap.height()//2))
    assert not panel.snap.isChecked() and not panel.undo.isEnabled()
    drag()
    release()
    scale = 480/(min(c.width(), c.height())-12)
    expected = (START[0]+round((goal.x()-press.x())*scale),
                START[1]+round((goal.y()-press.y())*scale))
    free(dlg.layer, before, expected)
    panel.undo.click()
    assert dlg.layer == before and not panel.undo.isEnabled()
    panel.snap.click()
    assert panel.snap.isChecked() and not panel.undo.isEnabled()
    drag()
    preview = dlg.layer
    snapped(preview, before, 'top')
    dlg.present(sample(175), '更新')
    dlg.set_background(bg)
    app.processEvents()
    assert dlg.layer == preview and not panel.undo.isEnabled()
    release()
    assert dlg.layer == preview and panel.undo.isEnabled() and not panel.redo.isEnabled()
    panel.undo.click()
    assert dlg.layer == before and not panel.undo.isEnabled() and panel.redo.isEnabled()
    panel.redo.click()
    assert dlg.layer == preview and not panel.redo.isEnabled()
    assert panel.selector.currentData() == 'power' and not sent
    dlg.close()
    print('Dialog checkbox, Escape, telemetry refresh, one-step undo/redo OK', live, c.size())


if __name__ == '__main__':
    QApplication.setAttribute(Qt.AA_DontUseNativeDialogs)
    app = QApplication([])
    app.setStyle('Fusion')
    app.setQuitOnLastWindowClosed(False)
    directions()
    dialog(False)
    dialog(True)
    print('SNAP UI PASS', app.devicePixelRatio())
