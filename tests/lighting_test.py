"""Offline lighting tests. No desktop link, real device, panel or server is used."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
import os
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget
import lighting
from lighting_ui import LightingDialog
import media
import rgb_zone


def wait_idle(d):
    until = time.monotonic() + 5
    while d.worker is not None and time.monotonic() < until:
        QTest.qWait(20)
    assert d.worker is None


def test_colors():
    assert lighting.scaled_color('#02ff00', 50) == '#018000'
    for bad in ('#00BBA', '#11223300', 'red', '#123456?x', None):
        try:
            lighting.scaled_color(bad, 30)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)
    with patch.object(lighting, 'signal_ready', return_value=True), \
            patch.object(lighting.QDesktopServices, 'openUrl', return_value=True) as launch:
        lighting.send_signal('breathe', '#45aBcD', 42)
        link = launch.call_args.args[0]
        assert link.isValid() and link.toEncoded().data() == (
            b'signalrgb://effect/apply/Solid%20Color?breathe=true&color=%2345ABCD&speed=42')
        assert 'color=%23000000' in lighting.signal_url('off')
        assert 'breathe=false' in lighting.signal_url('solid')
        assert lighting.signal_url('rainbow').endswith('Rainbow?vertical=false')
        assert lighting.signal_url('devices') == 'signalrgb://view/devices'
        for invalid in ('unknown', 'solid?abc', 'devices#'):
            try:
                lighting.send_signal(invalid)
            except ValueError:
                pass
            else:
                raise AssertionError('unexpected app link')
        assert launch.call_count == 1
        launch.return_value = False
        try:
            lighting.send_signal('solid')
        except RuntimeError:
            pass
        else:
            raise AssertionError('Windows declined the request')
    with patch.object(lighting, 'signal_ready', return_value=False), \
            patch.object(lighting.QDesktopServices, 'openUrl') as launch:
        try:
            lighting.send_signal('solid')
        except RuntimeError:
            pass
        assert not launch.called


def sample():
    img = QImage(640, 320, QImage.Format_ARGB32)
    img.fill(QColor('#32AABB'))
    with QPainter(img) as p:
        p.fillRect(320, 0, 320, 320, QColor('#FF6622'))
    preview = SimpleNamespace(clip=SimpleNamespace(width=640, height=320), frame=img,
                              view=media.View(x=-999))
    original = replace(preview.view)
    snap = lighting.snapshot(preview)
    assert preview.view == original
    assert snap.pixelColor(0, 0).alpha() == 0
    assert lighting.palette(snap) == ['#FF6622']
    assert lighting.palette(lighting.snapshot(None)) == []
    return preview


def dialog_cases(app):
    parent = QWidget()
    parent.show()
    saved = {}
    preview = sample()
    zone = rgb_zone.Zone('Controller · Fans · 12 LED', '', 1, 0, 12, b'foo')
    bad = replace(zone, title='Not available', reason='請先切換到 Direct')
    with patch.object(lighting, 'signal_ready', return_value=False) as installed, \
            patch.object(lighting, 'send_signal') as send, \
            patch.object(rgb_zone, 'list_zones', return_value=[bad, zone]) as scan, \
            patch.object(rgb_zone, 'apply') as paint:
        d = LightingDialog(parent, preview, saved)
        d.show()
        app.processEvents()
        assert d.windows.isChecked() and not d.apply.isEnabled()
        d.sync.click()
        assert not d.apply.isEnabled() and not d.devices.isEnabled()
        opened = []
        def read_help():
            info = QApplication.activeModalWidget()
            if isinstance(info, QDialog) and info is not d:
                opened.append(info.windowTitle())
                info.reject()
        QTimer.singleShot(15, read_help)
        d.hub.click()
        assert opened == ['TUF 控制器與集線器'] and not send.called
        installed.return_value = True
        d.detect.click()
        assert d.apply.isEnabled()
        d.styles['rainbow'].click()
        assert not d.code.isEnabled() and d.ring.clock.isActive()
        QTest.mouseClick(d.ring, Qt.LeftButton, Qt.NoModifier, QPoint(108,108))
        assert d.mode == 'solid' and d.code.text() == '#FF6622'
        assert not d.ring.clock.isActive()
        for bad_color in ('xx11223', '#FF34', '#11223344', '##00AAFF', ''):
            d.code.setText(bad_color)
            assert not d.apply.isEnabled()
        d.code.setText('3366cc')
        d.level.setValue(50)
        d.styles['breathe'].click()
        d.speed.setValue(57)
        assert d.output == '#1A3366' and d.apply.isEnabled()
        assert not scan.called and not paint.called and not send.called and not saved
        # Cancel the actual confirmation, including default keyboard focus.
        def cancel():
            prompt = QApplication.activeModalWidget()
            if isinstance(prompt, QMessageBox):
                prompt.defaultButton().click()
        QTimer.singleShot(10, cancel)
        d.apply.click()
        assert not send.called and not saved
        with patch.object(d, '_confirm', return_value=True):
            d.apply.click()
        send.assert_called_once_with('breathe', '#1A3366', 57)
        assert saved['color'] == '#3366CC' and not saved['zoned']
        d.single.click()
        assert d.mode == 'solid' and not d.apply.isEnabled() and not scan.called
        d.refresh.click()
        assert d.worker is not None and not d.apply.isEnabled()
        d.reject()
        assert d.isVisible()
        wait_idle(d)
        assert scan.call_count == 1 and d.zone.currentIndex() == -1
        d.zone.setCurrentIndex(0)
        assert not d.apply.isEnabled() and 'Direct' in d.notice.text()
        d.zone.setCurrentIndex(1)
        assert d.apply.isEnabled() and not d.styles['rainbow'].isEnabled()
        with patch.object(d, '_confirm', return_value=False):
            d.apply.click()
        assert not paint.called
        with patch.object(d, '_confirm', return_value=True):
            d.apply.click()
        wait_idle(d)
        paint.assert_called_once_with(zone, '#1A3366')
        assert saved['zoned'] and d.apply.isEnabled()
        d.styles['off'].click()
        paint.side_effect = RuntimeError('目標已變更')
        with patch.object(d, '_confirm', return_value=True):
            d.apply.click()
        wait_idle(d)
        assert paint.call_count == 2 and paint.call_args.args == (zone, '#000000')
        assert not d.apply.isEnabled() and d.zone.count() == 0
        assert '目標已變更' in d.notice.text()
        scan.side_effect = RuntimeError('已離線')
        d.refresh.click()
        wait_idle(d)
        assert '已離線' in d.notice.text() and not d.apply.isEnabled()
        d.reject()
        again = LightingDialog(parent, None, saved)
        again.show()
        app.processEvents()
        assert again.zoned and not again.ring.show_frame and not again.apply.isEnabled()
        assert scan.call_count == 2 and paint.call_count == 2 and send.call_count == 1
        again.reject()
        parent.close()


if __name__ == '__main__':
    app = QApplication([])
    test_colors()
    dialog_cases(app)
    print('PASS RGB crop, URL, explicit consent, no auto apply, offline and changed targets')
