"""Mock provider selection, Windows counters, and the optional driver. No live sensors."""
from pathlib import Path
import os
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import standalone as st


class WindowsTest(unittest.TestCase):
    def setUp(self):
        base = Path.cwd()/'mock-root'
        self.home = base/'ChatGPT-Parallel'/'ArgusMonitor'
        self.driver = base/'System32'/'nvidia-smi.exe'
        self.files = set()
        self.enterContext(patch.dict(os.environ, {'LOCALAPPDATA': str(base), 'SystemRoot': str(base)}))
        self.enterContext(patch.object(Path, 'is_file', autospec=True, side_effect=lambda p:p in self.files))
        self.argus = self.enterContext(patch.object(st.telemetry, 'ArgusSource'))
        self.enterContext(patch.object(st.subprocess, 'Popen', side_effect=AssertionError('no subprocess')))
        self.query = self.enterContext(patch.object(st.subprocess, 'run', return_value=NS(
            returncode=0, stdout=b'"GPU, One", 33, 1024, 8192, 51, 123.45\nGPU 2, 0, 0, 4096, N/A, 0\n')))
        self.sensor = self.enterContext(patch.object(st.cpu_sensor, 'read', return_value=None))
        self.now = 100.
        self.enterContext(patch.object(st, 'time', NS(monotonic=lambda:self.now, time=lambda:1700000000+self.now)))
        self.counters = (4_000_000_000, 7_000_000_000, 3_000_000_000)
        def times(*out):
            for ptr, val in zip(out, self.counters):
                ptr._obj.value = val
            return 1
        def memory(ptr):
            self.assertEqual(ptr._obj.length, 64)
            ptr._obj.physical = 16*1024**3
            ptr._obj.available = 5*1024**3
            return 1
        self.kernel = NS(GetSystemTimes=Mock(side_effect=times), GlobalMemoryStatusEx=Mock(side_effect=memory))
        self.enterContext(patch.object(st.ctypes, 'windll', NS(kernel32=self.kernel), create=True))
        self.source = st.source()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.source.close()
        self.join()

    def join(self):
        probe = self.source._probe
        if probe and probe.ident is not None:
            probe.join(3)
            self.assertFalse(probe.is_alive())

    def start(self):
        try:
            self.source.read()
        except ValueError as exc:
            self.assertIn('正在取得 Windows', str(exc))
        self.join()

    def test_source(self):
        self.assertIsInstance(self.source, st.WindowsSource)
        for name in ('Worker.ps1', 'sample.json'):
            self.files = {self.home/name}
            self.assertIs(st.source(), self.argus.return_value)
        self.assertEqual(self.argus.call_count, 2)
        self.files = {self.home/'unrelated.txt'}
        self.assertIsInstance(st.source(), st.WindowsSource)

    def test_memory_cpu_and_thermometer(self):
        self.start()
        self.now += 1
        self.counters = (4_000_000_030, 7_000_000_050, 3_000_000_050)
        self.sensor.return_value = 64.25
        s = self.source.read()
        self.assertEqual((s.stamp, s.provider), (1700000101000, 'Windows'))
        self.assertEqual((s.cpu, s.available, s.total, s.gpus), (70., 5120., 16384., ()))
        self.assertEqual((s.cpu_temp, s.cpu_source), (64.25, st.cpu_sensor.SOURCE))
        self.sensor.return_value = None
        s = self.source.read()
        self.assertEqual((s.cpu, s.cpu_temp, s.cpu_source), (None, None, ''))
        self.assertEqual(st._cpu((1, 1, 0), (1, 3, 1)), 100.)
        self.assertEqual(st._cpu((1, 1, 0), (2, 2, 0)), 0.)
        for after in ((1, 1, 0), (0, 1, 1), (4, 2, 0)):
            self.assertIsNone(st._cpu((1, 1, 0), after))
        self.kernel.GetSystemTimes.side_effect = OSError()
        self.kernel.GlobalMemoryStatusEx.side_effect = OSError()
        with self.assertRaisesRegex(ValueError, '沒有可用'):
            self.source.read()
        self.source.close()
        with self.assertRaisesRegex(ValueError, '停止'):
            self.source.read()
        self.query.assert_not_called()

    def test_cards(self):
        self.files.add(self.driver)
        self.start()
        self.now += .3
        for _ in range(10):
            s = self.source.read()
        self.query.assert_called_once()
        args, kwargs = self.query.call_args
        self.assertEqual(args[0][0], str(self.driver))
        self.assertEqual(kwargs['creationflags'], getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertLessEqual(kwargs['timeout'], 2)
        self.assertFalse(kwargs.get('shell'))
        self.assertEqual(s.gpus, (st.telemetry.Card('GPU, One', 33, 1024, 8192, 51, 123.45),
                                  st.telemetry.Card('GPU 2', 0, 0, 4096, None, 0)))
        self.query.return_value = NS(returncode=0, stdout=b'GPU, 101, 8193, 8192, 400, NaN\n')
        self.assertEqual(st._cards(), (st.telemetry.Card('GPU', None, None, 8192),))
        for bad in (b'', b'GPU,1,2,3,4', b'x'*65537):
            self.query.return_value = NS(returncode=0, stdout=bad)
            self.assertEqual(st._cards(), ())

    def test_async_and_expiry(self):
        self.files.add(self.driver)
        self.start()
        entered, release = threading.Event(), threading.Event()
        def slow(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise TimeoutError('blocked reader')
            raise subprocess.TimeoutExpired('mock', 1.8)
        self.query.side_effect = slow
        try:
            self.now += 1
            self.assertEqual(len(self.source.read().gpus), 2)
            self.assertTrue(entered.wait(.4))
            self.now += 3.1
            s = self.source.read()
            self.assertEqual((s.gpus, s.available), ((), 5120.))
            self.assertTrue(self.source._probe.is_alive())
            self.assertEqual(self.query.call_count, 2)
        finally:
            release.set()
        self.join()
        self.now += 9
        self.assertFalse(self.source.read().gpus)
        self.assertEqual(self.query.call_count, 2)
        self.now += 2
        self.source.read()
        self.join()
        self.assertEqual(self.query.call_count, 3)

    def test_first_probe_pending_and_close(self):
        self.files.add(self.driver)
        release = threading.Event()
        def slow(*args, **kwargs):
            if not release.wait(2):
                raise TimeoutError('blocked reader')
            return self.query.return_value
        self.query.side_effect = slow
        try:
            with self.assertRaisesRegex(ValueError, '正在取得 Windows'):
                self.source.read()
            self.now += 1
            self.counters = (4_000_000_030, 7_000_000_050, 3_000_000_050)
            s = self.source.read()
            self.assertEqual((s.cpu, s.gpus, s.available), (70., (), 5120.))
            self.source.close()
        finally:
            release.set()
        self.join()
        self.assertIsNone(self.source._latest)
        self.query.assert_called_once()


if __name__ == '__main__':
    unittest.main(verbosity=2)
