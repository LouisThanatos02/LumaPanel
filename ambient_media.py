"""Sample only the visible round crop. No desktop capture or panel communication."""
from dataclasses import dataclass, replace
from hashlib import sha256
import math
from pathlib import Path
import subprocess
from threading import Event, Lock, Thread
from time import monotonic

from PySide6.QtGui import QImage, QPainter

import capacity
from framing import paint_frame
import media

_HZ = 5
_SIDE = 32
_PIXELS = tuple(3*(y*_SIDE+x) for y in range(_SIDE) for x in range(_SIDE)
                if (2*x+1-_SIDE)**2 + (2*y+1-_SIDE)**2 <= _SIDE**2)
_INVALID = '無法讀取追色素材，請重新載入或投放。'
_CHANGED = '追色素材已變更，請重新載入或投放。'


@dataclass(frozen=True)
class Source:
    path: Path
    clip: media.Clip | None
    view: media.View | None
    digest: bytes | None

    @classmethod
    def from_clip(cls, clip, view):
        # Clip is immutable, but View.rect clamps offsets in-place.
        return cls(clip.path, clip, replace(view), None)

    @classmethod
    def from_render(cls, path, digest=None):
        return cls(Path(path), None, None, digest)


def _color(image, clip=None, view=None):
    if image.isNull():
        raise RuntimeError(_INVALID)
    tile = QImage(_SIDE, _SIDE, QImage.Format_RGB888)
    tile.fill(0)
    with QPainter(tile) as painter:
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if clip is None:
            painter.drawImage(tile.rect(), image)
        else:
            painter.translate(_SIDE/2, _SIDE/2)
            paint_frame(painter, clip, replace(view), image, _SIDE/2)
    pixels = tile.constBits()
    # Exclude black padding; prefer saturated colors over white highlights.
    red = green = blue = total = 0
    for i in _PIXELS:
        r, g, b = pixels[i], pixels[i+1], pixels[i+2]
        peak = max(r, g, b)
        if peak < 10:
            continue
        weight = 32 + peak - min(r, g, b)
        red += r * weight
        green += g * weight
        blue += b * weight
        total += weight
    return bytes(round(c/(total or 1)) for c in (red, green, blue))


def _duration(data):
    """Read the movie timescale of our own faststart renders to avoid loop drift."""
    # The muxer writes an ordinary moov/mvhd, with 32- or 64-bit dates.
    pos = 0
    while pos+8 <= len(data):
        size = int.from_bytes(data[pos:pos+4], 'big')
        if size < 8 or pos+size > len(data):
            break
        if data[pos+4:pos+8] == b'moov':
            if data[pos+12:pos+16] != b'mvhd':
                break
            version = data[pos+16:pos+17]
            if version not in (b'\0', b'\1'):
                break
            width = 4 if version == b'\0' else 8
            i = pos+20+2*width
            if i+4+width > pos+size:
                break
            scale = int.from_bytes(data[i:i+4], 'big')
            ticks = int.from_bytes(data[i+4:i+4+width], 'big')
            if scale and 0 < ticks <= scale*86400:
                return ticks/scale
            break
        pos += size
    return 0.0


def _feed(pipe, data):
    try:
        with pipe:
            pipe.write(data)
    except OSError:
        # Cancellation and early decoder failures close the read end.
        pass


def _render_bytes(source, stop):
    # The application may replace its casting cache during a preview. Release
    # the file before decoding and never create another on-disk copy.
    with source.path.open('rb') as file:
        count = file.seek(0, 2)
        if not 0 < count <= capacity.LIMIT:
            raise RuntimeError(_INVALID)
        file.seek(0)
        data = bytearray(count)
        target = memoryview(data)
        for pos in range(0, count, 1024*1024):
            if stop.is_set():
                return None
            part = target[pos:pos+1024*1024]
            if file.readinto(part) != len(part):
                raise RuntimeError(_CHANGED)
        if file.read(1):
            raise RuntimeError(_CHANGED)
    if source.digest is not None and sha256(data).digest() != source.digest:
        raise RuntimeError(_CHANGED)
    return data


class Sampler:
    """One decoder pass per session, keeping three color bytes per time sample.

    The caller owns read/close. The decoder only appends colors; read never
    waits for a pipe and never replays a queue of samples for missed ticks.
    """
    def __init__(self, source, offset=0.0):
        self._source = source
        self._start = monotonic() - max(0.0, offset)
        self._colors = bytearray()
        self._period = 0.0
        self._last = None
        self._last_time = 0
        self._error = ''
        self._stop = Event()
        self._gate = Lock()
        self._proc = None
        self._progress = monotonic()
        self._thread = Thread(target=self._run, name='LumaPanel-color', daemon=True)
        self._thread.start()

    def _run(self):
        try:
            self._prepare()
            if not self._colors and not self._stop.is_set():
                self._error = _INVALID
        except RuntimeError as ex:
            self._error = str(ex)
        except Exception:
            self._error = _INVALID

    def _prepare(self):
        if self._stop.is_set():
            return
        src = self._source
        clip = src.clip
        path = src.path
        payload = None
        if clip is None:
            if path.suffix.lower() not in ('.png', '.mp4'):
                raise RuntimeError(_INVALID)
            payload = _render_bytes(src, self._stop)
            if payload is None:
                return
            if path.suffix.lower() == '.png':
                self._colors.extend(_color(QImage.fromData(payload, 'PNG')))
                return
            self._period = _duration(payload)
            inputs = media.source('pipe:0')
        else:
            if path.suffix.lower() not in media.ACCEPT:
                raise RuntimeError(_INVALID)
            if clip.key and media.file_key(path) != clip.key:
                raise RuntimeError(_CHANGED)
            if not clip.motion:
                self._colors.extend(_color(QImage.fromData(clip.first), clip, src.view))
                return
            self._period = clip.seconds
            inputs = clip.inputs()
            if clip.start:
                inputs = ['-noaccurate_seek', *inputs]

        # A normalized image is stretched back by paint_frame using the clip's
        # original aspect ratio, rotation, zoom, pan and fit/fill geometry.
        filters = f'fps={_HZ}:start_time=0:round=up,scale=96:96:flags=area,setsar=1'
        cmd = [media.FFMPEG, *media.BASE, '-loglevel', 'error', *inputs,
               '-vf', filters, '-threads:v', '1', '-pix_fmt', 'rgba',
               '-f', 'rawvideo', 'pipe:1']
        with self._gate:
            if self._stop.is_set():
                return
            self._proc = proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE if payload is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=media.FLAGS)
        feeder = None
        try:
            if payload is not None:
                feeder = Thread(target=_feed, args=(proc.stdin, payload), daemon=True)
                feeder.start()
                payload = None
            while not self._stop.is_set():
                data = proc.stdout.read(96*96*4)
                if not data:
                    break
                if len(data) != 96*96*4 or len(self._colors) >= 3*_HZ*86400:
                    raise RuntimeError(_INVALID)
                image = QImage(data, 96, 96, QImage.Format_RGBA8888)
                self._colors.extend(_color(image, clip, src.view))
                self._progress = monotonic()
            if proc.wait(timeout=3) and not self._stop.is_set():
                raise RuntimeError(_INVALID)
            if not self._period:
                self._period = len(self._colors)/(3*_HZ)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
            if feeder and feeder.ident is not None:
                feeder.join()
            if proc.stdin is not None and not proc.stdin.closed:
                proc.stdin.close()
            with self._gate:
                self._proc = None

    def read(self):
        if self._stop.is_set():
            return None
        if self._error:
            raise RuntimeError(self._error)
        now = monotonic()
        if self._thread.is_alive() and now - self._progress > 20:
            raise RuntimeError('追色素材讀取逾時，請改用較短的影片或已投放成品。')
        elapsed = max(0.0, now - self._start)
        pos = elapsed % self._period if self._period > 0 else elapsed
        index = int(pos*_HZ)
        length = len(self._colors)//3
        if not length or (index >= length and self._thread.is_alive()):
            return None
        index = min(index, length - 1)
        latest = self._colors[3*index:3*index+3]
        if self._last is None:
            self._last = tuple(latest)
        else:
            blend = 1-math.exp(-max(0., now-self._last_time)/.32)
            self._last = tuple(a+(b-a)*blend for a, b in zip(self._last, latest))
        self._last_time = now
        return '#' + ''.join(f'{round(v):02X}' for v in self._last)

    def close(self):
        self._stop.set()
        with self._gate:
            if self._proc is not None and self._proc.poll() is None:
                self._proc.kill()
        self._thread.join(timeout=2)
