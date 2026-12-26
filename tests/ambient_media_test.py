"""Offline synthetic tests for crop-aware, looping ambient color."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from PySide6.QtGui import QColor, QImage, QPainter

import ambient_media as ambient
import media


def fixture(root, ext):
    path = root / ('colors.' + ext)
    subprocess.run([media.FFMPEG, *media.BASE, '-loglevel', 'error',
                    '-f', 'lavfi', '-i', 'color=c=red:s=160x90:r=10:d=1',
                    '-f', 'lavfi', '-i', 'color=c=blue:s=160x90:r=10:d=1',
                    '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0',
                    '-g', '10', '-movflags', '+faststart', '-threads:v', '1', str(path)],
                   check=True, timeout=15, creationflags=media.FLAGS)
    return path


def wait(sampler):
    sampler._thread.join(5)
    assert not sampler._thread.is_alive()
    assert sampler._proc is None


def check_error(source):
    s = ambient.Sampler(source)
    try:
        wait(s)
        try:
            s.read()
        except RuntimeError as error:
            assert '素材' in str(error)
        else:
            raise AssertionError('invalid input accepted')
    finally:
        s.close()


def color_at(source, offset):
    with patch.object(ambient, 'monotonic', return_value=100):
        s = ambient.Sampler(source, offset=offset)
        try:
            wait(s)
            return s.read()
        finally:
            s.close()


def stills(root):
    path = root/'photo.png'
    image = QImage(320, 160, QImage.Format_ARGB32)
    image.fill(QColor('#FF5300'))
    with QPainter(image) as painter:
        painter.fillRect(160, 0, 160, 160, QColor('#005BD2'))
    assert image.save(str(path))
    clip = media.load(path)
    view = media.View(x=999)
    with patch.object(Path, 'open', side_effect=AssertionError('GUI I/O')), \
            patch.object(Path, 'stat', side_effect=AssertionError('GUI I/O')):
        src = ambient.Source.from_clip(clip, view)
        rendered = ambient.Source.from_render(path, b'bad')
    view.x = -500
    with patch.object(ambient.subprocess, 'Popen', side_effect=AssertionError('static decoder')):
        assert color_at(src, 100) == '#FF5300'
        assert color_at(ambient.Source.from_clip(clip, view), 0) == '#005BD2'
        assert view.x == -500
        assert color_at(ambient.Source.from_clip(clip, media.View(angle=90, y=500)), 0) == '#FF5300'
        assert color_at(ambient.Source.from_clip(clip, media.View(angle=270, y=500)), 0) == '#005BD2'
        # A rendered circular panel has no second crop. The square's corners do not count.
        image = QImage(480, 480, QImage.Format_ARGB32)
        image.fill(QColor('#2A8A43'))
        with QPainter(image) as painter:
            painter.fillRect(0, 0, 60, 60, QColor('#CC0000'))
        assert image.save(str(path))
        assert color_at(ambient.Source.from_render(path), 0) == '#2A8A43'
        check_error(src)
        check_error(rendered)
        check_error(ambient.Source.from_render(root/'missing.mp4'))


def moving(root):
    for ext in ('mp4', 'gif'):
        path = fixture(root, ext)
        clip = media.load(path)
        src = ambient.Source.from_clip(replace(clip, start=.4, end=1.6), media.View())
        assert QColor(color_at(src, 0)).red() > 235
        assert QColor(color_at(src, .9)).blue() > 235
        assert QColor(color_at(src, 1.4)).red() > 235
        if ext != 'mp4':
            continue
        data = path.read_bytes()
        source = ambient.Source.from_render(path, sha256(data).digest())
        with patch.object(ambient, 'monotonic', return_value=10) as clock:
            s = ambient.Sampler(source, offset=1.25)
            try:
                wait(s)
                assert len(s._colors) == 30 and abs(s._period-2) < .01
                assert QColor(s.read()).blue() > 235
                # Once decoded, replacing the cached render must not recolor a previous cast.
                path.write_bytes(b'new render')
                clock.return_value = 10.7
                assert QColor(s.read()).blue() > 235
                clock.return_value = 10.9
                transition = QColor(s.read())
                assert 30 < transition.red() < 200 and 30 < transition.blue() < 200
                clock.return_value = 11.7
                assert QColor(s.read()).red() > 225
            finally:
                s.close()
            assert s.read() is None
            check_error(source)
        path.write_bytes(data)
        # Stop while FFmpeg is waiting for its first input byte.
        started = Event()

        def stalled(pipe, payload):
            started.set()

        with patch.object(ambient, '_feed', stalled):
            s = ambient.Sampler(source)
            try:
                assert started.wait(timeout=3)
                proc = s._proc
                assert proc and proc.poll() is None
            finally:
                s.close()
            assert proc.poll() is not None and not s._thread.is_alive()
            assert proc.stdin.closed and proc.stdout.closed
        with patch.object(ambient.capacity, 'LIMIT', len(data)-1):
            check_error(source)
        for _ in range(3):
            s = ambient.Sampler(source)
            s.close()
            s.close()
            assert not s._thread.is_alive() and s._proc is None
        path.unlink()


if __name__ == '__main__':
    with TemporaryDirectory() as directory:
        root = Path(directory)
        stills(root)
        moving(root)
    print('PASS crop, rotation, round mask, GIF, MP4, timeline offsets, fades, cache replacement, cancellation')
