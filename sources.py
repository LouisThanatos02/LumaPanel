"""Local playlist references, verified portable copies and all-or-nothing relinking."""
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

import media

MAX_ITEMS = 24
MAX_LIST = 256 * 1024
BLOCK = 1024 * 1024
LIST_NAME = '輪播.luma'


class Sequence(list):
    selected = 0
    moved = 0
    portable = False


@dataclass
class Request:
    rows: Sequence
    choices: dict = field(default_factory=dict)
    allow_changes: bool = False


class RelinkRequired(ValueError):
    def __init__(self, request, issues):
        super().__init__(f'有 {len(issues)} 項素材需要重新連結。原有編輯已保留。')
        self.request = request
        self.issues = issues


def check_cancelled(cancelled):
    if cancelled():
        raise media.Cancelled()


def fingerprint(path, cancelled, destination=None):
    """Read in bounded chunks; a cancelled copy never reaches the final directory."""
    before = media.file_key(path)
    sha = hashlib.sha256()
    with path.open('rb') as f:
        while True:
            check_cancelled(cancelled)
            block = f.read(BLOCK)
            if not block:
                break
            sha.update(block)
            if destination is not None:
                destination.write(block)
    if media.file_key(path) != before:
        raise ValueError(f'讀取時「{path.name[:40]}」發生變更，請重新載入。')
    return sha.hexdigest()


def document(items, current):
    rows = Sequence()
    rows.selected = current
    for it in items:
        row = dict(path=str(it.clip.path), **it.description())
        if it.clip.checksum:
            row['sha256'] = it.clip.checksum
        rows.append(row)
    return rows


def atomic_write(path, rows, portable=False, commit=lambda:None):
    path = Path(path)
    if path.suffix.lower() != '.luma':
        raise ValueError('請使用 .luma 副檔名。')
    payload = {'luma': 2 if portable else 1, 'selected': rows.selected, 'items': rows}
    data = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode('utf8')
    if len(data) > MAX_LIST:
        raise ValueError('清單路徑過長，請縮短檔名或改用打包功能。')
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            f.write(data)
        commit()
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _local(path):
    return (path.is_absolute() and len(path.drive) == 2 and path.drive[0].isalpha()
            and path.suffix.lower() in media.ACCEPT and not path.is_reserved()
            and not any(':' in p or '\x00' in p for p in path.parts[1:]))


def _within(root, value):
    # Only accept descendants of the folder explicitly opened by the user.
    part = Path(value)
    if (part.anchor or not part.parts or '..' in part.parts or part.is_reserved()
            or any(':' in p or '\x00' in p for p in part.parts)
            or part.suffix.lower() not in media.ACCEPT):
        raise ValueError
    result = (root / part).resolve()
    if not result.is_relative_to(root):
        raise ValueError
    return result


def read_list(path):
    path = Path(path).resolve()
    if path.stat().st_size > MAX_LIST:
        raise ValueError('清單檔案過大。')
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        version = data['luma']
        rows = data['items']
        if (type(version) is not int or version not in (1, 2) or not isinstance(rows, list)
                or not 1 <= len(rows) <= MAX_ITEMS):
            raise ValueError
        result = Sequence()
        result.portable = version == 2
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError
            src = Path(row['path'])
            if (type(row['hold']) is not int or not 1 <= row['hold'] <= 60
                    or not re.fullmatch('[0-9a-f]{64}',row['key']) or not isinstance(row['edit'], list)
                    or len(row['edit']) != 3):
                raise ValueError
            clean = {k:row[k] for k in ('path', 'hold', 'edit', 'key')}
            if 'sha256' in row:
                if not re.fullmatch('[0-9a-f]{64}', row['sha256']):
                    raise ValueError
                clean['sha256'] = row['sha256']
            if version == 2:
                if 'sha256' not in clean:
                    raise ValueError
                clean['path'] = str(_within(path.parent, src))
            else:
                if not _local(src):
                    raise ValueError
                if 'near' in row and 'sha256' in clean:
                    clean['near'] = str(_within(path.parent, row['near']))
            result.append(clean)
        selected = data.get('selected', 0)
        if type(selected) is int and 0 <= selected < len(result):
            result.selected = selected
        return result
    except (ValueError, KeyError, TypeError, RuntimeError, RecursionError):
        raise ValueError('清單格式無效，請開啟圓映儲存的 .luma 檔。') from None


def resolve(request, progress, cancelled):
    """Return verified paths or a complete list of broken references. No partial UI load."""
    found = []
    problems = {}
    results = {}
    for n, row in enumerate(request.rows):
        check_cancelled(cancelled)
        old = Path(row['path'])
        selected = request.choices.get(n)
        choices = [Path(selected)] if selected else [old]
        if not selected and row.get('near'):
            choices = [Path(row['near']), old]
        progress(f'核對素材 {n+1} / {len(request.rows)}　{old.name[:28]}')
        reason = '找不到檔案'
        for src in dict.fromkeys(choices):
            try:
                if not _local(src) or not src.is_file():
                    continue
                src = src.resolve()
                if not _local(src):
                    continue
                key = media.file_key(src)
                checksum = row.get('sha256')
                if checksum:
                    if key not in results:
                        results[key] = fingerprint(src, cancelled)
                    match = results[key] == checksum
                else:
                    # Pre-1.4 lists only know path, size and mtime. Relocation requires explicit choice.
                    match = (key == row['key'] or
                             (selected and media.file_key(src, original=old) == row['key']))
                if not match and not (selected and request.allow_changes):
                    reason = '內容或日期不同'
                    continue
                found.append((src, key, results.get(key, '')))
                break
            except OSError:
                reason = '無法讀取'
        else:
            problems[n] = reason
    if problems:
        raise RelinkRequired(request, problems)
    return found


def _unique_folder(parent):
    for i in range(1, 10001):
        path = parent / ('圓映輪播' if i == 1 else f'圓映輪播 ({i})')
        if not os.path.lexists(path):
            return path
    raise ValueError('目的地已有太多同名資料夾，請選擇其他位置。')


def _in_package(path):
    """When editing a packaged list, never silently turn it into an absolute-path list."""
    for index in dict.fromkeys((path,path.parent/LIST_NAME)):
        if index.is_file():
            try:
                if read_list(index).portable:
                    return True
            except ValueError:
                continue
    return False


def export(path, items, current, portable, progress, cancelled, commit):
    """Save a v1 manifest or explicitly copy the original media to a fresh v2 folder."""
    path = Path(path).resolve()
    if not portable and path.suffix.lower() != '.luma':
        raise ValueError('請使用 .luma 副檔名。')
    updating = not portable and _in_package(path)
    rows = document(items, current)
    unique = {}
    for i, it in enumerate(items):
        src = it.clip.path
        if updating and not src.is_relative_to(path.parent/'素材'):
            raise ValueError('清單包含包外素材。請用「打包清單與完整原檔」另建素材包，或存到包外。')
        if not src.is_file() or media.file_key(src) != it.clip.key:
            raise ValueError(f'第 {i+1} 項已變動，請先使用「清單 → 修復素材連結」。')
        unique.setdefault(src, it.clip.key)
    if portable:
        total = sum(src.stat().st_size for src in unique)
        if shutil.disk_usage(path).free < total + MAX_LIST:
            raise ValueError(f'目的地空間不足，原始素材約需 {total/1048576:.1f} MiB。')
    stage = None
    try:
        if portable:
            stage = Path(tempfile.mkdtemp(prefix='.luma-', dir=path))
            (stage / '素材').mkdir()
        info = {}
        for n,(src,key) in enumerate(unique.items(),1):
            check_cancelled(cancelled)
            progress(f'核對原檔 {n} / {len(unique)}　{src.name[:30]}')
            if portable:
                rel = Path('素材') / f'{n:02}-{src.stem[:70]}{src.suffix}'
                out = stage / rel
                with out.open('xb') as f:
                    checksum = fingerprint(src, cancelled, f)
                if fingerprint(out, cancelled) != checksum:
                    raise ValueError(f'第 {n} 份副本內容不符，未建立素材包。')
            else:
                checksum = fingerprint(src, cancelled)
                rel = src.relative_to(path.parent) if src.is_relative_to(path.parent) else None
            if key != media.file_key(src):
                raise ValueError(f'第 {n} 項素材有變動，請重新加入。')
            info[src] = (checksum, rel)
        for n,row in enumerate(rows,1):
            checksum, rel = info[Path(row['path'])]
            if row.get('sha256',checksum)!=checksum:
                raise ValueError(f'第 {n} 項內容已改變，請使用「清單 → 修復素材連結」。')
            row['sha256'] = checksum
            if portable or updating:
                row['path'] = rel.as_posix()
                row['key'] = checksum
            elif rel:
                row['near'] = rel.as_posix()
        check_cancelled(cancelled)
        if not portable:
            atomic_write(path, rows, portable=updating, commit=commit)
            return path
        atomic_write(stage / LIST_NAME, rows, portable=True)
        final = _unique_folder(path)
        commit()
        stage.rename(final)
        stage = None
        return final / LIST_NAME
    finally:
        if stage is not None:
            # This directory was created by this invocation and was never published.
            shutil.rmtree(stage)
