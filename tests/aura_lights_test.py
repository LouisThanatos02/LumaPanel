"""Fully synthetic Automation objects. No Windows registry, COM or device calls."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import aura_lights as aura


class Dispatch:
    """Small model of the documented IDispatch subset used by Aura SDK v3."""
    def __init__(self, log, label, properties=None, methods=None, put=None):
        self.log, self.label = log, label
        self.properties, self.methods = properties or {}, methods or {}
        self.setters = put or {}
        self.names = list(self.properties) + list(self.methods) + list(self.setters)

    def GetIDsOfNames(self, name):
        if name not in self.names:
            raise OSError('property unavailable')
        return self.names.index(name)

    def Invoke(self, identifier, lcid, flags, result, *args):
        name = self.names[identifier]
        if lcid != 0 or self.log.failed == (self.label, name):
            raise OSError('fixture-private-error')
        self.log.events.append((self.label, name, args))
        if flags == 4 and not result:
            return self.setters[name](*args)
        if flags == 2 and result:
            return self.properties[name](*args)
        if flags == 1 and result == (name == 'Enumerate'):
            return self.methods[name](*args)
        raise ValueError('invalid dispatch invocation')


class FakeCom:
    COINIT_MULTITHREADED, CLSCTX_INPROC_SERVER, CLSCTX_LOCAL_SERVER = 0, 1, 4
    TKIND_DISPATCH, TKIND_INTERFACE, TYPEFLAG_FDUAL = 4, 3, 64
    IID_IDispatch = 'IDispatch'
    com_error = OSError

    def __init__(self):
        self.events = []
        self.failed = None
        self.devices, self.count = 1, 3
        self.kind, self.name = 0x11000, 'Fixture motherboard strip'
        self.colors = [None] * 3
        lamps = [Dispatch(self, f'led{i}', put={'Color': lambda c, i=i:
                 self.colors.__setitem__(i, c)}) for i in range(3)]
        lights = Dispatch(self, 'lights', {'Count': lambda: self.count, 'Item': lamps.__getitem__})
        device = Dispatch(self, 'strip', {'Name': lambda: self.name, 'Type': lambda: self.kind,
                          'Lights': lambda: lights}, {'Apply': lambda: None})
        collection = Dispatch(self, 'collection', {'Count': lambda: self.devices,
                              'Item': [device].__getitem__})
        self.sdk = Dispatch(self, 'sdk', methods={
            'Enumerate': lambda kind: collection if kind == 0x11000 else None,
            'ReleaseControl': lambda reserve: None, 'SwitchMode': lambda: None})
        self.dispatch = self.sdk

    def MakeIID(self, value):
        return value

    def CoInitializeEx(self, model):
        self.events.append(('init', model, ()))

    def CoCreateInstance(self, clsid, outer, flags, iid):
        if (clsid, outer, flags, iid) != (aura._CLSID, None, 5, self.IID_IDispatch):
            raise ValueError
        return self.dispatch

    def CoUninitialize(self):
        self.events.append(('done', None, ()))

    def calls(self, name):
        return [a for _, n, a in self.events if n == name]


class Tests(unittest.TestCase):
    def setUp(self):
        self.com = FakeCom()
        self.reg = MagicMock()
        self.reg.QueryValueEx.return_value = (aura._CLSID.lower(), 1)
        self.enterContext(patch.dict(sys.modules, pythoncom=self.com, winreg=self.reg))
        self.target, = aura.list_targets()

    def verify_released(self):
        self.assertFalse(aura._owner.locked())
        self.assertEqual(self.com.calls('ReleaseControl'), [(0,)])
        self.assertEqual(self.com.events[-1], ('done', None, ()))

    def test_read_only_scan_and_registration_change(self):
        self.assertFalse(self.target.reason)
        self.assertNotIn(self.com.name, self.target.title)
        self.reg.OpenKey.assert_called_once_with(self.reg.HKEY_CLASSES_ROOT, r'aura.sdk.1\CLSID')
        self.reg.QueryValueEx.return_value = ('unexpected', 1)
        with self.assertRaises(RuntimeError):
            aura.open_session(self.target)
        self.reg.OpenKey.side_effect = FileNotFoundError()
        with self.assertRaises(RuntimeError):
            aura.list_targets()
        self.assertEqual(self.com.events, [])

    def test_no_release_interface_no_takeover(self):
        self.com.dispatch = Dispatch(self.com, 'v1', methods={'SwitchMode': lambda: None})
        with self.assertRaises(RuntimeError):
            aura.open_session(self.target)
        self.assertEqual(self.com.events, [('init', 0, ()), ('done', None, ())])
        self.assertFalse(aura._owner.locked())

    def test_verified_type_library(self):
        sdk = Dispatch(self.com, 'v1')
        self.com.dispatch = sdk
        attr = SimpleNamespace(typekind=3, wTypeFlags=0)
        library = MagicMock()
        library.GetTypeInfoOfGuid.return_value.GetTypeAttr.return_value = attr
        sdk.GetTypeInfo = MagicMock()
        sdk.GetTypeInfo.return_value.GetContainingTypeLib.return_value = (library, 0)
        sdk.QueryInterface = MagicMock(return_value=self.com.sdk)
        with self.assertRaises(RuntimeError):
            aura.open_session(self.target)
        sdk.QueryInterface.assert_not_called()
        attr.wTypeFlags = 64
        aura.open_session(self.target).close()
        sdk.QueryInterface.assert_called_once_with(aura._SDK2, 'IDispatch')
        self.verify_released()

    def test_explicit_session_and_rgb(self):
        session = aura.open_session(self.target)
        self.addCleanup(session.close)
        self.assertEqual(self.com.calls('SwitchMode'), [()])
        self.assertFalse(self.com.calls('Apply'))
        self.assertTrue(aura.list_targets()[0].reason)
        with self.assertRaises(RuntimeError):
            aura.open_session(self.target)
        self.assertEqual(self.com.calls('SwitchMode'), [()])
        session.write('#12aBCd')
        self.assertEqual(self.com.colors, [0xCDAB12] * 3)
        session.write('#000000')
        self.assertEqual(self.com.colors, [0] * 3)
        self.assertEqual(self.com.calls('Apply'), [(), ()])
        self.assertEqual(self.com.calls('Enumerate'), [(0x11000,)] * 3)
        session.close()
        session.close()
        self.verify_released()
        with self.assertRaises(RuntimeError):
            session.write('#ABCDEF')
        self.assertEqual(self.com.events[-1][0], 'done')

    def test_unsupported_or_ambiguous_never_writes(self):
        for key, value in (('devices', 0), ('devices', 2), ('kind', 0x10000),
                           ('kind', 0x80000), ('name', ''), ('count', 0), ('count', 65535)):
            with self.subTest(key=key, value=value):
                old = getattr(self.com, key)
                setattr(self.com, key, value)
                self.com.events.clear()
                with self.assertRaises(RuntimeError):
                    aura.open_session(self.target)
                self.verify_released()
                self.assertFalse(self.com.calls('Color'))
                self.assertFalse(self.com.calls('Apply'))
                setattr(self.com, key, old)

    def test_changed_device(self):
        for key, value in (('devices', 0), ('devices', 2), ('kind', 0x80000),
                           ('name', 'new'), ('count', 2)):
            with self.subTest(key=key):
                self.com.events.clear()
                old = getattr(self.com, key)
                session = aura.open_session(self.target)
                setattr(self.com, key, value)
                with self.assertRaises(RuntimeError):
                    session.write('#010203')
                setattr(self.com, key, old)
                session.close()
                self.verify_released()
                self.assertFalse(self.com.calls('Color'))
                self.assertFalse(self.com.calls('Apply'))

    def test_static_color_and_thread_affinity(self):
        session = aura.open_session(self.target)
        self.addCleanup(session.close)
        session.check()
        with patch.object(aura.threading, 'get_ident', return_value=-1):
            with self.assertRaises(RuntimeError):
                session.write('#0369fe')
            with self.assertRaises(RuntimeError):
                session.close()
        self.com.devices = 0
        with self.assertRaises(RuntimeError):
            session.check()
        self.assertFalse(self.com.calls('Apply'))
        self.assertFalse(self.com.calls('Color'))
        self.verify_released()

    def test_dispatch_failures_release_once(self):
        for pair in (('sdk', 'Enumerate'), ('collection', 'Item'), ('strip', 'Type'),
                     ('strip', 'Name'), ('strip', 'Lights'), ('lights', 'Count'),
                     ('lights', 'Item'), ('led1', 'Color'), ('strip', 'Apply')):
            with self.subTest(failure=pair):
                self.com.events.clear()
                self.com.failed = pair
                with self.assertRaises(RuntimeError) as error:
                    session = aura.open_session(self.target)
                    session.write('#AACC88')
                self.assertNotIn('fixture-private-error', str(error.exception))
                self.assertFalse(self.com.calls('Apply'))
                self.verify_released()

    def test_release_error_still_closes(self):
        session = aura.open_session(self.target)
        self.com.failed = ('sdk', 'ReleaseControl')
        with self.assertRaisesRegex(RuntimeError, '釋放'):
            session.close()
        session.close()
        self.assertFalse(aura._owner.locked())
        self.assertEqual(self.com.events[-1][0], 'done')

    def test_invalid_input_or_unsuccessful_acquisition(self):
        with self.assertRaises(RuntimeError):
            aura.open_session(aura.Target('other', ''))
        self.assertEqual(self.com.events, [])
        self.com.failed = ('sdk', 'SwitchMode')
        with self.assertRaises(RuntimeError):
            aura.open_session(self.target)
        self.assertFalse(self.com.calls('ReleaseControl'))
        self.assertFalse(aura._owner.locked())
        self.com.failed = None
        for color in ('#fff', '001122', '#112233\n', '#abcdef80', None, 0):
            self.com.events.clear()
            session = aura.open_session(self.target)
            with self.assertRaises(RuntimeError):
                session.write(color)
            session.close()
            self.assertFalse(self.com.calls('Apply'))
            self.assertFalse(self.com.calls('Color'))
            self.verify_released()


if __name__ == '__main__':
    unittest.main()
