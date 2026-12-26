"""Windows counters and optional asynchronous NVIDIA readings for standalone use."""
import ctypes
import subprocess
import threading
import time

import cpu_sensor
import telemetry


def source():
    """Keep the existing provider authoritative even if its last sample is stale."""
    base = telemetry._path('LOCALAPPDATA', 'ChatGPT-Parallel', 'ArgusMonitor')
    if base and any((base / name).is_file() for name in ('Worker.ps1', 'sample.json')):
        return telemetry.ArgusSource()
    return WindowsSource()


def _times():
    # GetSystemTimes returns three FILETIME counters. Kernel time includes idle.
    idle, kernel, user = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
    try:
        if ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return idle.value, kernel.value, user.value
    except (AttributeError, OSError):
        pass
    return None


def _cpu(before, after):
    if before is None or after is None:
        return None
    idle, kernel, user = (new-old for old, new in zip(before, after))
    total = kernel + user
    if not (0 <= idle <= kernel and user >= 0 and total > 0):
        return None
    return 100 * (total - idle) / total


def _memory():
    state = telemetry._MemoryStatus()
    state.length = ctypes.sizeof(state)
    try:
        if (ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state))
                and state.physical and state.available <= state.physical):
            return state.available / 1048576, state.physical / 1048576
    except (AttributeError, OSError):
        pass
    return None, None


def _value(raw, limit):
    try:
        return telemetry._number(float(raw), limit)
    except ValueError:
        return None


def _cards():
    path = telemetry._path('SystemRoot', 'System32', 'nvidia-smi.exe')
    if not path or not path.is_file():
        return ()
    fields = 'name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw'
    result = subprocess.run([str(path), '--query-gpu='+fields, '--format=csv,noheader,nounits'],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=telemetry._NO_WINDOW, timeout=1.8)
    if result.returncode or len(result.stdout) > telemetry._MAX_BYTES:
        return ()
    cards = []
    for row in result.stdout.decode('utf8').splitlines():
        if not row.strip():
            continue
        values = row.rsplit(',', 5)
        if len(values) != 6 or len(cards) >= 64:
            return ()
        name = telemetry._name(values[0].strip().strip('"'))
        if not name:
            return ()
        total = _value(values[3], 1e12) or None
        cards.append(telemetry.Card(name, _value(values[1], 100),
                                    _value(values[2], total or 1e12), total,
                                    _value(values[4], 150), _value(values[5], 5000)))
    return tuple(cards)


class WindowsSource:
    """Single reader with at most one short-lived, optional driver probe."""
    def __init__(self):
        self._previous = None
        self._closed = False
        self._probe = None
        self._next = 0.
        self._latest = None

    def _query(self, started):
        try:
            cards = _cards()
        except (ValueError, OSError, subprocess.SubprocessError):
            cards = ()
        if not self._closed:
            self._latest = started, cards
            if not cards:
                self._next = time.monotonic() + 10

    def read(self):
        if self._closed:
            raise ValueError('監測已停止。')
        now = time.monotonic()
        first = self._probe is None
        if now >= self._next and (first or not self._probe.is_alive()):
            self._next = now + .95
            self._probe = threading.Thread(target=self._query, args=(now,), daemon=True,
                                           name='Windows-GPU')
            try:
                self._probe.start()
            except RuntimeError:
                self._next = now + 10
        counters = _times()
        cpu = _cpu(self._previous, counters)
        self._previous = counters
        available, total = _memory()
        latest = self._latest
        # Defer first presentation to the next poll rather than selecting CPU-only
        # permanently before the driver has had a chance to enumerate adapters.
        if first and latest is None:
            raise ValueError('正在取得 Windows 監測資料…')
        cards = latest[1] if latest and 0 <= now-latest[0] <= telemetry._MAX_MS/1000 else ()
        temp = cpu_sensor.read()
        if self._closed:
            raise ValueError('監測已停止。')
        if cpu is None and available is None and temp is None and not cards:
            raise ValueError('目前沒有可用的 Windows 監測讀值。')
        return telemetry.Sample(int(time.time()*1000), cpu, available, total, cards,
                                temp, cpu_sensor.SOURCE if temp is not None else '',
                                provider='Windows')

    def close(self):
        self._closed = True
        self._latest = self._previous = None
