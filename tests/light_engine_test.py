"""Offline integration checks. Mock every lamp, SDK and temperature operation."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock, patch
from contextlib import ExitStack

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

import ambient_media
import aura_lights
import light_engine as le
import lighting_ui
import media
import temperature_light as temp
import windows_lights


def wait(test, timeout=4):
    end = monotonic()+timeout
    while not test() and monotonic() < end:
        QTest.qWait(15)
    assert test(), 'timeout'


def idle(dialog):
    wait(lambda:dialog.worker is None and not dialog.engine.active)


class SimulatedLamp:
    interval = .12

    def __init__(self):
        self.thread = get_ident()
        self.colors = []
        self.closed = False

    def write(self, color):
        assert self.thread == get_ident() and not self.closed
        self.colors.append(color)

    def close(self):
        assert self.thread == get_ident()
        self.closed = True


def panel():
    board = windows_lights.Target('ARGB board', '', b'test')
    invalid = windows_lights.Target('Duplicate', '請重新選擇', b'bad')
    aura = aura_lights.Target('Aura board', '')
    cpu = temp.Target('CPU', '', -1, 'fake', 'fake')
    with ExitStack() as stack:
        def mock(obj, name, **kwargs):
            return stack.enter_context(patch.object(obj, name, **kwargs))
        mock(lighting_ui.lighting, 'signal_ready', return_value=False)
        old = mock(lighting_ui.lighting, 'send_signal', side_effect=AssertionError)
        zones = mock(lighting_ui.rgb_zone, 'apply', side_effect=AssertionError)
        seen = mock(windows_lights, 'list_targets', return_value=[invalid,board])
        lamps = []
        def create(_):
            assert get_ident() != main_thread
            lamps.append(SimulatedLamp())
            return lamps[-1]
        start = mock(windows_lights, 'open_session', side_effect=create)
        mock(aura_lights, 'list_targets', return_value=[aura])
        fallback = mock(aura_lights, 'open_session', side_effect=create)
        sensors = mock(temp, 'list_targets', return_value=[cpu])
        thermal = mock(temp, 'Sampler')
        thermal.return_value.temperature = 55.
        thermal.return_value.read.return_value = '#21BBAA'
        host = QWidget()
        host.show()
        engine = le.Controller(host)
        folder = Path(stack.enter_context(TemporaryDirectory()))
        image = QImage(100,100,QImage.Format_RGB32)
        image.fill(QColor('#5599BB'))
        src = folder/'color.png'
        assert image.save(str(src))
        preview = SimpleNamespace(clip=media.load(src),view=media.View(),frame=image)
        saved = {}
        d = lighting_ui.LightingDialog(host,preview,saved,engine)
        d.show()
        confirm = mock(d,'_confirm', return_value=False)
        try:
            assert d.windows.isChecked() and not d.apply.isEnabled()
            assert not (seen.called or sensors.called or lamps)
            d.styles['media'].click()
            d.trial.click()
            wait(lambda:engine.color)
            assert engine.color == '#5599BB' and not lamps and not seen.called
            assert not d.scan.isEnabled() and d.halt.isEnabled()
            d.halt.click()
            idle(d)
            d.scan.click()
            idle(d)
            assert d.target.currentIndex() == -1 and not lamps
            d.target.setCurrentIndex(0)
            assert not d.apply.isEnabled()
            d.target.setCurrentIndex(1)
            assert d.apply.isEnabled()
            d.apply.click()
            assert confirm.called and not start.called
            confirm.return_value = True
            d.styles['temperature'].click()
            assert not d.apply.isEnabled() and not d.trial.isEnabled()
            d.query.click()
            idle(d)
            assert sensors.called and d.sensor.currentIndex() == -1 and not thermal.called
            d.sensor.setCurrentIndex(0)
            d.low.setValue(100)
            assert not d.apply.isEnabled()
            d.low.setValue(30)
            d.apply.click()
            wait(lambda:engine.color)
            assert lamps[0].colors == ['#21BBAA'] and engine.detail == '55.0 °C'
            thermal.assert_called_once_with(cpu,30,80)
            engine._foreground(Qt.ApplicationInactive)
            idle(d)
            assert lamps[0].closed and '前景' in engine.message
            thermal.return_value.close.assert_called_once()
            d.aura.click()
            assert d.target.count() == 0
            d.scan.click()
            idle(d)
            d.target.setCurrentIndex(0)
            d.styles['off'].click()
            d.apply.click()
            wait(lambda:engine.color)
            assert '全部 Aura' in confirm.call_args.args[0]
            assert fallback.called and lamps[1].colors == ['#000000']
            engine._foreground(Qt.ApplicationInactive)
            assert engine.active
            d.reject()
            QTest.qWait(25)
            assert engine.active
            engine.stop()
            wait(lambda:not engine.active)
            assert lamps[1].closed and not old.called and not zones.called

            # No output on missing sensor, even after confirmation.
            thermal.return_value.read.side_effect = RuntimeError('來源已失效')
            engine.start(le.Program('windows',board,'temperature',sensor=cpu))
            wait(lambda:not engine.active)
            assert len(lamps) == 2 and engine.error and '失效' in engine.message

            # A late open after cancellation must close without a single write.
            called, resume = Event(), Event()
            def late(target):
                lamp = create(target)
                called.set()
                assert resume.wait(2)
                return lamp
            start.side_effect = late
            engine.start(le.Program('windows',board,'solid'))
            wait(called.is_set)
            engine.stop()
            resume.set()
            wait(lambda:not engine.active)
            assert not lamps[-1].colors and lamps[-1].closed

            # Preview mode follows changes to a cast, never opening a lamp.
            import hashlib
            digest = lambda path: hashlib.sha256(path.read_bytes()).digest()
            engine.cast(src, digest(src))
            engine.start(le.Program('preview',None,'media',follow_cast=True))
            wait(lambda:engine.color == '#5599BB')
            other = folder/'next.png'
            image.fill(QColor('#994411'))
            assert image.save(str(other))
            engine.cast(other,digest(other))
            wait(lambda:engine.color == '#994411')
            engine.cast()
            wait(lambda:not engine.active)
            assert len(lamps) == 3
            for key in ('solid','rainbow','breathe','off'):
                assert QColor(le.effect(le.Program('preview',None,key),3.0)).isValid()
        finally:
            engine.stop()
            wait(lambda:not engine.active)
            host.close()
    print('PASS native controls, preview, explicit target, loss, handoff, cancel, cast switch')


if __name__ == '__main__':
    app = QApplication([])
    main_thread = get_ident()
    panel()
