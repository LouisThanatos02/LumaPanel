"""Use the Windows identity of this process, never an adjacent manifest alone."""
from functools import lru_cache
import os
from pathlib import Path
import sys
from xml.etree import ElementTree


NAME = 'LouisThanatos02.LumaPanel'
APP_ID = 'LumaPanel'
_FOUNDATION = '{http://schemas.microsoft.com/appx/manifest/foundation/windows10}'
_UAP3 = '{http://schemas.microsoft.com/appx/manifest/uap/windows10/3}'


def _current_string(func):
    import ctypes
    from ctypes import wintypes
    func.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR]
    func.restype = wintypes.LONG
    size = wintypes.DWORD()
    if func(ctypes.byref(size), None) != 122 or not 1 < size.value <= 32768:
        return ''
    buf = ctypes.create_unicode_buffer(size.value)
    return buf.value if func(ctypes.byref(size), buf) == 0 else ''


@lru_cache(maxsize=1)
def package_root():
    if sys.platform != 'win32':
        return None
    try:
        import ctypes
        kernel = ctypes.WinDLL('kernel32')
        app = _current_string(kernel.GetCurrentApplicationUserModelId)
        family = _current_string(kernel.GetCurrentPackageFamilyName)
        if family.rpartition('_')[0] != NAME or app != family + '!' + APP_ID:
            return None
        path = _current_string(kernel.GetCurrentPackagePath)
        if path and (Path(path) / 'LumaPanel.exe').samefile(sys.executable):
            return Path(path)
    except (AttributeError, OSError, ValueError):
        pass
    return None


def _declared(manifest):
    xml = ElementTree.parse(manifest)
    identity = xml.find(_FOUNDATION+'Identity')
    if identity is None or identity.get('Name') != NAME:
        return False
    for app in xml.findall(f'{_FOUNDATION}Applications/{_FOUNDATION}Application'):
        if app.get('Id') != APP_ID or app.get('Executable', '').lower() != 'lumapanel.exe':
            continue
        for ext in app.findall(f'{_FOUNDATION}Extensions/{_UAP3}Extension'):
            if ext.get('Category') == 'windows.appExtension':
                return any(e.get('Name') == 'com.microsoft.windows.lighting'
                           for e in ext.findall(_UAP3+'AppExtension'))
    return False


def ambient_supported():
    folder = package_root()
    if folder is None:
        return False
    try:
        return sys.getwindowsversion().build >= 22621 and _declared(folder/'AppxManifest.xml')
    except (AttributeError, OSError, ValueError, ElementTree.ParseError):
        return False


def data_root(portable):
    """Installed packages are read-only. Keep the standalone build fully portable."""
    if package_root() is None:
        return portable
    folder = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData'/'Local') / 'LumaPanel'
    folder.mkdir(parents=True, exist_ok=True)
    return folder
