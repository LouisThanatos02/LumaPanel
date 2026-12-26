"""Offline Windows identity, availability and tray tests. No hardware, setup or network."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch, Mock
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
import light_engine as le
import light_identity as identity
import lighting_ui
import windows_lights


def wait(predicate):
    end = monotonic() + 5
    while not predicate() and monotonic() < end:
        QTest.qWait(20)
    assert predicate(), 'Timed out'


def registration():
    manifest = Path(__file__).resolve().parents[1]/'docs'/'lighting-manifest.xml'
    raw = manifest.read_text(encoding='utf-8')
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        copy = folder/'AppxManifest.xml'
        copy.write_text(raw, 'utf8')
        with patch.object(identity,'package_root',return_value=None):
            assert not identity.ambient_supported() and identity.data_root(folder) == folder
        with patch.object(identity,'package_root',return_value=folder), \
                patch.object(sys,'getwindowsversion',return_value=SimpleNamespace(build=26100),create=True), \
                patch.dict(os.environ, LOCALAPPDATA=temp):
            assert identity.ambient_supported()
            assert identity.data_root(None) == folder/'LumaPanel'
            for token in ['com.microsoft.windows.lighting','LouisThanatos02.LumaPanel',
                          'Id="LumaPanel"', 'windows.appExtension', 'LumaPanel.exe']:
                copy.write_text(raw.replace(token,'Other'), 'utf8')
                assert not identity.ambient_supported()
            copy.write_text('<invalid', 'utf8')
            assert not identity.ambient_supported()


def check_tray():
    host = QWidget()
    host.tray = Mock()
    host.background = Mock()
    host.show()
    engine = le.Controller(host)
    board = windows_lights.Target('Demo','',b'target')
    raw = Mock(lamp_count=1,is_enabled=True,is_available=True,is_connected=True,min_update_interval=None)
    lamp = windows_lights.Session(raw, lambda *args:args)
    with patch.object(identity,'ambient_supported',return_value=False) as eligible, \
            patch.object(lighting_ui.lighting,'signal_ready',return_value=False), \
            patch.object(windows_lights,'open_session',return_value=lamp) as open_lamp, \
            patch.object(windows_lights,'list_targets',return_value=[board]), \
            patch.object(lighting_ui.LightingDialog,'_confirm',return_value=True) as confirm:
        dialog = lighting_ui.LightingDialog(host,None,{},engine)
        dialog.show()
        assert not dialog.background.isEnabled() and not dialog.background.isChecked()
        try:
            engine.start(le.Program('windows',board,'solid',background=True))
        except RuntimeError:
            pass
        else:
            raise AssertionError('Unregistered app must stay foreground-only')
        assert not open_lamp.called
        dialog.reject()
        eligible.return_value = True
        dialog = lighting_ui.LightingDialog(host,None,{},engine)
        dialog.show()
        try:
            dialog.scan.click()
            wait(lambda:not dialog.worker)
            assert dialog.background.isEnabled() and dialog.background.isChecked()
            dialog.target.setCurrentIndex(0)
            dialog.code.setText('#FF8000')
            dialog.apply.click()
            wait(lambda:engine.color)
            assert '系統匣' in confirm.call_args.args[0]
            assert dialog.to_tray.isVisible()
            dialog.to_tray.click()
            host.background.assert_called_once()
            engine._foreground(Qt.ApplicationInactive)
            assert engine.active
            engine.set_brightness(50)
            wait(lambda:raw.set_color.call_args.args[0]==(255,128,64,0))
            raw.is_available = False
            wait(lambda:'等待' in engine.message)
            sent = raw.set_color.call_count
            QTest.qWait(700)
            assert engine.active and raw.set_color.call_count == sent
            raw.is_available = True
            wait(lambda:raw.set_color.call_count > sent)
            assert open_lamp.call_count == 1
            raw.is_connected = False
            wait(lambda:not engine.active)
            assert engine.error and lamp._lamp is None
            assert open_lamp.call_count == 1
        finally:
            engine.stop()
            wait(lambda:not engine.active)
            host.close()


def effects():
    colors = ('#0000FF','#00FF00','#FF0000')
    assert le.effect(le.Program('preview',None,'gradient',colors=colors),0) == colors[0]
    host = QWidget()
    engine = le.Controller(host)
    sensor = SimpleNamespace(reason='')
    with patch.object(le.temperature_light,'Sampler') as temp, patch.object(le.ambient_media,'Sampler') as media:
        try:
            temp.return_value.read.return_value = '#010203'
            temp.return_value.temperature = 60
            engine.start(le.Program('preview',None,'temperature',sensor=sensor,colors=colors,timer=1))
            wait(lambda:engine.color)
            assert engine.color == '#00FF00' and engine.worker.remaining()==1
            engine.worker.deadline = monotonic() - 1
            wait(lambda:not engine.active)
            assert '定時' in engine.message and not engine.error
            temp.return_value.close.assert_called_once()
            media.return_value.read.return_value = '#FF0000'
            engine.start(le.Program('preview',None,'media',saturation=0),le.Picture(object(),monotonic()))
            wait(lambda:engine.color)
            assert engine.color == '#FFFFFF'
        finally:
            engine.stop()
            wait(lambda:not engine.active)
            host.close()


if __name__ == '__main__':
    app = QApplication([])
    registration()
    check_tray()
    effects()
    print('PASS registered and portable modes, tray, priority, disconnect, effects and timer')
