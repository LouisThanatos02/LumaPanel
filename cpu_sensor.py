"""Read MSI Afterburner's public MAHM v2 system CPU temperature, without retaining a mapping."""
import ctypes
import struct
import time


SOURCE = 'MSI Afterburner'
# MSI Afterburner SDK, Include/MAHMSharedMemory.h. time is 32-bit on both ABIs.
_HEADER = struct.Struct('<5IiII')
_TAIL = struct.Struct('<f12xII')  # data, skip min/max/flags, dwGpu, dwSrcId
_SIGNATURE = 0x4D41484D
_FILE_MAP_READ = 4
_GLOBAL = 0xFFFFFFFF
_CPU_TEMP = 0x80
_NAMES = (b'cpu temperature', b'cpu package', b'cpu package temperature', b'cpu (tctl/tdie)', b'cpu tctl/tdie')
_CELSIUS = (b'\xb0C', b'\xc2\xb0C', b'C')
_MAX_AGE = 4


def _layout(header):
    if len(header) < _HEADER.size:
        return None
    signature, version, start, count, stride, stamp, _, _ = _HEADER.unpack_from(header)
    if (signature != _SIGNATURE or version >> 16 != 2
            or not _HEADER.size <= start <= 4096 or not 1 <= count <= 1024
            or not 5 * 260 + _TAIL.size <= stride <= 4096
            or not 0 <= time.time() - stamp <= _MAX_AGE):
        return None
    return start, count, stride


def _parse(data):
    layout = _layout(data)
    if not layout:
        return None
    start, count, stride = layout
    end = start + count * stride
    if len(data) < end:
        return None
    result = None
    for offset in range(start, end, stride):
        value, index, kind = _TAIL.unpack_from(data, offset + 5 * 260)
        if kind != _CPU_TEMP or index != _GLOBAL:
            continue
        name = data[offset:offset+260].split(b'\0', 1)[0].strip().lower()
        unit = data[offset+260:offset+520].split(b'\0', 1)[0].strip()
        if name not in _NAMES or unit not in _CELSIUS:
            continue
        if result is not None or not 0 < value <= 150:
            return None
        result = value
    return result


def _snapshot():
    kernel = ctypes.windll.kernel32
    connect = kernel.OpenFileMappingW
    connect.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    connect.restype = ctypes.c_void_p
    view = kernel.MapViewOfFile
    view.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
    view.restype = ctypes.c_void_p
    handle = connect(_FILE_MAP_READ, False, 'MAHMSharedMemory')
    if not handle:
        return b''

    def copy(size):
        address = view(handle, _FILE_MAP_READ, 0, 0, size)
        if not address:
            return b''
        try:
            return ctypes.string_at(address, size)
        finally:
            kernel.UnmapViewOfFile(ctypes.c_void_p(address))

    try:
        # Map the fixed header first, then request only the bounded monitoring
        # entries. The GPU identity table that follows is never read.
        header = copy(_HEADER.size)
        layout = _layout(header)
        if not layout:
            return b''
        start, count, stride = layout
        data = copy(start + count * stride)
        if data[:_HEADER.size] != header or copy(_HEADER.size) != header:
            return b''
        return data
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def read():
    """Return a fresh global reading in Celsius or None. Never start a provider."""
    try:
        return _parse(_snapshot())
    except (AttributeError, OSError, ValueError, struct.error, ctypes.ArgumentError):
        return None
