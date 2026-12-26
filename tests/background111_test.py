"""Offline overlay checks with generated stills and silent, frame-coded GIF and MP4 clips."""
from pathlib import Path
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QColor, QImage, QPainter
import media
import overlay
import overlay_media as layers


app = QCoreApplication.instance() or QCoreApplication([])


def quiet(*_):
    pass


def never():
    return False


def ff(*args, pixels=None):
    result = subprocess.run([media.FFMPEG, *media.BASE, *map(str, args)], input=pixels,
                            capture_output=True, timeout=40, creationflags=media.FLAGS)
    assert result.returncode == 0, result.stderr[-1200:]
    return result


def background(i):
    value = 80 + i*16
    image = QImage(480, 480, QImage.Format_RGB888)
    image.fill(QColor(value, value, value))
    with QPainter(image) as p:
        p.fillRect(64, 84, 112, 72, QColor(238, 238, 238))
    return image


def reading():
    layer = QImage(480, 480, QImage.Format_ARGB32_Premultiplied)
    layer.fill(0)
    with QPainter(layer) as p:
        p.fillRect(64, 188, 56, 32, QColor(248, 32, 24))
        p.fillRect(320, 200, 48, 40, QColor(18, 112, 240, 128))
        # A fixed digit on the transparent plate, above the smallest background.
        p.fillRect(190, 64, 36, 8, QColor('white'))
        p.fillRect(218, 72, 8, 32, QColor('white'))
    return layer


def read_frames(path, count):
    p = ff('-copyts', '-i', path, '-map', '0:V:0', '-an', '-vf', 'showinfo', '-fps_mode', 'passthrough',
           '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1')
    assert b'Audio:' not in p.stderr and re.search(rb'Video: h264[^\r\n]*480x480[^\r\n]*24 fps', p.stderr)
    tb = re.search(rb'config in time_base:\s*(\d+)/(\d+), frame_rate: 24/1', p.stderr)
    assert tb
    num, den = map(int, tb.groups())
    stamps = list(map(int, re.findall(rb'\bn:\s*\d+\s+pts:\s*(-?\d+)', p.stderr)))
    duration = list(map(int, re.findall(rb'\bduration:\s*(\d+)', p.stderr)))
    assert len(stamps) == len(duration) == count
    for i, (time, delta) in enumerate(zip(stamps, duration)):
        assert time*num*24 == i*den and delta*num*24 == den
    stride = 480*480*3
    assert len(p.stdout) == count*stride
    return [QImage(p.stdout[i:i+stride], 480, 480, QImage.Format_RGB888).copy()
            for i in range(0, len(p.stdout), stride)]


def worker(bg, layer, scale, offset):
    job = layers.Worker(layers.compose, bg, layer, offset, token=threading.Event(), scale=scale)
    job.start()
    assert job.wait(30000) and not job.error, job.error
    assert type(job.output) is bytes
    return job.output


def rgb(image, x, y):
    return image.pixelColor(x, y).getRgb()[:3]


def verify(image, base, percent, motion=False):
    side = 4 * round(120*percent/100)
    edge = (480 - side)//2
    assert overlay.background_side(percent) == side
    assert image.width() == image.height() == 480
    # Scan through two rows/columns that never touch the sensor plate.
    inside = list(range(edge, edge + side))
    for horizontal in (True, False):
        actual = [i for i in range(480) if (rgb(image, i, 260) if horizontal else rgb(image, 240, i))[0] > 38]
        assert actual == inside, (percent, horizontal, actual[:3], actual[-3:], edge)
    if edge:
        for x, y in ((0, 260), (479, 260), (240, 0), (240, 479), (0, 0), (479, 479)):
            assert max(rgb(image, x, y)) <= (8 if motion else 0), (percent, x, y, rgb(image, x, y))
            assert image.pixelColor(x, y).alpha() == 255
    # The red label must keep both its position and extent even over black.
    def red(x, y):
        r, g, _ = rgb(image, x, y)
        return r - g > 110
    assert [x for x in range(480) if red(x, 204)] == list(range(64, 120))
    assert [y for y in range(480) if red(88, y)] == list(range(188, 220))
    assert min(rgb(image, 222, 92)) >= 245
    # The off-centre white marker, unlike the label, follows the scaled background.
    assert min(rgb(image, edge+side//4, edge+side//4)) >= 229
    grey = rgb(base, 240, 260)[0]
    assert abs(rgb(image, 240, 260)[0] - grey) <= (5 if motion else 0)
    under = grey if 340 < edge+side else 0
    expect = [(under*127+c*128+127)//255 for c in (18, 112, 240)]
    actual = rgb(image, 340, 220)
    assert max(abs(a-b) for a, b in zip(actual, expect)) <= (8 if motion else 1), (percent, actual, expect)


def still(bg, layer):
    previous = bg.first.copy()
    with QPainter(previous) as painter:
        painter.drawImage(0, 0, layer)
    assert layers.png(previous) == layers.compose(bg, layer, 0, quiet, never)
    assert layers.compose_image(bg.first, layer, scale=100) == previous
    for scale in range(25, 101):
        image = layers.compose_image(bg.first, layer, scale=scale)
        verify(image, bg.first, scale)
        if scale in (25, 33, 50, 73, 99, 100):
            decoded = QImage.fromData(worker(bg, layer, scale, 0), 'PNG')
            assert decoded.convertToFormat(image.format()) == image
    for bad in (24, 101, True, 33.5):
        try:
            layers.compose(bg, layer, 0, quiet, never, scale=bad)
        except ValueError:
            continue
        raise AssertionError('invalid scale accepted')
    print('PASS PNG 25..100%, exact edge and sensor positions, opaque black bars, alpha and byte-identical 100%')


def motion(bg, layer, root, label):
    n = bg.frames
    reference = read_frames(bg.clip.path, n)
    assert n == 9 and len({rgb(im, 240, 260)[0] for im in reference}) == n
    target = root/'scaled.mp4'
    for scale, offset in ((100, 0), (99, 1), (73, n-1), (50, n+2), (33, n//2), (25, -1)):
        data = worker(bg, layer, scale, offset)
        if scale == 100:
            assert data == layers.compose(bg, layer, offset, quiet, never)
        target.write_bytes(data)
        for i, image in enumerate(read_frames(target, n)):
            verify(image, reference[(offset+i) % n], scale, True)
    print('PASS', label, 6*n, 'frames at 24 fps, offsets including wraparound, 6 scales, transparent plate unchanged')


def main():
    with tempfile.TemporaryDirectory(prefix='bg111-test-') as tmp, patch.object(tempfile, 'tempdir', tmp):
        root = Path(tmp)
        layer = reading()
        layer_bytes = layers.png(layer)
        images = [background(i) for i in range(9)]
        pixels = b''.join(bytes(image.constBits()) for image in images)
        for suffix in ('.png', '.gif', '.mp4'):
            source = root / ('source' + suffix)
            if suffix == '.png':
                assert background(2).save(str(source), 'PNG')
            else:
                gif = suffix == '.gif'
                opts = (['-filter_complex', 'split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none',
                         '-loop', '0'] if gif else ['-c:v', 'libx264', '-profile:v', 'baseline',
                                                   '-pix_fmt', 'yuv420p', '-g', '6', '-crf', '14'])
                ff('-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-video_size', '480x480',
                   '-framerate', 25 if gif else 24, '-i', 'pipe:0', '-an', *opts, '-y', source, pixels=pixels)
            original = source.read_bytes()
            choice = layers.Selection(media.load(source), media.View(), None, None, suffix)
            bg = layers.prepare(choice, quiet, never)
            try:
                if bg.clip.motion:
                    motion(bg, layer, root, suffix)
                else:
                    still(bg, layer)
                token = threading.Event()
                token.set()
                job = layers.Worker(layers.compose, bg, layer, 1, token=token, scale=25)
                job.start()
                assert job.wait(10000) and job.output is None and '取消' in job.error
                assert bg.digest == hashlib.sha256(bg.clip.path.read_bytes()).digest()
                assert source.read_bytes() == original and layers.png(layer) == layer_bytes
            finally:
                bg.folder.cleanup()
        assert not list(root.glob('Luma*'))
        print('PASS worker kwargs, cancellation, unmodified originals/overlays and temporary cleanup')


if __name__ == '__main__':
    main()
