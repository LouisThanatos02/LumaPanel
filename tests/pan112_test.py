"""Exercise the 1.12 background offsets with silent, synthetic local fixtures."""
from pathlib import Path
from types import SimpleNamespace
import os
import tempfile
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
app = QGuiApplication.instance() or QGuiApplication([])
from background111_test import (QImage, QPainter, background, ff, layers, media, overlay,
                                never, quiet, read_frames, reading, rgb)


def expected(base, plate, scale, bx, by):
    side = 4 * round(120 * scale / 100)
    picture = base.scaled(side, side, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    result = QImage(480, 480, QImage.Format_ARGB32_Premultiplied)
    result.fill(0xff000000)
    with QPainter(result) as painter:
        painter.drawImage(240 + bx - side//2, 240 + by - side//2, picture)
        painter.drawImage(0, 0, plate)
    return result


def invalid(bg, plate):
    for pct, bad in ((25, 182), (50, -122), (100, 2), (25, 3), (33, -1),
                     (40, False), (50, 0.0), (60, '0'), (75, None)):
        for axis in ('bx', 'by'):
            args = {axis: bad, 'scale': pct}
            try:
                layers.compose(bg, plate, 0, quiet, never, **args)
            except ValueError:
                continue
            raise AssertionError(('invalid displacement accepted', args))


def still(bg, plate):
    count = 0
    for scale in range(25, 101):
        limit = 240 - 2 * round(120 * scale / 100)
        for bx, by in ((limit, limit), (-limit, limit), (limit, -limit), (-limit, -limit)):
            args = dict(scale=scale, bx=bx, by=by)
            actual = layers.compose_image(bg.first, plate, **args)
            ref = expected(bg.first, plate, scale, bx, by)
            assert actual.convertToFormat(ref.format()) == ref, args
            if scale in (25, 73, 99, 100):
                data = layers.compose(bg, plate, 0, quiet, never, **args)
                assert QImage.fromData(data).convertToFormat(ref.format()) == ref
            count += 1
    print('PASS PNG exact offset + plate, 4 extrema at all scales:', count)


def motion(bg, plate, root):
    original = read_frames(bg.clip.path, bg.frames)
    out = root / 'mov.mp4'
    cases = [(25, -180, 180, 3), (50, 120, -120, -1), (73, -42, -36, 10),
             (90, 24, 24, 0), (99, -2, 2, 2), (100, 0, 0, 0)]
    for scale, bx, by, offset in cases:
        job = layers.Worker(layers.compose, bg, plate, offset, scale=scale, bx=bx, by=by)
        job.start()
        assert job.wait(30000) and not job.error, job.error
        if scale == 100:
            assert job.output == layers.compose(bg, plate, offset, quiet, never)
        out.write_bytes(job.output)
        side = 4 * round(120 * scale / 100)
        x, y = 240 + bx - side//2, 240 + by - side//2
        # Choose scanlines within the moved image, clear of both fixed overlays.
        col = next(i for i in range(x+6, x+side-6)
                   if all(not lo-5 < i < hi+5 for lo, hi in ((64,120),(190,226),(320,368))))
        row = next(i for i in range(y+6, y+side-6)
                   if all(not lo-5 < i < hi+5 for lo, hi in ((64,104),(188,240))))
        for index, image in enumerate(read_frames(out, bg.frames)):
            assert [i for i in range(480) if rgb(image, i, row)[0] > 38] == list(range(x, x+side))
            assert [i for i in range(480) if rgb(image, col, i)[0] > 38] == list(range(y, y+side))
            ref = expected(original[(index+offset) % bg.frames], plate, scale, bx, by)
            for point in [(88,204), (222,92), (340,220), (x+side//2, y+side//2),
                          (x+side//4, y+side//4), (x+side-8, y+side-8)]:
                actual_rgb, expected_rgb = rgb(image, *point), rgb(ref, *point)
                assert max(abs(a-b) for a,b in zip(actual_rgb, expected_rgb)) <= 10, (
                    scale, bx, by, index, point, actual_rgb, expected_rgb)
    print('PASS', bg.frames * len(cases), 'frames with signed offsets, 24 fps, wrap and static HUD')


def hud(bg, root):
    layout = overlay.defaults()
    args = dict(scale=50, bx=120, by=-120)
    sample = SimpleNamespace(cpu=33, cpu_temp=74, stamp=1799904345000,
                             gpus=(SimpleNamespace(util=81, temperature=59),))
    plates = overlay.plate(layout), overlay.render(sample, 0, layout)
    assert plates[0] != plates[1]
    # The panned image occupies the upper right only. The time, GPU and CPU
    # fields span the boundary. Check each mode against its own 480px plate.
    for plate in plates:
        ref = expected(bg.first, plate, **args)
        data = layers.compose(bg, plate, 0, quiet, never, **args)
        if not bg.clip.motion:
            assert QImage.fromData(data).convertToFormat(ref.format()) == ref
        else:
            target = root / 'hud.mp4'
            target.write_bytes(data)
            first = read_frames(target, bg.frames)[0]
            # Count bright label pixels separately within the three HUD rows.
            for y in (56, 109, 368):
                def label_count(im):
                    return sum(max(rgb(im, x, j)) > 165
                               for j in range(y-16, y+16) for x in range(64, 416))
                baseline = label_count(ref)
                assert baseline > 50 and abs(label_count(first) - baseline) <= baseline * .3
    print('PASS native and software overlays preserve sensor positions')


def main():
    with tempfile.TemporaryDirectory(prefix='pan112-') as tmp, patch.object(tempfile, 'tempdir', tmp):
        root, plate = Path(tmp), reading()
        frames = [background(i) for i in range(9)]
        pixels = b''.join(bytes(frame.constBits()) for frame in frames)
        for suffix in ('.png', '.gif', '.mp4'):
            print('Testing source', suffix)
            path = root / ('pan' + suffix)
            if suffix == '.png':
                assert background(3).save(str(path))
            else:
                gif = suffix == '.gif'
                opts = (['-filter_complex', 'split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none',
                         '-loop', '0'] if gif else ['-c:v', 'libx264', '-pix_fmt', 'yuv420p'])
                ff('-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-video_size', '480x480',
                   '-framerate', 25 if gif else 24, '-i', 'pipe:0', '-an', *opts, '-y', path, pixels=pixels)
            selection = layers.Selection(media.load(path), media.View(), None, None, suffix)
            bg = layers.prepare(selection, quiet, never)
            try:
                invalid(bg, plate)
                hud(bg, root)
                if bg.clip.motion:
                    motion(bg, plate, root)
                else:
                    still(bg, plate)
            finally:
                bg.folder.cleanup()
        assert not list(root.glob('Luma*'))
        print('PASS both axes reject odd/out-of-range/non-integer offsets, temp folders cleaned')


if __name__ == '__main__':
    main()
