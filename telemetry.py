"""Read the existing Argus worker's bounded samples. The worker alone owns its lease."""
import ctypes
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import cpu_sensor

if os.name == 'nt':
    import _winapi


@dataclass(frozen=True)
class Card:
    name: str
    util: float | None
    used: float | None
    total: float | None
    temperature: float | None = None
    power: float | None = None


@dataclass(frozen=True)
class Sample:
    stamp: int
    cpu: float | None
    available: float | None
    total: float | None
    gpus: tuple[Card, ...]
    cpu_temp: float | None = None
    cpu_source: str = ''
    provider: str = 'ARGUS'


_MAX_MS = 4000
_MAX_BYTES = 64 * 1024
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_WAIT = '正在等候監測資料。'
_INVALID = '監測資料格式異常。'
_MISSING = '找不到 Argus 監測元件。'
_ERRORS = {
    'elevated': '請以一般權限執行監測。',
    'binary': 'Argus 程式驗證失敗。',
    'configuration': 'Argus 設定不符。',
    'protocol': 'Argus 通訊版本不符。',
    'timeout': 'Argus 讀取逾時。',
    'rpc': 'Argus 通訊異常。',
    'no_sample': 'Argus 未取得監測資料。',
}


def _age(stamp):
    if type(stamp) is not int or stamp <= 0:
        return _MAX_MS + 1
    return int(time.time() * 1000) - stamp


def fresh(sample):
    return 0 <= _age(getattr(sample, 'stamp', None)) <= _MAX_MS


def _slot():
    home = os.environ.get('CODEX_HOME', '').replace('/', '\\')
    match = re.search(r'\\ChatGPT-Parallel\\([B-Z])\\home\\?$', home, re.I)
    if match:
        return match[1].upper()
    slot = os.environ.get('CHATGPT_PARALLEL_SLOT', '')
    return slot if re.fullmatch('[A-Z]', slot) else 'A'


def _path(variable, *parts):
    root = Path(os.environ.get(variable, ''))
    return root.joinpath(*parts) if root.is_absolute() else None


class _MemoryStatus(ctypes.Structure):
    _fields_ = [('length', ctypes.c_uint32), ('load', ctypes.c_uint32),
                ('physical', ctypes.c_uint64), ('available', ctypes.c_uint64),
                ('page', ctypes.c_uint64), ('free_page', ctypes.c_uint64),
                ('virtual', ctypes.c_uint64), ('free_virtual', ctypes.c_uint64),
                ('extended', ctypes.c_uint64)]


def _ram_total():
    status = _MemoryStatus()
    status.length = ctypes.sizeof(status)
    try:
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) and status.physical:
            return status.physical / 1048576
    except (AttributeError, OSError):
        pass
    return None


def _number(x, maximum=1e12):
    # JSON null, booleans, strings, infinities and out-of-range readings stay unavailable.
    if type(x) in (int, float) and 0 <= x <= maximum:
        return float(x)
    return None


def _name(value):
    if isinstance(value, str) and 0 < len(value) <= 160 and value.isprintable():
        return value.strip()
    return ''


def _version(base):
    # On Windows the directory enumeration supplies timestamps and length without
    # opening sample.json. Do not reopen a file that has not been published again.
    if base is None:
        return None
    try:
        with os.scandir(base) as items:
            for item in items:
                if item.name == 'sample.json':
                    st = item.stat(follow_symlinks=False)
                    return st.st_mtime_ns, st.st_ctime_ns, st.st_size
    except OSError:
        pass
    return None


def _read_file(path):
    if os.name != 'nt':
        with path.open('rb') as stream:
            return stream.read(_MAX_BYTES + 1)
    # Permit renaming and close immediately, before JSON parsing or any probes.
    # Windows may still refuse replacing an open destination, even with delete sharing.
    share_read_write_delete = 1 | 2 | 4
    handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, share_read_write_delete,
                                0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        return _winapi.ReadFile(handle, _MAX_BYTES + 1)[0]
    finally:
        _winapi.CloseHandle(handle)


def _sample(base):
    if base is None:
        raise ValueError(_MISSING)
    try:
        raw = _read_file(base / 'sample.json')
        if len(raw) > _MAX_BYTES:
            raise ValueError
        data = json.loads(raw.decode('utf-8-sig'))
    except FileNotFoundError as exc:
        raise ValueError(_WAIT) from exc
    except OSError as exc:
        raise ValueError('暫時無法讀取監測資料。') from exc
    except (ValueError, RecursionError) as exc:
        raise ValueError(_INVALID) from exc
    if (not isinstance(data, dict) or not isinstance(data.get('run'), str)
            or not re.fullmatch(r'argus-monitor-[0-9a-f]{16}', data['run'])):
        raise ValueError(_INVALID)
    if 'error' in data:
        raise ValueError(_ERRORS.get(str(data['error']), 'Argus 暫時無法取樣。'))
    stamp = data.get('stamp')
    if type(stamp) is not int or stamp <= 0:
        raise ValueError(_INVALID)
    if not 0 <= _age(stamp) <= _MAX_MS:
        raise ValueError('監測資料已過期，等待更新。')
    total = _ram_total()
    cpu = _number(data.get('cpu'), 100)
    available = _number(data.get('available'), total or 1e12)
    cards = []
    items = data.get('gpus')
    if isinstance(items, list) and len(items) <= 64:
        for row in items:
            name = _name(row.get('name')) if isinstance(row, dict) else ''
            if not name:
                continue
            size = _number(row.get('total')) or None
            cards.append(Card(name, _number(row.get('util'), 100),
                              _number(row.get('used'), size or 1e12), size))
    if cpu is None and available is None and not any(
            c.util is not None or c.used is not None or c.total is not None for c in cards):
        raise ValueError('目前沒有可用的監測讀值。')
    return Sample(stamp, cpu, available, total, tuple(cards))


def _launch(base):
    engine = _path('USERPROFILE', '.cache', 'codex-runtimes', 'codex-primary-runtime',
                   'dependencies', 'native', 'powershell', 'pwsh.exe')
    if not base or not engine or not engine.is_file() or not (base / 'Worker.ps1').is_file():
        raise ValueError(_MISSING)
    args = [str(engine), '-NoLogo', '-NoProfile', '-NonInteractive', '-File',
            str(base / 'Worker.ps1'), '-OwnerSlot', _slot(), '-Samples', '25']
    return subprocess.Popen(args, cwd=str(base), creationflags=_NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _sensors():
    path = _path('SystemRoot', 'System32', 'nvidia-smi.exe')
    if not path or not path.is_file():
        return {}
    args = [str(path), '--query-gpu=name,temperature.gpu,power.draw', '--format=csv,noheader,nounits']
    result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW, timeout=1.8)
    if result.returncode or len(result.stdout) > _MAX_BYTES:
        return {}

    def value(s, maximum):
        try:
            return _number(float(s), maximum)
        except ValueError:
            return None

    readings = {}
    for line in result.stdout.decode('utf8').splitlines():
        if not line.strip():
            continue
        fields = line.rsplit(',', 2)
        if len(fields) != 3:
            return {}
        key = _name(fields[0].strip().strip('"')).casefold()
        if not key:
            return {}
        pair = value(fields[1], 150), value(fields[2], 5000)
        readings[key] = pair if key not in readings else (None, None)
    return readings


class ArgusSource:
    """One sequential reader. Optional driver lookups never delay returning an Argus sample."""
    def __init__(self):
        self._base = _path('LOCALAPPDATA', 'ChatGPT-Parallel', 'ArgusMonitor')
        self._worker = None
        self._retry = 0.0
        self._issue = ''
        self._last = None
        self._version = None
        self._closed = False
        self._probe = None
        self._probe_after = 0.0
        self._extra = None

    def _maintain(self, sample):
        now = time.monotonic()
        renew = False
        if self._worker is not None:
            code = self._worker.poll()
            if code is None:
                return
            self._worker = None
            if code == 0:
                # A bounded worker completed. Start its successor while the last sample is fresh.
                renew = True
            else:
                # 2 means another client holds the lease. Never override it.
                self._retry = now + (3 if code == 2 else 15)
                self._issue = '監測服務使用中。' if code == 2 else 'Argus 暫時無法取樣。'
        if now < self._retry or self._closed:
            return
        if not renew and sample is not None and _age(sample.stamp) < 2000:
            return
        self._retry = now + 15
        self._worker = _launch(self._base)
        self._issue = ''
        self._retry = now + 2

    def _query(self, started):
        try:
            data = _sensors()
        except (ValueError, OSError, subprocess.SubprocessError):
            data = {}
        if not self._closed:
            self._extra = (started, data)
            if not data:
                self._probe_after = time.monotonic() + 10

    def _enrich(self, sample):
        names = [card.name.casefold() for card in sample.gpus]
        unique = {name for name in names if names.count(name) == 1}
        if not unique:
            return sample
        now = time.monotonic()
        if (not self._closed and now >= self._probe_after
                and (self._probe is None or not self._probe.is_alive())):
            self._probe_after = now + .95
            self._probe = threading.Thread(target=self._query, args=(now,), name='Argus-GPU', daemon=True)
            try:
                self._probe.start()
            except RuntimeError:
                self._probe_after = now + 10
        latest = self._extra
        if not latest or not 0 <= now - latest[0] <= _MAX_MS / 1000:
            return sample
        values = latest[1]
        cards = []
        for card, name in zip(sample.gpus, names):
            if name in unique and name in values:
                temperature, power = values[name]
                card = replace(card, temperature=temperature, power=power)
            cards.append(card)
        return replace(sample, gpus=tuple(cards))

    def read(self):
        if self._closed:
            raise ValueError('監測已停止。')
        status = _WAIT
        try:
            version = _version(self._base)
            if version is None or version != self._version or not fresh(self._last):
                incoming = _sample(self._base)
                if not fresh(self._last) or incoming.stamp >= self._last.stamp:
                    self._last = incoming
                    self._version = version
        except ValueError as exc:
            status = str(exc)
        # Atomic file rotation and worker handoff may briefly leave no readable sample.
        # Keep the original timestamp so this fallback cannot prolong its lifetime.
        sample = self._last if fresh(self._last) else None
        try:
            self._maintain(sample)
        except OSError:
            self._issue = '無法啟動 Argus 監測。'
        except ValueError as exc:
            self._issue = str(exc)
        if self._closed:
            raise ValueError('監測已停止。')
        if not fresh(sample):
            raise ValueError(self._issue if status == _WAIT and self._issue else status)
        # Never keep a separate provider's temperature in the Argus fallback cache.
        sample = self._enrich(sample)
        temp = cpu_sensor.read()
        if self._closed:
            raise ValueError('監測已停止。')
        return replace(sample, cpu_temp=temp, cpu_source=cpu_sensor.SOURCE if temp is not None else '')

    def close(self):
        # The shared worker must reach its own finally block and release its lease.
        self._closed = True
        self._last = None
        self._extra = None
