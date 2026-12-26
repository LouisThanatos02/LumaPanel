"""Save the verified local render. No encoder, device connection or edit-state writes."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat
import tempfile

import media


BLOCK = 1024 * 1024
SAMPLE = 32 * 1024
CHANGED = '另存位置或檔案已變動，請重新選擇檔名。'
MISMATCH = '成品與試看內容不符，請返回編輯並重新試看。'
PROTECTED = '不能覆蓋原始素材或圓映暫存檔，請另選位置或檔名。'


@dataclass(frozen=True)
class Target:
    path: Path
    directory: Path
    directory_id: tuple
    cache: Path
    originals: tuple
    stamp: tuple | None
    checksum: bytes | None
    protected: tuple = ()

    @property
    def exists(self):
        return self.stamp is not None


def _id(info):
    return info.st_dev, info.st_ino


def _stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('請使用一般檔案名稱，不能覆蓋資料夾或連結。')
    if info.st_nlink > 1:
        raise ValueError('此檔案有其他硬連結。為保留原始內容，請另存新檔。')
    return _id(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _check_cancelled(cancelled):
    if cancelled():
        raise media.Cancelled()


def _probe(path, size):
    """Bound the work done on the UI thread, even if the old file is a huge movie."""
    with path.open('rb') as f:
        if size <= 3 * SAMPLE:
            return hashlib.sha256(f.read(3 * SAMPLE)).digest()
        h = hashlib.sha256()
        for offset in (0, (size - SAMPLE) // 2, size - SAMPLE):
            f.seek(offset)
            h.update(f.read(SAMPLE))
        return h.digest()


def _hash(path, cancelled, copy_to=None):
    h = hashlib.sha256()
    with path.open('rb') as src:
        while True:
            _check_cancelled(cancelled)
            chunk = src.read(BLOCK)
            if not chunk:
                return h.digest()
            h.update(chunk)
            if copy_to is not None:
                copy_to.write(chunk)


def within_folder(path, folder, chosen=None):
    """Resolve links and compare filesystem identities across Windows path prefixes."""
    base = Path(folder).absolute()
    root = base.resolve()
    real = path.resolve()
    paths = (path, real) if chosen is None else (path, real, chosen, chosen.resolve())
    if any(p.is_relative_to(d) for p in paths for d in (base, root)):
        return True
    if real.anchor.casefold() != root.anchor.casefold() and root.exists():
        info = root.stat()
        return any(os.path.samestat(info, parent.stat()) for parent in real.parents)
    return False


def _protect(path, cache, originals, protected=(), chosen=None):
    real = path.resolve()
    if any(within_folder(path, root, chosen) for root in protected):
        raise ValueError('請另存到收藏庫以外的資料夾，避免覆蓋收藏。')
    if within_folder(path, cache, chosen) or any(
            real == item.resolve() or (real.anchor.casefold() != item.anchor.casefold()
                and real.exists() and item.exists() and real.samefile(item)) for item in originals):
        raise ValueError(PROTECTED)


def target(path, extension, items, cache_root, *, protected=()):
    """Resolve the final name before asking about overwrite. Pass this same object to write()."""
    if extension not in ('.mp4', '.png'):
        raise ValueError('成品格式必須是 MP4 或 PNG。')
    path = Path(path)
    if (not path.name or path.name in ('.', '..') or path.name.endswith((' ', '.'))
            or any(c in path.name for c in '<>:"/\\|?*')
            or any(ord(c) < 32 for c in path.name) or path.is_reserved()):
        raise ValueError('檔名無效，請使用一般圖片或影片檔名。')
    if not path.suffix:
        path = path.with_suffix(extension)
    if path.suffix.lower() != extension:
        raise ValueError(f'這份成品請使用 {extension} 副檔名。')
    try:
        directory = path.parent.absolute()
        parent = directory.resolve(strict=True)
        if not parent.is_dir():
            raise ValueError('請選擇現有資料夾。')
        dest = parent / path.name
        cache = Path(cache_root).resolve()
        originals = tuple(Path(item.clip.path).absolute() for item in items)
        stamp = _stamp(dest)
        reserved=tuple(Path(folder).absolute() for folder in protected)
        _protect(dest, cache, originals, reserved, directory / path.name)
        checksum = None
        if stamp is not None:
            # The same inode, byte length and timestamp can survive an in-place rewrite.
            checksum = _probe(dest, stamp[1])
            if _stamp(dest) != stamp:
                raise ValueError(CHANGED)
        return Target(dest, directory, _id(parent.stat()), cache, originals, stamp, checksum, reserved)
    except (OSError, RuntimeError) as exc:
        raise ValueError('無法確認另存位置，請檢查資料夾及檔案權限。') from exc


def _unchanged(choice, probe=False):
    path = choice.path
    if (choice.directory.resolve(strict=True) != path.parent
            or _id(path.parent.stat()) != choice.directory_id or _stamp(path) != choice.stamp):
        raise ValueError(CHANGED)
    _protect(path, choice.cache, choice.originals, choice.protected, choice.directory / path.name)
    if probe and choice.exists and _probe(path, choice.stamp[1]) != choice.checksum:
        raise ValueError(CHANGED)


def _publish(temp, choice):
    if choice.exists:
        os.replace(temp, choice.path)
    elif os.name == 'nt':
        # Windows rename refuses to replace a file created after the last check.
        os.rename(temp, choice.path)
    else:
        os.link(temp, choice.path)


def write(target, source, digest, progress, cancelled, commit):
    """Verify a sibling temporary copy before atomically publishing it to the approved name."""
    temp = temp_id = None
    try:
        _check_cancelled(cancelled)
        _unchanged(target, probe=True)
        source = Path(source).resolve(strict=True)
        if (source.suffix.lower() != target.path.suffix.lower() or not source.is_file()
                or not source.stat().st_size or not isinstance(digest, bytes) or len(digest) != 32):
            raise ValueError(MISMATCH)
        if source == target.path or (target.exists and source.samefile(target.path)):
            raise ValueError(PROTECTED)
        old = target.checksum
        if target.exists and target.stamp[1] > 3 * SAMPLE:
            progress('正在核對原有檔案…')
            old = _hash(target.path, cancelled)
        progress('正在另存成品…')
        with tempfile.NamedTemporaryFile(dir=target.path.parent, prefix='.luma-', suffix='.part', delete=False) as f:
            temp = Path(f.name)
            temp_id = _id(os.fstat(f.fileno()))
            if _hash(source, cancelled, f) != digest:
                raise ValueError(MISMATCH)
            f.flush()
            os.fsync(f.fileno())
        progress('正在核對另存內容…')
        staged = _stamp(temp)
        if not staged or staged[0] != temp_id or _hash(temp, cancelled) != digest:
            raise ValueError('另存檔案核對失敗，請檢查磁碟或更換位置。')
        _unchanged(target)
        if target.exists and _hash(target.path, cancelled) != old:
            raise ValueError(CHANGED)
        _check_cancelled(cancelled)
        commit()
        # A change made even during the handoff must not be overwritten.
        if _stamp(temp) != staged or _hash(temp, lambda: False) != digest:
            raise ValueError('另存中的暫存檔已變動，請重試。')
        _unchanged(target, probe=True)
        _publish(temp, target)
        return target.path
    except FileExistsError as exc:
        raise ValueError(CHANGED) from exc
    except OSError as exc:
        raise ValueError('無法另存成品，請檢查檔案是否使用中、磁碟空間及資料夾權限。') from exc
    finally:
        if temp is not None:
            try:
                if _id(temp.lstat()) == temp_id:
                    temp.unlink()
            except FileNotFoundError:
                pass
