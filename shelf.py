"""Local, content-addressed copies of finished 480 px renders. Never stores source paths."""
import base64
import hashlib
import json
import os
import stat
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from functools import wraps
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

import capacity
import media

MAX_ITEMS = 100
MAX_COVER = 128 * 1024
MAX_META = 192 * 1024
META = 'metadata.json'
BAD = '收藏資料不完整或已變更，請重新開啟收藏或重新收藏成品。'
UNSAFE = '收藏位置異常，請確認資料夾及檔案皆為一般項目，且不是連結。'
FULL = '收藏已滿 100 項，請先移除不需要的收藏。'
_PUBLISH = threading.RLock()


@dataclass(frozen=True)
class Entry:
    digest: str
    name: str
    suffix: str
    size: int
    frames: int
    cover: bytes
    pinned: bool = False
    created: int = 0

    @property
    def order(self):
        return self.pinned, self.created


def clean_name(name):
    if not isinstance(name, str):
        raise ValueError('請輸入收藏名稱。')
    if any(ord(c) < 32 or 127 <= ord(c) < 160 or c in '\u2028\u2029'
           or (not c.isprintable() and not c.isspace()) for c in name):
        raise ValueError('收藏名稱不可包含控制字元或換行。')
    name = name.strip()
    if not name:
        raise ValueError('請輸入收藏名稱。')
    if len(name) > 40:
        raise ValueError('收藏名稱最多 40 個字。')
    return name


def _errors(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ValueError('無法存取收藏，請檢查檔案、磁碟空間及資料夾權限。') from e
    return run


def _cancel(cancelled):
    if cancelled():
        raise media.Cancelled()


def _digest(s):
    return type(s) is str and len(s) == 64 and all(c in '0123456789abcdef' for c in s)


def _valid(suffix, frames, size):
    return (type(size) is int and 0 < size <= capacity.LIMIT and type(frames) is int
            and ((suffix == '.png' and frames == 0) or (suffix == '.mp4' and 0 < frames <= size)))


def _id(st):
    return st.st_dev, st.st_ino


def _inspect(path, directory=False):
    st = path.lstat()
    if (getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1)):
        raise ValueError(UNSAFE)
    return st


def _tree(directory, create=False):
    # Refuse redirected parents as well as a symlink or junction at the leaf.
    for p in (*reversed(directory.parents), directory):
        if p.name == '..':
            raise ValueError(UNSAFE)
        try:
            st = _inspect(p, True)
        except FileNotFoundError:
            if not create:
                raise
            p.mkdir(exist_ok=True)
            st = _inspect(p, True)
    return _id(st)


def _stamp(path):
    st = _inspect(path)
    return _id(st), st.st_size, st.st_mtime_ns


def _check_dir(folder, identity):
    if _tree(folder) != identity:
        raise ValueError(UNSAFE)


def _discard(path, parent_id, file_id):
    # Never recursively delete. A failed operation only owns the files it created.
    try:
        if _tree(path.parent) == parent_id and _id(_inspect(path)) == file_id:
            path.unlink()
    except (OSError, ValueError):
        pass


def _hash(path, size, cancelled, output=None):
    stamp = _stamp(path)
    if stamp[1] != size:
        raise ValueError(BAD)
    h = hashlib.sha256()
    with path.open('rb') as src:
        if _id(os.fstat(src.fileno())) != stamp[0]:
            raise ValueError(BAD)
        left = size
        while left:
            _cancel(cancelled)
            block = src.read(min(1024 * 1024, left))
            if not block:
                raise ValueError(BAD)
            left -= len(block)
            h.update(block)
            if output is not None:
                output.write(block)
        if src.read(1) or _stamp(path) != stamp:
            raise ValueError(BAD)
    return h.hexdigest()


def _copy(path, out, size, digest, cancelled):
    if _hash(path, size, cancelled, out) != digest:
        raise ValueError(BAD)
    out.flush()
    os.fsync(out.fileno())
    out.close()
    _cancel(cancelled)
    if _hash(Path(out.name), size, cancelled) != digest:
        raise ValueError(BAD)


def _cover(path, frames):
    with path.open('rb') as src:
        head = src.read(24)
    if (head[4:8] != b'ftyp' if frames else not head.startswith(b'\x89PNG\r\n\x1a\n')):
        raise ValueError(BAD)
    clip = media.load(path)
    if ((clip.width, clip.height) != (480, 480) or clip.motion != bool(frames)
            or (frames and abs(clip.duration * 24 - frames) > .5)):
        raise ValueError('請使用圓映轉好的 480 × 480 成品。')
    image = QImage.fromData(clip.first, 'PNG')
    thumb = image.scaled(160, 160, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    buffer = QBuffer()
    if not buffer.open(QIODevice.WriteOnly) or not thumb.save(buffer, 'PNG'):
        raise ValueError('無法產生收藏封面，請重新試看成品。')
    data = bytes(buffer.data())
    if not 0 < len(data) <= MAX_COVER:
        raise ValueError(BAD)
    return data


def _encode(entry):
    fields = dict(vars(entry), cover=base64.b64encode(entry.cover).decode('ascii'), version=1)
    data = json.dumps(fields, ensure_ascii=False, separators=(',', ':')).encode('utf8')
    fields['check'] = hashlib.sha256(data).hexdigest()
    return json.dumps(fields, ensure_ascii=False, separators=(',', ':')).encode('utf8')


def _read(folder, digest):
    # UI reads are bounded to metadata and stat calls. The worker verifies all media bytes.
    _inspect(folder, True)
    path = folder / META
    stamp = _stamp(path)
    if not 0 < stamp[1] <= MAX_META:
        raise ValueError(BAD)
    with path.open('rb') as src:
        if _id(os.fstat(src.fileno())) != stamp[0]:
            raise ValueError(BAD)
        data = src.read(MAX_META + 1)
    try:
        fields = json.loads(data.decode('utf8'))
        fields.pop('version')
        fields.pop('check')
        fields['cover'] = base64.b64decode(fields['cover'], validate=True)
        item = Entry(**fields)
        if (item.digest != digest or item.name != clean_name(item.name)
                or type(item.pinned) is not bool or type(item.created) is not int or item.created <= 0
                or not _valid(item.suffix, item.frames, item.size)
                or len(item.cover) > MAX_COVER
                or item.cover[:24] != b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\xa0\x00\x00\x00\xa0'
                or _encode(item) != data):
            raise ValueError(BAD)
    except (TypeError, KeyError, ValueError, AttributeError, RecursionError) as e:
        raise ValueError(BAD) from e
    if _stamp(folder / ('frame' + item.suffix))[1] != item.size or _stamp(path) != stamp:
        raise ValueError(BAD)
    return item


class Library:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.skipped = 0

    def _current(self, entry):
        if not isinstance(entry, Entry) or not _digest(entry.digest):
            raise ValueError(BAD)
        _tree(self.root)
        folder = self.root / entry.digest
        item = _read(folder, entry.digest)
        # A rename or pin may race a preview. Only the immutable media must match.
        if replace(item, name=entry.name, pinned=entry.pinned) != entry:
            raise ValueError(BAD)
        return folder, item

    def entries(self):
        self.skipped = 0
        items = []
        try:
            _tree(self.root)
            for p in self.root.iterdir():
                if not _digest(p.name):
                    continue
                try:
                    if len(items) >= MAX_ITEMS:
                        raise ValueError(FULL)
                    items.append(_read(p, p.name))
                except (OSError, ValueError):
                    self.skipped += 1
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.skipped += 1
        return sorted(items, key=lambda entry: entry.order, reverse=True)

    def _room(self):
        if sum(_digest(p.name) for p in self.root.iterdir()) >= MAX_ITEMS:
            raise ValueError(FULL)

    @_errors
    def add(self, path, digest, name, frames, progress, cancelled, commit, *, pinned=False):
        _cancel(cancelled)
        name = clean_name(name)
        if type(pinned) is not bool:
            raise ValueError('釘選狀態無效。')
        path = Path(path).absolute()
        _tree(path.parent)
        suffix = path.suffix.lower()
        size = _inspect(path).st_size
        if type(digest) is not bytes or len(digest) != 32 or not _valid(suffix, frames, size):
            raise ValueError('收藏只接受 100 MiB 以內的 PNG 或 MP4 成品。')
        key = digest.hex()
        folder = self.root / key
        root_id = _tree(self.root, create=True)
        progress('正在核對收藏內容…')
        _check_dir(self.root, root_id)
        try:
            _inspect(folder, True)
        except FileNotFoundError:
            self._room()
        else:
            old = _read(folder, key)
            if ((old.size, old.frames, old.suffix) != (size, frames, suffix)
                    or _hash(path, size, cancelled) != key
                    or _hash(folder / ('frame' + suffix), size, cancelled) != key):
                raise ValueError(BAD)
            _cancel(cancelled)
            commit()
            current = self._current(old)[1]
            if pinned and not current.pinned:
                current = self.pin(current, True)
            return current, False

        stage = Path(tempfile.mkdtemp(dir=self.root, prefix='.saving-'))
        stage_id = _tree(stage)
        owned = {}
        try:
            copy = stage / ('frame' + suffix)
            with copy.open('xb') as out:
                owned[copy] = _id(os.fstat(out.fileno()))
                _copy(path, out, size, key, cancelled)
            stamp = _stamp(copy)
            progress('正在建立收藏封面…')
            _cancel(cancelled)
            _check_dir(stage, stage_id)
            if stamp[0] != owned[copy] or _stamp(copy) != stamp:
                raise ValueError(BAD)
            cover = _cover(copy, frames)
            _cancel(cancelled)
            entry = Entry(key, name, suffix, size, frames, cover, pinned, time.time_ns())
            meta = stage / META
            with meta.open('xb') as out:
                owned[meta] = _id(os.fstat(out.fileno()))
                out.write(_encode(entry))
                out.flush()
                os.fsync(out.fileno())
            if _read(stage, key) != entry:
                raise ValueError(BAD)
            _cancel(cancelled)
            with _PUBLISH:
                commit()
                _check_dir(self.root, root_id)
                _check_dir(stage, stage_id)
                # Equal size and timestamp do not guarantee the bytes survived
                # the cover worker and commit handoff. Verify before publishing.
                if (_read(stage, key) != entry or _stamp(copy) != stamp
                        or _hash(copy, size, lambda: False) != key
                        or set(stage.iterdir()) != set(owned) or os.path.lexists(folder)):
                    raise ValueError(BAD)
                self._room()
                stage.rename(folder)
                return entry, True
        finally:
            for p, identity in owned.items():
                _discard(p, stage_id, identity)
            try:
                if _tree(stage) == stage_id:
                    stage.rmdir()
            except (OSError, ValueError):
                pass

    @_errors
    def snapshot(self, entry, directory, progress, cancelled):
        _cancel(cancelled)
        progress('正在核對收藏成品…')
        folder, current = self._current(entry)
        directory = Path(directory).absolute()
        identity = _tree(directory)
        if directory.resolve().is_relative_to(self.root.resolve()) or any(directory.iterdir()):
            raise ValueError('請使用獨立的空白資料夾讀取收藏。')
        dest = directory / ('frame' + current.suffix)
        src = folder / dest.name
        file_id = None
        try:
            with dest.open('xb') as out:
                file_id = _id(os.fstat(out.fileno()))
                _copy(src, out, current.size, current.digest, cancelled)
            _check_dir(directory, identity)
            if _id(_inspect(dest)) != file_id:
                raise ValueError(BAD)
            return dest
        except BaseException:
            if file_id is not None:
                _discard(dest, identity, file_id)
            raise

    def rename(self, entry, name):
        return self._edit(entry, name=clean_name(name))

    def pin(self, entry, pinned):
        if type(pinned) is not bool:
            raise ValueError('釘選狀態無效。')
        return self._edit(entry, pinned=pinned)

    @_errors
    def _edit(self, entry, **changes):
        with _PUBLISH:
            folder, current = self._current(entry)
            updated = replace(current, **changes)
            if updated == current:
                return current
            identity = _tree(folder)
            path = folder / META
            stamp = _stamp(path)
            encoded = _encode(updated)
            with tempfile.NamedTemporaryFile(dir=folder, prefix='.edit-', delete=False) as f:
                temp = Path(f.name)
                temp_id = _id(os.fstat(f.fileno()))
                try:
                    f.write(encoded)
                    f.flush()
                    os.fsync(f.fileno())
                    f.close()
                    _check_dir(folder, identity)
                    if _id(_inspect(temp)) != temp_id or _stamp(path) != stamp:
                        raise ValueError(BAD)
                    with temp.open('rb') as check:
                        if check.read(MAX_META + 1) != encoded:
                            raise ValueError(BAD)
                    temp.replace(path)
                finally:
                    f.close()
                    _discard(temp, identity, temp_id)
            return updated

    @_errors
    def remove(self, entry):
        with _PUBLISH:
            folder, current = self._current(entry)
            identity = _tree(folder)
            paths = (folder / ('frame' + current.suffix), folder / META)
            if set(folder.iterdir()) != set(paths):
                raise ValueError('收藏資料夾內有其他檔案，已停止移除。')
            stamps = [_stamp(p) for p in paths]
            for p, stamp in zip(paths, stamps):
                _check_dir(folder, identity)
                if _stamp(p) != stamp:
                    raise ValueError(BAD)
                p.unlink()
            _check_dir(folder, identity)
            folder.rmdir()
