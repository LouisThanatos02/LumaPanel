"""Foreground Windows LampArray support. No activation at import or application start.

All public functions are called on worker threads. PyWinRT 4 uses the process
MTA for workers without an explicit apartment. Its blocking wait() accepts a
deadline in seconds and must not be used on an STA/UI thread.
"""
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass, field
from hashlib import sha256
import re
from time import monotonic
from types import SimpleNamespace


_LIMIT = 3.0
_CHANGED = 'Windows 燈具或名稱已變更，請重新讀取並選擇裝置。'
_UNAVAILABLE = 'Windows 未授予燈控權。請將圓映切回前景並檢查「個人化 → 動態光源」的優先順序。'
_DISCONNECTED = 'Windows 燈具已中斷連線，請重新讀取裝置。'


class _Error(RuntimeError):
    """Only messages constructed here can be shown to the user."""


@dataclass(frozen=True)
class Target:
    title: str
    reason: str
    _key: bytes = field(repr=False)


def _api():
    try:
        from winrt.windows.devices.enumeration import DeviceInformation
        from winrt.windows.devices.lights import LampArray
        from winrt.windows.foundation import AsyncStatus
        from winrt.windows.ui import Color
    except Exception:
        raise _Error('無法載入 Windows 燈控元件，請確認系統版本及圓映安裝。') from None
    return SimpleNamespace(info=DeviceInformation, lamps=LampArray, status=AsyncStatus, color=Color)


def _result(api, operation, until):
    # WinRT allows only one completion handler. Never retry wait() or call get().
    try:
        status = operation.wait(max(0., until - monotonic()))
        if status == api.status.STARTED or monotonic() >= until:
            raise _Error('Windows 燈控回應逾時，請重新讀取裝置。')
    except Exception:
        with suppress(Exception):
            operation.cancel()
        raise
    try:
        if status != api.status.COMPLETED:
            raise _Error('無法列出或開啟 Windows 燈具，請確認裝置連線及控制權。')
        return operation.get_results()
    finally:
        with suppress(Exception):
            operation.close()


def _title(name):
    # Do not expose an interface path or explicit serial suffix as a label.
    label = ' '.join(''.join(c if c.isprintable() else ' ' for c in name).split())
    if '\\' in label or 'VID_' in label.upper():
        return ''
    plain = re.split(r'(?i)(?:#|\b(?:S/N|serial(?: number)?|SN)(?:\s|[:=])|序號)', label)[0]
    return plain.rstrip(' ([-')[:80]


def _inventory(api, until):
    selector = api.lamps.get_device_selector()
    if not selector:
        raise _Error('系統不支援 Windows LampArray 燈具。')
    request = api.info.find_all_async_aqs_filter(selector)
    entries = []
    for item in _result(api, request, until):
        device_id = item.id
        if not device_id:
            continue
        name = item.name or ''
        title = _title(name)
        reason = ''
        if not title:
            reason = 'Windows 未提供可辨認的燈具名稱。'
        elif not item.is_enabled:
            reason = '此裝置已停用，請檢查 Windows 動態光源設定。'
        key = sha256((device_id.casefold() + '\0' + name).encode('utf-8')).digest()
        entries.append((Target(title or '未命名燈具', reason, key), device_id))
    names = Counter(t.title.casefold() for t, _ in entries)
    ids = Counter(i.casefold() for _, i in entries)
    for target, device_id in entries:
        if names[target.title.casefold()] > 1 or ids[device_id.casefold()] > 1:
            target = Target(target.title, '燈具名稱或識別碼重複，無法確認目標。', target._key)
        yield target, device_id


def list_targets() -> list[Target]:
    """Read DeviceInformation only. Do not request control or open any lamp."""
    try:
        return [t for t, _ in _inventory(_api(), monotonic() + _LIMIT)]
    except _Error:
        raise
    except Exception:
        raise _Error('無法列出 Windows 燈具，請確認系統支援動態光源且允許存取。') from None


def open_session(target: Target):
    """Revalidate the selected device; never fall back to a different lamp."""
    if type(target) is not Target:
        raise _Error('請先選擇 Windows 燈具。')
    if target.reason:
        raise _Error(target.reason)
    try:
        api = _api()
        until = monotonic() + _LIMIT
        device_id = next((i for t, i in _inventory(api, until) if t == target), None)
        if not device_id or monotonic() >= until:
            raise _Error(_CHANGED)
        lamp = _result(api, api.lamps.from_id_async(device_id), until)
        if lamp is None:
            raise _Error(_UNAVAILABLE)
        if lamp.device_id.casefold() != device_id.casefold():
            raise _Error(_CHANGED)
        session = Session(lamp, api.color)
        session.check()
        return session
    except _Error:
        raise
    except Exception:
        raise _Error('無法開啟選取的 Windows 燈具，請確認連線及動態光源權限。') from None


class Session:
    def __init__(self, lamp, color_type):
        self._lamp = lamp
        self._color = color_type
        interval = getattr(lamp, 'min_update_interval', None)
        self.interval = max(0., interval.total_seconds()) if interval is not None else 0.

    def available(self):
        """An ambient client can wait while a higher priority app owns the lamp."""
        if self._lamp is None:
            raise _Error('Windows 燈控已停止，請重新選取裝置。')
        try:
            if not self._lamp.is_connected:
                raise _Error(_DISCONNECTED)
            if not self._lamp.is_enabled:
                raise _Error(_UNAVAILABLE)
            if self._lamp.lamp_count < 1:
                raise _Error('選取的 Windows 裝置沒有可控制的燈珠。')
            return bool(self._lamp.is_available)
        except _Error:
            self.close()
            raise
        except Exception:
            self.close()
            raise _Error('無法核對 Windows 燈控狀態，請確認系統支援動態光源並重新讀取。') from None

    def check(self):
        if not self.available():
            self.close()
            raise _Error(_UNAVAILABLE)

    def write(self, color: str):
        if type(color) is not str or not re.fullmatch(r'#[0-9A-Fa-f]{6}', color):
            raise _Error('請輸入 #RRGGBB 格式的顏色。')
        self.check()
        try:
            self._lamp.set_color(self._color(255, *bytes.fromhex(color[1:])))
        except Exception:
            self.close()
            raise _Error('Windows 無法送出燈色，請確認裝置連線及燈控權限。') from None

    def close(self):
        # LampArray does not implement IClosable. Drop the last COM projection
        # rather than turning LEDs black or changing the global lighting setting.
        self._lamp = None
