"""OpenRGB SDK v4 (0.9+) on loopback. Writes are limited to UPDATEZONELEDS.

Protocol: https://gitlab.com/CalcProgrammer1/OpenRGB/-/blob/master/Documentation/OpenRGBSDK.md
One short connection per action; no controller modes, settings or profiles are changed.
"""
from collections import Counter
from dataclasses import dataclass, field, replace
from hashlib import sha256
import re
import select
import socket
import struct
from time import monotonic


_SERVER = ('127.0.0.1', 6742)
_PROTOCOL = 4
_HEADER = struct.Struct('<4sIII')
_U32 = struct.Struct('<I')
_CHANGED = '裝置、模式或分區已變更，請重新偵測後再選取。'
_BAD = '無法辨識 OpenRGB 回覆，請確認 SDK 伺服器與版本。'
_LIMIT = 'OpenRGB 回傳的裝置或分區資料過大，已停止操作。'
_DIRECT = '請先在 OpenRGB 將此裝置設為支援逐顆 LED 的 Direct 模式，再重新偵測。'


@dataclass(frozen=True)
class Zone:
    title: str
    reason: str
    _device: int = field(repr=False)
    _index: int = field(repr=False)
    _count: int = field(repr=False)
    _identity: bytes = field(repr=False)


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        start = self.pos
        self.pos += n
        if self.pos > len(self.data):
            raise RuntimeError(_BAD)
        return self.data[start:self.pos]

    def number(self, width=4):
        return int.from_bytes(self.take(width), 'little')

    def count(self, limit):
        n = self.number(2)
        if n > limit:
            raise RuntimeError(_LIMIT)
        return n

    def string(self):
        value = self.take(self.count(8192))
        if not value.endswith(b'\0') or b'\0' in value[:-1]:
            raise RuntimeError(_BAD)
        return value[:-1].decode('utf-8', errors='replace')


def _label(text, serial):
    # Drivers may use a single "0" or "1" as a serial placeholder. Removing
    # those digits would make ARGB Header 1 and Header 2 indistinguishable.
    if serial and (len(serial) >= 4 or text == serial):
        text = text.replace(serial, '')
    clean = ' '.join(''.join(c if c.isprintable() else ' ' for c in text).split())
    return clean[:60] + ('…' if len(clean) > 60 else '')


def _zones(device, data):
    p = _Reader(data)
    if p.number() != len(data):
        raise RuntimeError(_BAD)
    p.take(4)  # Device type
    name, _, _, _, serial, _ = (p.string() for _ in range(6))
    # Keep serial/location out of public labels, diagnostics and stored profiles.
    identity = sha256(data[4:p.pos])
    modes = p.count(512)
    active = p.number()
    direct = False
    device_wide = False
    for i in range(modes):
        mode = p.string()
        # SDK v4 Mode Data, from mode_value through mode_color_mode.
        values = struct.unpack('<12I', p.take(48))
        if i == active:
            flags, color_mode = values[1], values[-1]
            device_wide = bool(flags & (1 << 10))  # MODE_FLAG_REQUIRES_ENTIRE_DEVICE
            direct = (mode.casefold() == 'direct' and bool(flags & (1 << 5))
                      and color_mode == 1)  # HAS_PER_LED_COLOR and COLORS_PER_LED
            identity.update(struct.pack('<IIII', active, values[0], flags, color_mode))
        p.take(p.number(2) * 4)

    start = p.pos
    zones = []
    for _ in range(p.count(256)):
        zone_name = p.string()
        _, minimum, maximum, count = struct.unpack('<4I', p.take(16))
        p.take(p.number(2))  # Matrix length is in bytes.
        for _ in range(p.count(1024)):
            p.string()
            p.take(12)  # Type, start, count
        zones.append((_label(zone_name, serial), count, minimum, maximum))

    leds = p.count(16384)
    for _ in range(leds):
        p.string()
        p.take(4)
    # Include ordered zone definitions and LED identities, but not transient colors.
    identity.update(data[start:p.pos])
    colors = p.number(2)
    p.take(4 * colors)
    if p.pos != len(data):
        raise RuntimeError(_BAD)
    mapped = sum(z[1] for z in zones) == leds == colors
    controller = _label(name, serial)
    for idx, (label, count, minimum, maximum) in enumerate(zones):
        reason = ''
        if not controller or not label:
            reason = '無法辨識裝置或分區名稱。'
        elif not count:
            reason = '此區尚無 LED，請先在 OpenRGB 確認燈珠數量。'
        elif not mapped or not minimum <= count <= maximum:
            reason = '此分區的 LED 配置與裝置不符，請在 OpenRGB 確認。'
        elif device_wide:
            reason = '此模式要求整台裝置同步，無法單獨套用燈區。'
        elif not direct:
            reason = _DIRECT
        title = f'{controller or "未命名裝置"} · {label or "未命名分區"} · {count} LED'
        yield Zone(title, reason, device, idx, count, identity.digest())


class _Connection:
    def __init__(self, sock):
        self.sock = sock
        self.until = monotonic() + 3
        self.remaining = 8 * 1024 * 1024

    def _timeout(self):
        left = self.until - monotonic()
        if left <= 0:
            raise TimeoutError
        self.sock.settimeout(left)

    def _read(self, size):
        buf = bytearray()
        while len(buf) < size:
            self._timeout()
            piece = self.sock.recv(size - len(buf))
            if not piece:
                raise RuntimeError('OpenRGB 已中斷連線，請重新偵測。')
            buf.extend(piece)
        return bytes(buf)

    def send(self, device, kind, data):
        self._timeout()
        self.sock.sendall(_HEADER.pack(b'ORGB', device, kind, len(data)) + data)

    def _request(self, kind, device=0, data=b''):
        self.send(device, kind, data)
        magic, idx, command, size = _HEADER.unpack(self._read(_HEADER.size))
        if command == 100:  # DEVICE_LIST_UPDATED invalidates all v4 indexes.
            raise RuntimeError(_CHANGED)
        if (magic, idx, command) != (b'ORGB', device, kind):
            raise RuntimeError(_BAD)
        if size > min(2 * 1024 * 1024, self.remaining):
            raise RuntimeError(_LIMIT)
        if kind in (0, 40) and size != 4:
            raise RuntimeError(_BAD)
        self.remaining -= size
        return self._read(size)

    def inventory(self):
        self._timeout()
        self.sock.connect(_SERVER)
        protocol = _U32.pack(_PROTOCOL)
        version, = _U32.unpack(self._request(40, data=protocol))
        if version < _PROTOCOL:
            raise RuntimeError('請使用支援 SDK 協定第 4 版的 OpenRGB 0.9 或更新版本。')
        self.send(0, 50, b'LumaPanel\0')
        count, = _U32.unpack(self._request(0))
        if count > 64:
            raise RuntimeError(_LIMIT)
        zones = []
        for i in range(count):
            zones.extend(_zones(i, self._request(1, i, protocol)))
            if len(zones) > 1024:
                raise RuntimeError(_LIMIT)
        keys = [z.title.rsplit(' · ', 1)[0].casefold() for z in zones]
        counts = Counter(keys)
        ambiguous = '找到同名分區，無法確認目標。'
        return [replace(z, reason=ambiguous) if counts[key] > 1 else z
                for key, z in zip(keys, zones)]

    def check_idle(self):
        self._timeout()
        # No outstanding requests. Pending input means a change event or a closed peer.
        if select.select([self.sock], [], [], 0)[0]:
            raise RuntimeError(_CHANGED)


def _run(target=None, rgb=None):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            client = _Connection(sock)
            zones = client.inventory()
            if target is None:
                client.check_idle()
                return zones
            zone = next((z for z in zones if z == target), None)
            if zone is None:
                raise RuntimeError(_CHANGED)
            if zone.reason:
                raise RuntimeError(zone.reason)
            colors = (rgb + b'\0') * zone._count
            payload = struct.pack('<IIH', 10 + len(colors), zone._index, zone._count) + colors
            # Protocol 4 has no acknowledgement for this command. Never retry writes.
            client.check_idle()
            client.send(zone._device, 1051, payload)
    except TimeoutError:
        raise RuntimeError('OpenRGB 回應逾時，請確認 SDK 伺服器後重試。') from None
    except OSError:
        raise RuntimeError('無法連線至本機 OpenRGB，請確認已開啟 SDK 伺服器（6742）。') from None


def list_zones() -> list[Zone]:
    return _run()


def apply(zone: Zone, color: str) -> None:
    if type(zone) is not Zone:
        raise RuntimeError('請先選擇 OpenRGB 分區。')
    if zone.reason:
        raise RuntimeError(zone.reason)
    if type(color) is not str or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        raise RuntimeError('請輸入 #RRGGBB 格式的顏色。')
    _run(zone, bytes.fromhex(color[1:]))
