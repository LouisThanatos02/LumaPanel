"""Offline Windows RGB coverage. Every WinRT operation is simulated."""
import gc
from datetime import timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from weakref import ref

import windows_lights as win


def item(name='Board ARGB', key='device-PRIVATE', enabled=True):
    return SimpleNamespace(id=key, name=name, is_enabled=enabled)


def operation(result, status=1):
    return SimpleNamespace(wait=Mock(return_value=status), get_results=Mock(return_value=result),
                           cancel=Mock(), close=Mock())


class LightTests(unittest.TestCase):
    def setUp(self):
        self.api = SimpleNamespace(
            info=Mock(), lamps=Mock(), color=Mock(side_effect=lambda *arg: arg),
            status=SimpleNamespace(STARTED=0, COMPLETED=1))
        self.enterContext(patch.object(win, '_api', return_value=self.api))
        self.api.lamps.get_device_selector.return_value = 'lamp-selector'
        self.query = self.api.info.find_all_async_aqs_filter
        self.acquire = self.api.lamps.from_id_async
        self.query.return_value = operation([item()])
        self.lamp = Mock(device_id='DEVICE-private', is_connected=True, is_enabled=True,
                         is_available=True, lamp_count=20,
                         min_update_interval=timedelta(milliseconds=130))
        self.acquire.return_value = operation(self.lamp)

    def test_discovery_never_opens_devices(self):
        self.query.return_value = operation([
            item(), item('Other', 'p2', False), item('Strip', 'p3'),
            item('sTRIP', 'p4'), item(r'\\?\HID#VID_1234#PRIVATE', 'p5'),
            item('RGB #PRIVATE', 'p6'), item('keyboard', 'p7'), item('mouse', 'p7'),
            item('Header (Serial PRIVATE)', 'p8')])
        targets = win.list_targets()
        self.query.assert_called_once_with('lamp-selector')
        self.assertNotIn('PRIVATE', repr(targets))
        self.assertEqual(targets[5].title, 'RGB')
        self.assertEqual(targets[8].title, 'Header')
        self.assertEqual([i for i, t in enumerate(targets) if not t.reason], [0, 5, 8])
        for target in targets:
            if target.reason:
                with self.assertRaises(RuntimeError):
                    win.open_session(target)
        with self.assertRaises(RuntimeError):
            win.open_session(None)
        self.acquire.assert_not_called()
        self.query.return_value = operation([])
        self.assertEqual(win.list_targets(), [])

    def test_device_minimum_interval(self):
        session = win.open_session(win.list_targets()[0])
        self.assertAlmostEqual(session.interval, .13)
        session.close()

    def test_stale_target_or_identity_mismatch(self):
        selected, = win.list_targets()
        for devices in ([], [item(key='new')], [item(name='New name')],
                        [item(enabled=False)], [item(), item(key='new')]):
            self.query.return_value = operation(devices)
            with self.assertRaisesRegex(RuntimeError, '已變更'):
                win.open_session(selected)
        self.acquire.assert_not_called()
        self.query.return_value = operation([item()])
        self.lamp.device_id = 'device-other'
        with self.assertRaisesRegex(RuntimeError, '已變更'):
            win.open_session(selected)
        self.lamp.set_color.assert_not_called()

    def test_set_color_and_release(self):
        selected, = win.list_targets()
        self.query.return_value = operation([item('Another', 'extra'), item()])
        session = win.open_session(selected)
        self.assertEqual(self.query.call_count, 2)
        self.acquire.assert_called_once_with('device-PRIVATE')
        self.lamp.set_color.assert_not_called()
        self.assertEqual(self.acquire.return_value.wait.call_count, 1)
        self.acquire.return_value.close.assert_called_once_with()
        for color in ('#00f', '#FFFFFFF', 'ffaa22', '#000000\n', b'#000000', None):
            with self.assertRaises(RuntimeError):
                session.write(color)
        self.lamp.set_color.assert_not_called()
        session.write('#13a771')
        self.lamp.set_color.assert_called_once_with((255, 19, 167, 113))
        session.close()
        session.close()
        with self.assertRaises(RuntimeError):
            session.write('#000000')
        self.assertEqual(self.lamp.set_color.call_count, 1)
        self.assertTrue(self.lamp.is_enabled)
        lamp = ref(self.lamp)
        self.acquire.return_value = None
        del self.lamp
        gc.collect()
        self.assertIsNone(lamp())

    def test_interrupted_session_must_be_reopened(self):
        selected, = win.list_targets()
        for prop, value in [('is_enabled', False), ('is_connected', False),
                            ('is_available', False), ('lamp_count', 0)]:
            session = win.open_session(selected)
            before = getattr(self.lamp, prop)
            setattr(self.lamp, prop, value)
            with self.assertRaises(RuntimeError):
                session.write('#AABBCC')
            with self.assertRaises(RuntimeError):
                win.open_session(selected)
            self.assertEqual(getattr(self.lamp, prop), value)
            setattr(self.lamp, prop, before)
            with self.assertRaisesRegex(RuntimeError, '已停止'):
                session.write('#AABBCC')
        self.lamp.set_color.assert_not_called()
        session = win.open_session(selected)
        self.lamp.set_color.side_effect = OSError('SECRET')
        with self.assertRaisesRegex(RuntimeError, '無法送出燈色') as exc:
            session.write('#112233')
        self.assertNotIn('SECRET', str(exc.exception))
        with self.assertRaisesRegex(RuntimeError, '已停止'):
            session.check()

    def test_timeout_failure_and_null_result(self):
        selected, = win.list_targets()
        self.acquire.return_value = operation(None)
        with self.assertRaisesRegex(RuntimeError, '前景'):
            win.open_session(selected)
        pending = operation(self.lamp, status=0)
        self.acquire.return_value = pending
        with self.assertRaisesRegex(RuntimeError, '逾時'):
            win.open_session(selected)
        pending.cancel.assert_called_once_with()
        self.assertTrue(0 < pending.wait.call_args.args[0] <= 3)
        pending.get_results.assert_not_called()
        self.query.return_value = operation(None, status=0)
        with self.assertRaisesRegex(RuntimeError, '逾時'):
            win.list_targets()
        self.query.return_value.cancel.assert_called_once_with()
        self.query.return_value = operation(None, status=3)
        self.query.return_value.get_results.side_effect = OSError('PRIVATE')
        with self.assertRaisesRegex(RuntimeError, '無法列出') as exc:
            win.list_targets()
        self.assertNotIn('PRIVATE', str(exc.exception))
        self.query.return_value.get_results.assert_not_called()
        self.query.return_value.close.assert_called_once_with()
        self.query.return_value = operation(None)
        self.query.return_value.get_results.side_effect = OSError('PRIVATE')
        with self.assertRaisesRegex(RuntimeError, '無法列出') as exc:
            win.list_targets()
        self.assertNotIn('PRIVATE', str(exc.exception))
        self.query.return_value.close.assert_called_once_with()
        self.lamp.set_color.assert_not_called()


if __name__ == '__main__':
    unittest.main()
