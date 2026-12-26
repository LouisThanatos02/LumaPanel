"""ASUS Aura SDK 3.1 fallback for a single motherboard LED-strip device.

Discovery is strictly a ProgID registration check. SwitchMode is global and must
precede device enumeration. ReleaseControl resets ALL Aura devices to defaults.
See ASUS IAuraSdk / IAuraSdk2, https://www.asus.com/microsite/aurareadydevportal/
"""
from dataclasses import dataclass
import re
import threading

_CLSID = '{05921124-5057-483E-A037-E9497B523590}'
_SDK2 = '{EE69DBAE-33FF-4E45-B378-01797A59852D}'
_STRIP = 0x00011000
_TITLE = 'Aura 主機板燈條 · 僅查註冊，未驗證接頭'
_MISSING = '未找到 ASUS Aura SDK。請確認 Lighting Service 和主機板 HAL 已安裝。'
_UNSUPPORTED = '無法確認 Aura SDK 支援釋放控制權，未接管燈效。'
_UNCERTAIN = 'Aura 未回報唯一可辨識的主機板燈條，請改用 Windows 燈控。'
_CHANGED = 'Aura 燈條或連線已變更，請停止其他燈控後重新讀取。'
_OFFLINE = '無法存取 Aura 燈效，請確認服務可用且沒有其他程式控制。'
_RELEASE = '無法確認已釋放 Aura 控制權，請檢查華碩燈效設定。'
_BUSY = '圓映已在使用 Aura，請先停止目前燈效。'
_owner = threading.Lock()


@dataclass(frozen=True)
class Target:
    title: str
    reason: str


def _registered():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r'aura.sdk.1\CLSID') as key:
            clsid = winreg.QueryValueEx(key, '')[0]
        return isinstance(clsid, str) and clsid.upper() == _CLSID
    except (OSError, ImportError):
        return False


def list_targets() -> list[Target]:
    if not _registered():
        raise RuntimeError(_MISSING)
    return [Target(_TITLE, _BUSY if _owner.locked() else '')]


def _sdk2(com):
    """Obtain Automation bindings without generating wrappers or writing a cache."""
    obj = com.CoCreateInstance(com.MakeIID(_CLSID), None,
                               com.CLSCTX_INPROC_SERVER | com.CLSCTX_LOCAL_SERVER,
                               com.IID_IDispatch)
    iid = com.MakeIID(_SDK2)
    # Some installations expose ReleaseControl on the default dispatch.
    try:
        obj.GetIDsOfNames('ReleaseControl')
    except com.com_error:
        # Never assume a custom interface's vtable layout. Only use the SDK2
        # dispatch adapter when the installed type library declares IDispatch.
        library, _ = obj.GetTypeInfo().GetContainingTypeLib()
        attr = library.GetTypeInfoOfGuid(iid).GetTypeAttr()
        if not (attr.typekind == com.TKIND_DISPATCH or
                (attr.typekind == com.TKIND_INTERFACE and
                 attr.wTypeFlags & com.TYPEFLAG_FDUAL)):
            raise RuntimeError(_UNSUPPORTED)
        obj = obj.QueryInterface(iid, com.IID_IDispatch)
    return obj


# IDispatch::Invoke flags. Only these standard Automation operations are used.
_METHOD, _GET, _PUT = 1, 2, 4


def _property(obj, name, *args):
    return obj.Invoke(obj.GetIDsOfNames(name), 0, _GET, True, *args)


class _Aura:
    def __init__(self):
        self.com = self.sdk = None
        self.acquired = False

    def start(self):
        try:
            import pythoncom as com
            com.CoInitializeEx(com.COINIT_MULTITHREADED)
            self.com = com
            self.sdk = _sdk2(com)
            self.release = self.sdk.GetIDsOfNames('ReleaseControl')
            self.enumerate = self.sdk.GetIDsOfNames('Enumerate')
            switch = self.sdk.GetIDsOfNames('SwitchMode')
            ids = (self.release, self.enumerate, switch)
            if len(set(ids)) != 3 or any(type(i) is not int or i < 0 for i in ids):
                raise ValueError
        except Exception:
            raise RuntimeError(_UNSUPPORTED) from None
        self.sdk.Invoke(switch, 0, _METHOD, False)
        self.acquired = True

    def strip(self):
        devices = self.sdk.Invoke(self.enumerate, 0, _METHOD, True, _STRIP)
        device_count = _property(devices, 'Count')
        if type(device_count) is not int or device_count != 1:
            raise RuntimeError(_UNCERTAIN)
        device = _property(devices, 'Item', 0)
        if _property(device, 'Type') != _STRIP:
            raise RuntimeError(_UNCERTAIN)
        name = _property(device, 'Name')
        lights = _property(device, 'Lights')
        count = _property(lights, 'Count')
        if (type(name) is not str or not name.strip() or
                type(count) is not int or not 1 <= count <= 4096):
            raise RuntimeError(_UNCERTAIN)
        return (name, count), device, lights

    def update(self, identity, rgb=None):
        current, device, lights = self.strip()
        if current != identity:
            raise RuntimeError(_CHANGED)
        if rgb is None:  # Still attached, no LED update needed.
            return
        # IAuraRgbLight.Color stores red in the low byte and blue in bits 16-23.
        packed = int.from_bytes(rgb, 'little')
        item = lights.GetIDsOfNames('Item')
        for index in range(current[1]):
            led = lights.Invoke(item, 0, _GET, True, index)
            led.Invoke(led.GetIDsOfNames('Color'), 0, _PUT, False, packed)
        device.Invoke(device.GetIDsOfNames('Apply'), 0, _METHOD, False)

    def close(self):
        try:
            if self.acquired:
                self.acquired = False
                self.sdk.Invoke(self.release, 0, _METHOD, False, 0)
        finally:
            self.sdk = None
            if self.com is not None:
                com, self.com = self.com, None
                com.CoUninitialize()


class Session:
    def __init__(self, sdk):
        self._sdk = sdk
        self._thread = threading.get_ident()
        self._identity = None

    def _check(self):
        if self._thread != threading.get_ident():
            raise RuntimeError('請在同一個燈效工作執行緒操作 Aura。')

    def _refresh(self, rgb=None):
        self._check()
        if self._sdk is None:
            raise RuntimeError('Aura 連線已結束，請重新讀取。')
        try:
            self._sdk.update(self._identity, rgb)
            return
        except Exception:
            # Leave the exception scope first so all nested dispatch references
            # are gone before calling CoUninitialize on this thread.
            pass
        self.close()
        raise RuntimeError(_CHANGED)

    def check(self):
        self._refresh()

    def write(self, color: str):
        if type(color) is not str or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            self.close()
            raise RuntimeError('請輸入 #RRGGBB 格式的顏色。')
        self._refresh(bytes.fromhex(color[1:]))

    def close(self):
        self._check()
        sdk, self._sdk = self._sdk, None
        if sdk is not None:
            try:
                sdk.close()
            except Exception:
                raise RuntimeError(_RELEASE) from None
            finally:
                _owner.release()


def open_session(target: Target) -> Session:
    """Only after explicit confirmation of global takeover and global reset."""
    if type(target) is not Target or target != Target(_TITLE, ''):
        raise RuntimeError(_UNCERTAIN)
    if not _registered():
        raise RuntimeError(_MISSING)
    if not _owner.acquire(blocking=False):
        raise RuntimeError(_BUSY)
    session = Session(_Aura())
    try:
        session._sdk.start()
        session._identity = session._sdk.strip()[0]
        return session
    except Exception as exc:
        message = str(exc) if str(exc) in (_UNSUPPORTED, _UNCERTAIN) else _OFFLINE
    session.close()
    raise RuntimeError(message)
