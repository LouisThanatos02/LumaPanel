"""Build a silent 24 fps favorites reel. Copy H.264 unless a range conversion is needed."""
from dataclasses import dataclass
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

import capacity
import media
from sources import check_cancelled, fingerprint


@dataclass(frozen=True)
class MixResult:
    path: Path
    digest: bytes
    counts: tuple[int, ...]
    copied: int
    reused: int
    rendered: int


@dataclass(frozen=True)
class _Part:
    path: Path
    digest: bytes


_LIMIT = '收藏輪播超過 100 MiB，請減少項目或縮短圖片停留時間。'
_FRAMES = '無法核對收藏輪播的影格數，請重新選擇收藏。'
# Untagged 480px clips default to limited BT.601. Make that explicit in their
# SPS so a preceding BT.709/2020 segment cannot change their interpretation.
_COLOR = ('h264_metadata=video_full_range_flag=0:colour_primaries=6:'
          'transfer_characteristics=6:matrix_coefficients=6')


def _digest(path, cancelled):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('輪播暫存檔異常，請重試。')
    if not 0 < info.st_size <= capacity.LIMIT:
        raise ValueError(_LIMIT)
    return bytes.fromhex(fingerprint(path, cancelled))


def _valid(part, cancelled):
    try:
        return part is not None and _digest(part.path, cancelled) == part.digest
    except (OSError, ValueError):
        return False


def _video_options(source, cancelled):
    # The original single-video encoder can inherit the source's matrix and
    # range. Ask the bundled decoder about the first frame, never a user path.
    args = [media.FFMPEG, *media.BASE, *media.source(source), '-frames:v', '1',
            '-vf', 'showinfo', '-f', 'null', '-']
    deadline = time.monotonic() + 15
    check_cancelled(cancelled)
    with subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                          creationflags=media.FLAGS) as proc:
        try:
            while True:
                check_cancelled(cancelled)
                try:
                    _, info = proc.communicate(timeout=.12)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        raise ValueError('核對收藏影片逾時，請重試。')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    check_cancelled(cancelled)
    color = re.search(rb'color_range:(\w+)\s+color_space:(\w+)', info)
    if proc.returncode or not color:
        raise ValueError('無法核對收藏影片的色彩，請重新收藏。')
    implicit = color[2] == b'unknown'
    if color[1] != b'pc':
        return ['-c:v', 'copy'] + (['-bsf:v', _COLOR] if implicit else []), True

    # A full-range H.264 section followed by limited video with the same
    # matrix can leave decoders in yuvj420p mode. Convert just these sections
    # in YUV, preserving their matrix, geometry and measured frame count.
    vf = 'scale=480:480:in_range=full:out_range=tv,format=yuv420p,setparams=range=limited'
    if implicit:
        vf += ':color_primaries=smpte170m:color_trc=smpte170m:colorspace=smpte170m'
    return ['-c:v', 'libx264', '-vf', vf, '-profile:v', 'baseline', '-pix_fmt', 'yuv420p',
            '-preset', 'veryfast', '-crf', '10', '-maxrate', f'{capacity.NORMAL}k',
            '-bufsize', f'{capacity.NORMAL * capacity.BUFFER_SECONDS}k', '-g', '48',
            '-threads', '1', '-fps_mode', 'passthrough'], False


def _mux(inputs, out, frames, progress, cancelled, options=None):
    # These baseline H.264 renders have no B frames. Regenerate PTS/DTS by
    # packet number only after every part has the same time base, avoiding
    # accumulation of millisecond-rounded MP4 container durations at cuts.
    if options is None:
        options = ['-c:v', 'copy', '-bsf:v', 'setts=ts=N*1000:duration=1000', '-movflags', '+faststart']
    args = [media.FFMPEG, *media.BASE, '-loglevel', 'error', '-progress', 'pipe:1',
            *inputs, '-map_chapters', '-1', *options, '-video_track_timescale', '24000', '-y', str(out)]
    measured = []
    check_cancelled(cancelled)
    media.encode(args, out, frames / 24, progress, cancelled, on_frames=measured.append)
    if measured != [frames]:
        raise ValueError(_FRAMES)


def _picture(source, scratch, frames, progress, cancelled):
    # The library verifies a finished opaque 480 x 480 PNG. No new framing,
    # metadata probe, or original source file is needed.
    clip = media.Clip(source, 480, 480, False, 0, b'')
    measured = []
    check_cancelled(cancelled)
    path = media.render(clip, media.View(), scratch, progress, cancelled, segment=1,
                        hold=frames // 24, on_frames=measured.append)
    if measured != [frames]:
        raise ValueError(_FRAMES)
    return path


def _plan(rows):
    if not 2 <= len(rows) <= 24:
        raise ValueError('請選擇 2 至 24 項收藏來建立輪播。')
    groups = {}
    keys = []
    for index, (entry, hold) in enumerate(rows, 1):
        if entry.suffix == '.png' and entry.frames == 0:
            if type(hold) is not int or not 1 <= hold <= 60:
                raise ValueError(f'第 {index} 張圖片的停留時間必須在 1 至 60 秒之間。')
            frames = hold * 24
        elif entry.suffix == '.mp4' and type(entry.frames) is int and entry.frames > 0:
            frames = entry.frames
        else:
            raise ValueError(_FRAMES)
        key = (entry.digest, frames)
        keys.append(key)
        groups.setdefault(entry, {}).setdefault(key, index)
    return groups, tuple(keys)


class MixCache:
    """Use from one worker at a time. Retain only the last successful mix and its parts."""
    def __init__(self):
        self._temp = tempfile.TemporaryDirectory(prefix='LumaMix-')
        self.root = Path(self._temp.name)
        self._parts = {}
        self._last = None
        self._keys = ()
        self._serial = 0

    def close(self):
        self._temp.cleanup()
        self._parts.clear()
        self._last = None

    def prepare(self, library, rows, progress, cancelled):
        check_cancelled(cancelled)
        groups, keys = _plan(rows)
        try:
            with tempfile.TemporaryDirectory(dir=self.root, prefix='LumaMix-') as temp:
                return self._build(library, groups, keys, Path(temp), progress, cancelled)
        except OSError as exc:
            raise ValueError('無法建立收藏輪播，請確認暫存空間與檔案權限。') from exc

    def _build(self, library, groups, keys, scratch, progress, cancelled):
        parts = {}
        copied = rendered = total = 0
        counts = tuple(key[1] for key in keys)
        for entry, choices in groups.items():
            check_cancelled(cancelled)
            # Even a full cache hit must not conceal removed or damaged favorites.
            with tempfile.TemporaryDirectory(dir=scratch, prefix='LumaMix-') as private:
                source = library.snapshot(entry, Path(private), progress, cancelled)
                used = False
                for key, index in choices.items():
                    check_cancelled(cancelled)
                    if key in parts:
                        continue
                    frames = key[1]
                    part = self._parts.get(key)
                    if _valid(part, cancelled):
                        progress(f'沿用第 {index} 項收藏')
                    else:
                        used = True
                        self._serial += 1
                        path = scratch / f'p{self._serial}.mp4'
                        if entry.suffix == '.mp4':
                            progress(f'正在整理第 {index} 項影片…')
                            options, stream_copy = _video_options(source, cancelled)
                            if stream_copy:
                                copied += 1
                            else:
                                progress(f'正在調整第 {index} 項影片的色彩範圍…')
                                rendered += 1
                            _mux(media.source(source), path, frames, progress, cancelled, options)
                        else:
                            progress(f'正在製作第 {index} 項圖片…')
                            _picture(source, scratch, frames, progress, cancelled).replace(path)
                            rendered += 1
                        part = _Part(path, _digest(path, cancelled))
                    total += part.path.stat().st_size * keys.count(key)
                    if total > capacity.LIMIT:
                        raise ValueError(_LIMIT)
                    parts[key] = part
                if used and _digest(source, cancelled).hex() != entry.digest:
                    raise ValueError('製作期間收藏副本已變動，請重試。')
        check_cancelled(cancelled)
        reused = len(keys) - copied - rendered
        if reused == len(keys) and keys == self._keys and _valid(self._last, cancelled):
            check_cancelled(cancelled)
            return MixResult(self._last.path, self._last.digest, counts, copied, reused, rendered)

        progress('正在合併收藏輪播…')
        output = scratch / 'mix.mp4'
        with tempfile.NamedTemporaryFile('w', dir=self.root, prefix='LumaMix-', suffix='.txt',
                                         encoding='ascii', delete_on_close=False) as listing:
            for key in keys:
                listing.write(f'file {parts[key].path.relative_to(self.root).as_posix()}\n')
            listing.close()
            inputs = ['-protocol_whitelist', 'file', '-f', 'concat', '-safe', '1', '-i', listing.name,
                      '-map', '0:v:0', '-an', '-sn', '-dn', '-map_metadata', '-1']
            _mux(inputs, output, sum(counts), progress, cancelled)
        # A replaced part can have the expected frame count. Check the exact
        # inputs again before publishing the new cache or returning its path.
        if not all(_valid(part, cancelled) for part in parts.values()):
            raise ValueError('合併期間輪播暫存檔已變動，請重試。')
        digest = _digest(output, cancelled)
        check_cancelled(cancelled)
        self._publish(parts, keys, output, digest)
        return MixResult(self._last.path, digest, counts, copied, reused, rendered)

    def _publish(self, parts, keys, output, digest):
        moved = []
        try:
            for key, part in parts.items():
                if part.path.parent != self.root:
                    path = part.path.rename(self.root / part.path.name)
                    moved.append(path)
                    parts[key] = _Part(path, part.digest)
            path = output.replace(self.root / 'mix.mp4')
        except OSError:
            for path in moved:
                path.unlink(missing_ok=True)
            raise
        old, self._parts = self._parts, parts
        self._keys, self._last = keys, _Part(path, digest)
        for key, part in old.items():
            if parts.get(key) != part:
                part.path.unlink(missing_ok=True)
