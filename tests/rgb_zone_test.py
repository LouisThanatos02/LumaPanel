"""Offline SDK v4 fixture. Real sockets and OpenRGB are never used."""
import socket
import struct
import unittest
from unittest.mock import patch

import rgb_zone as rgb


def u32(n):
    return struct.pack('<I', n)


def u16(n):
    return struct.pack('<H', n)


def string(value):
    data = value.encode() + b'\0'
    return u16(len(data)) + data


def packet(kind, data=b'', device=0):
    return struct.pack('<4sIII', b'ORGB', device, kind, len(data)) + data


def controller(serial='PRIVATE123', location='USB port 3', mode='Direct', flags=32,
               selection=1, active=1, names=('Main', '風扇'), counts=(1, 3),
               total=None, colors=None, segment='side', minimum=0, maximum=120):
    info = u32(0) + b''.join(map(string, ('Test Board', 'Vendor', 'Device', 'v1',
                                         serial, location)))
    modes = u16(2) + u32(active)
    modes += string('Static') + bytes(48) + u16(2) + bytes(8)
    modes += string(mode) + struct.pack('<12I', 19, flags, *([0] * 9), selection) + u16(0)
    zones = u16(len(names))
    for i, name in enumerate(names):
        zones += string(name) + struct.pack('<IIII', 1, minimum, maximum, counts[i])
        if not i:
            zones += u16(12) + u32(1) + u32(1) + u32(0)
            zones += u16(1) + string(segment) + u32(1) + u32(0) + u32(1)
        else:
            zones += u16(0) + u16(0)
    total = sum(counts) if total is None else total
    colors = total if colors is None else colors
    leds = u16(total) + b''.join(string('LED') + u32(i) for i in range(total))
    blob = info + modes + zones + leds + u16(colors) + bytes(4 * colors)
    return u32(4 + len(blob)) + blob


class FakeSocket:
    def __init__(self, *devices, version=4, raw=None):
        self.incoming = packet(40, u32(version)) + packet(0, u32(len(devices)))
        self.incoming += b''.join(packet(1, desc, i) for i, desc in enumerate(devices))
        if raw is not None:
            self.incoming = raw
        self.sent = []
        self.timeouts = []
        self.closed = False
        self.address = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def connect(self, address):
        self.address = address

    def sendall(self, data):
        self.sent.append(data)

    def settimeout(self, timeout):
        self.timeouts.append(timeout)

    def recv(self, size):
        size = min(size, 5)  # fragmentation including headers
        piece, self.incoming = self.incoming[:size], self.incoming[size:]
        return piece


class ZoneTests(unittest.TestCase):
    def setUp(self):
        self.factory = self.enterContext(patch.object(rgb.socket, 'socket'))
        self.idle = self.enterContext(patch.object(rgb.select, 'select',
                                                   return_value=([], [], [])))

    def inventory(self, *devices, **kwargs):
        self.sock = FakeSocket(*devices, **kwargs)
        self.factory.return_value = self.sock
        return rgb.list_zones()

    def assert_no_write(self, sock):
        self.assertTrue(sock.closed)
        for request in sock.sent:
            self.assertIn(struct.unpack_from('<I', request, 8)[0], {0, 1, 40, 50})

    def test_protocol_and_exact_one_zone_payload(self):
        other = controller(names=('Mouse',), counts=(1,), serial='Mouse')
        first = controller()
        zones = self.inventory(other, first, version=5)
        target = zones[2]
        self.assertEqual(target.title, 'Test Board · 風扇 · 3 LED')
        self.assertEqual(target.reason, '')
        self.assertNotIn('PRIVATE123', repr(target))
        self.assertNotIn('USB port', repr(target))
        with self.assertRaises(AttributeError):
            target.reason = 'override'
        self.factory.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM)
        self.assertEqual(self.sock.address, ('127.0.0.1', 6742))
        self.assertTrue(all(0 < t <= 3 for t in self.sock.timeouts))
        expected = [packet(40, u32(4)), packet(50, b'LumaPanel\0'), packet(0),
                    packet(1, u32(4), 0), packet(1, u32(4), 1)]
        self.assertEqual(self.sock.sent, expected)
        self.assertTrue(self.sock.closed)
        # A new connection, with changed colors but identical device and zone.
        check = FakeSocket(other, first[:-4] + b'\1\2\3\0', version=6)
        self.factory.return_value = check
        self.assertIsNone(rgb.apply(target, '#0aBBcD'))
        payload = u32(22) + u32(1) + u16(3) + bytes.fromhex('0abbcd00') * 3
        self.assertEqual(check.sent, expected + [packet(1051, payload, 1)])
        self.assertEqual(self.factory.call_count, 2)
        self.assertTrue(check.closed)

    def test_no_discovery_for_invalid_input(self):
        target = self.inventory(controller())[0]
        self.factory.reset_mock()
        for invalid in ('#123', '#AABBCC\n', '001122', ' #ABCDEF', '#abcdef01',
                        '#AA BB ', '#12GG56', None, 123, b'#123456'):
            with self.assertRaises(RuntimeError):
                rgb.apply(target, invalid)
        with self.assertRaises(RuntimeError):
            rgb.apply(None, '#abcdef')
        self.factory.assert_not_called()

    def test_unusable_and_ambiguous(self):
        self.assertEqual(self.inventory(), [])
        for params in (dict(mode='Static'), dict(active=0), dict(flags=0),
                       dict(flags=32 | (1 << 10)),
                       dict(selection=2), dict(counts=(1, 0)), dict(colors=3),
                       dict(maximum=2), dict(total=5), dict(active=9)):
            target = self.inventory(controller(**params))[1]
            self.assertTrue(target.reason)
            self.factory.reset_mock()
            with self.assertRaises(RuntimeError):
                rgb.apply(target, '#123456')
            self.factory.assert_not_called()
        for devices in [(controller(), controller(serial='OTHER')),
                        (controller(names=('Top', 'top'), counts=(1, 3)),)]:
            self.assertTrue(all(z.reason for z in self.inventory(*devices)))

    def test_serial_and_labels(self):
        zones = self.inventory(controller(serial='1', names=('ARGB 1', 'ARGB 2')))
        self.assertIn('ARGB 1', zones[0].title)
        self.assertTrue(all(not z.reason for z in zones))
        zones = self.inventory(controller(names=('PRIVATE123 Top', 'A\nB')))
        self.assertNotIn('PRIVATE123', repr(zones))
        self.assertIn('A B', zones[1].title)

    def test_revalidate_before_writing(self):
        target = self.inventory(controller())[1]
        other = controller(names=('Light', 'Fan'))
        for devices in [(), (controller(serial='CHANGED'),),
                        (controller(location='Other'),), (controller(counts=(2, 3)),),
                        (controller(mode='Static'),), (controller(segment='changed'),),
                        (controller(), controller()), (other, controller()), (other,)]:
            check = FakeSocket(*devices)
            self.factory.return_value = check
            with self.assertRaises(RuntimeError):
                rgb.apply(target, '#000000')
            self.assert_no_write(check)
        self.idle.return_value = ([object()], [], [])
        check = FakeSocket(controller())
        self.factory.return_value = check
        with self.assertRaises(RuntimeError):
            rgb.apply(target, '#000000')
        self.assert_no_write(check)

    def test_malformed_and_limits(self):
        version = packet(40, u32(4))
        begin = version + packet(0, u32(1))
        data = controller()
        for raw in (b'', b'bad!' + version[4:], version[:-1],
                    packet(40, u32(3)), packet(40, u32(5), 2),
                    version + packet(0, u32(65)), begin + packet(100),
                    begin + packet(1, data[:-1]), begin + packet(1, data + b'x'),
                    begin + packet(1, u32(len(data) - 1) + data[4:-1]),
                    begin + packet(1, data.replace(b'Board\0', b'Board!')),
                    begin + packet(1, data, 1), begin + packet(1)[:-4] + u32(2**31)):
            with self.assertRaises(RuntimeError):
                self.inventory(raw=raw)
            self.assert_no_write(self.sock)

    def test_deadline_and_refusal(self):
        with patch.object(rgb, 'monotonic', side_effect=[0, 0.2, 2.4, 3.01]):
            with self.assertRaisesRegex(RuntimeError, '逾時'):
                self.inventory(controller())
            self.assert_no_write(self.sock)
        self.factory.side_effect = ConnectionRefusedError('internal')
        with self.assertRaisesRegex(RuntimeError, '6742'):
            rgb.list_zones()


if __name__ == '__main__':
    unittest.main()
