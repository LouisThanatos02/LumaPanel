"""QiaoSiBo 480px USB panel. Use J-Center's installed ADB and the factory player."""
import hashlib
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import secrets
import tempfile
import time
from threading import Lock
import capacity
import light_identity

ADB = Path(r"C:\Program Files (x86)\horiemtech\J-Center\ADB\adb.exe")
PORT = 9595
RESERVE = 820 * 1024 * 1024
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
CLOSE = 'CloseDefault.mp4'
HOME = light_identity.data_root(Path(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent)
RECEIPTS = HOME / 'panel-cache'
TRANSFERS = Lock()
METER_NAME = re.compile(r'lm[0-9a-f]{20}\.(png|mp4)')


class VendorRunning(RuntimeError):
    pass


class NoSpace(RuntimeError):
    def __init__(self,space,size):
        self.space=space
        super().__init__(f'扣除 820 MiB 保留空間，可用 {space/1048576:.2f} MiB，成品 {size/1048576:.2f} MiB。')


def adb(*args, timeout=10, cwd=None, cancelled=None):
    if not ADB.is_file():
        raise RuntimeError("找不到 J-Center 的 ADB，請保留原廠安裝目錄。")
    try:
        command = [str(ADB), '-P', str(PORT), *args]
        if cancelled is None:
            result = subprocess.run(command, cwd=cwd, capture_output=True, timeout=timeout, creationflags=HIDDEN)
            code, output = result.returncode, result.stdout
        else:
            # A large monitor movie can outlast a refresh or a stop request.
            deadline = time.monotonic() + timeout
            with subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, creationflags=HIDDEN) as child:
                try:
                    while True:
                        _check_meter(cancelled)
                        try:
                            output, _ = child.communicate(timeout=.15)
                            break
                        except subprocess.TimeoutExpired:
                            if time.monotonic() >= deadline:
                                raise
                    code = child.returncode
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()
    except subprocess.TimeoutExpired:
        raise RuntimeError("面板連線逾時，請確認 USB 連線後重試。")
    if code:
        raise RuntimeError("ADB 連線失敗，請確認 USB，並退出 J-Center。")
    return output


def choose(devices):
    targets = []
    for line in devices.splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[1] != 'device' or ':' in fields[0]:
            continue
        if {'model:QiaoSiBo', 'device:bd09circle_qsb', 'product:full_bd09circle_qsb'} <= set(fields[2:]):
            ids = [v[13:] for v in fields if re.fullmatch(r'transport_id:\d+', v)]
            targets.extend(ids)
    if len(targets) != 1:
        raise RuntimeError("請連接一台 QiaoSiBo 480 圓形面板後重試。")
    return targets[0]


def check_vendor():
    running = subprocess.run([os.path.join(os.environ['SystemRoot'],'System32','tasklist.exe'), '/FI', 'IMAGENAME eq WFanManager.exe', '/NH'],
                             capture_output=True, creationflags=HIDDEN, timeout=8)
    if b'wfanmanager.exe' in running.stdout.lower():
        raise VendorRunning("請先從系統匣退出 J-Center，避免兩套程式同時控制面板。")


def packet(command, data):
    body = bytes([1, command]) + data
    msg = bytes.fromhex('AA F5') + len(body).to_bytes(2, 'little') + body
    return msg + bytes([sum(msg) & 255])


def play(name):
    if name != CLOSE and not (re.fullmatch(r'lp[0-9a-f]{20}\.(png|mp4)', name)
                              or METER_NAME.fullmatch(name)):
        raise ValueError("面板檔名無效")
    return packet(0x1F, name.encode('ascii').ljust(32, b'\0') + b'\0')


def _check_meter(cancelled):
    if cancelled():
        raise RuntimeError('已取消監看投放。')


def _movie_header(data):
    """Check the app encoder's unfragmented MP4 layout without copying or decoding mdat."""
    def box(bounds, tag, skip=0):
        at, end = bounds
        at += skip
        found = None
        while at < end:
            size, kind = struct.unpack_from('>I4s', data, at)
            if size < 8 or at + size > end:
                raise ValueError
            if kind == tag:
                if found is not None:
                    raise ValueError
                found = at + 8, at + size
            at += size
        if not found or found[0] >= found[1]:
            raise ValueError
        return found

    top = (0, len(data))
    box(top, b'mdat')
    # Only one track is allowed. A second (including audio) track is rejected.
    mdia = box(box(box(top, b'moov'), b'trak'), b'mdia')
    handler = box(mdia, b'hdlr')[0]
    header = box(mdia, b'mdhd')[0]
    scale = struct.unpack_from('>I', data, header + (20 if data[header] else 12))[0]
    table = box(box(mdia, b'minf'), b'stbl')
    codec = box(box(table, b'stsd'), b'avc1', 8)
    config = box(codec, b'avcC', 78)
    dimensions = struct.unpack_from('>HH', data, codec[0] + 24)
    entries, frames, delta = struct.unpack_from('>III', data, box(table, b'stts')[0] + 4)
    samples = struct.unpack_from('>I', data, box(table, b'stsz')[0] + 8)[0]
    return (data[handler + 8:handler + 12] == b'vide' and data[config[0]] == 1
            and dimensions == (480, 480) and entries == 1 and samples == frames > 0
            and scale == delta * 24 > 0)


def meter_extension(data):
    if type(data) is bytes:
        if len(data) > capacity.LIMIT:
            raise ValueError('監看成品不可超過 100 MiB。')
        if data.startswith(b'\x89PNG\r\n\x1a\n'):
            return '.png'
        if data[4:8] == b'ftyp':
            try:
                if _movie_header(data):
                    return '.mp4'
            except (ValueError, IndexError, struct.error):
                pass
    raise ValueError('監看成品必須是 480 × 480 的 PNG 或每秒 24 幀的 H.264 無聲 MP4。')


def _monitor_dir():
    directory = RECEIPTS / 'monitor'
    for folder in (RECEIPTS, directory):
        if folder.is_symlink() or folder.is_junction():
            raise ValueError('監看記錄位置異常，請確認資料夾。')
    return directory


def exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        data = sock.recv(n - len(buf))
        if not data:
            raise ConnectionError("面板已斷線")
        buf.extend(data)
    return bytes(buf)


def channel(target):
    # ADB smart socket, no system-wide TCP forward or public listener.
    sock = socket.create_connection(('127.0.0.1', PORT), timeout=5)
    try:
        for service in [f'host:transport-id:{target}', 'tcp:22222']:
            sock.sendall(f'{len(service):04x}{service}'.encode('ascii'))
            if exact(sock, 4) != b'OKAY':
                raise ConnectionError("無法連上面板播放器")
        return sock
    except Exception:
        sock.close()
        raise


class Panel:
    def __init__(self):
        check_vendor()
        self.target = choose(adb('devices', '-l').decode('utf8', 'replace'))
        if self.shell('getprop ro.product.device') != 'bd09circle_qsb' or \
           self.shell('wm size') != 'Physical size: 480x480' or \
           'versionName=98.0' not in self.shell('dumpsys package com.hr.cpuinfoshow | grep versionName').split():
            raise RuntimeError("面板解析度或播放器版本不符，已停止。")
        self.sock = None
        serial=self.run('get-serialno').strip()
        if serial.lower() in (b'',b'unknown'):raise RuntimeError('無法確認面板識別碼。')
        self.identity=hashlib.sha256(serial).digest()
        self.digest=None

    def run(self, *args, **kwargs):
        return adb('-t', self.target, *args, **kwargs)

    def shell(self, cmd):
        return self.run('shell', cmd).decode('utf8', 'replace').strip()

    def free(self):
        value = self.shell('df -k /sdcard').splitlines()[-1].split()
        if len(value) < 5 or not value[3].isdigit():
            raise RuntimeError("無法確認面板剩餘空間。")
        return int(value[3]) * 1024

    def upload(self, path):
        check_vendor()
        path = Path(path)
        with path.open('rb') as f:
            digest = hashlib.file_digest(f,'sha256').hexdigest()
        name = 'lp' + digest[:20] + path.suffix
        play(name)
        remote = '/sdcard/' + name
        with TRANSFERS:
            self._transfer(path,remote,digest,name)
        self.digest=digest
        return name

    def upload_meter(self, data, cancelled):
        """Stage a card or movie without changing the active display's reconnect digest."""
        _check_meter(cancelled)
        extension = meter_extension(data)
        check_vendor()
        digest = hashlib.sha256(data).hexdigest()
        name = 'lm' + digest[:20] + extension
        play(name)
        with tempfile.TemporaryDirectory(prefix='LumaMeter-') as folder:
            path = Path(folder) / ('card' + extension)
            path.write_bytes(data)
            if not TRANSFERS.acquire(False):
                raise RuntimeError('面板正在接收其他檔案，本次監看更新已略過。')
            try:
                _check_meter(cancelled)
                # Retain the currently displayed card for rollback. A failed or
                # cancelled previous upload is reclaimed before adding another.
                active = getattr(self, 'digest', None)
                self.retire_meter('lm' + active[:20] if active else None)
                _check_meter(cancelled)
                self._transfer(path, '/sdcard/' + name, digest, name, cancelled)
            finally:
                TRANSFERS.release()
        return name, digest

    def _transfer(self,path,remote,digest,name,cancelled=None):
        exists = self.shell(f'if [ -e {remote} ]; then echo yes; else echo no; fi')
        if exists == 'no':
            space=max(0,self.free()-RESERVE)
            if space < path.stat().st_size:
                raise NoSpace(space,path.stat().st_size)
            directory = _monitor_dir() if cancelled is not None else RECEIPTS
            directory.mkdir(parents=True, exist_ok=True)
            staging='/sdcard/.lp-'+secrets.token_hex(12)+'.part'
            receipt = directory / name
            reserved = False
            publishing = False
            if cancelled is not None:
                _check_meter(cancelled)
            try:
                if cancelled is not None and name.endswith('.mp4'):
                    self.run('push', path.name, staging, cwd=str(path.parent), timeout=35, cancelled=cancelled)
                else:
                    self.run('push',path.name,staging,cwd=str(path.parent),timeout=10 if cancelled is not None else 90)
                if cancelled is not None:
                    _check_meter(cancelled)
                if self.shell('sha256sum '+staging).split()[:1]!=[digest]:
                    raise RuntimeError("傳輸校驗失敗，未切換畫面。")
                if cancelled is not None:
                    _check_meter(cancelled)
                    # Refuse to publish a stream of cards without cleanup receipts.
                    with receipt.open('x', encoding='ascii') as f:
                        reserved = True
                        f.write(digest)
                    _check_meter(cancelled)
                publishing = True
                result = self.shell(f'if [ ! -e {remote} ] && mv {staging} {remote}; then echo ok; fi')
                publishing = False
                if result != 'ok':
                    raise RuntimeError("未能完成面板存檔，請重試。")
            except Exception:
                try:self.shell('rm -f '+staging)
                except Exception:pass
                # A transport error during mv does not tell us whether it ran.
                # Keep its receipt until a later verified cleanup can decide.
                if reserved and not publishing:
                    receipt.unlink(missing_ok=True)
                raise
            if cancelled is None:
                receipt.write_text(digest,encoding='ascii')
                self.remaining=space-path.stat().st_size
        elif exists != 'yes':
            raise RuntimeError("無法確認面板檔案狀態。")
        elif self.shell('sha256sum ' + remote).split()[:1] != [digest]:
            raise RuntimeError("傳輸校驗失敗，未切換畫面。")

    def reconnect(self,name):
        play(name)
        fresh=Panel()
        if fresh.identity!=self.identity or not self.digest:
            raise RuntimeError("面板識別不同，已停止自動重連。")
        if fresh.shell('sha256sum /sdcard/'+name).split()[:1]!=[self.digest]:
            raise RuntimeError("面板上的內容不一致，請重新投放。")
        fresh.digest=self.digest
        return fresh

    def retire(self,current):
        """Only retire verified, superseded copies uploaded by this installation."""
        if current and METER_NAME.fullmatch(current):
            return self.retire_meter(current)
        if not RECEIPTS.is_dir():
            return
        self.retire_meter(None)
        for item in RECEIPTS.iterdir():
            if item.name==current or not re.fullmatch(r'lp[0-9a-f]{20}\.(png|mp4)',item.name):
                continue
            digest=item.read_text(encoding='ascii').strip()
            if not re.fullmatch('[0-9a-f]{64}',digest) or item.name[2:22]!=digest[:20]:
                continue
            remote='/sdcard/'+item.name
            if self.shell('sha256sum '+remote).split()[:1]==[digest]:
                if self.shell('rm '+remote+' && echo ok')=='ok':
                    item.unlink()

    def retire_meter(self, current):
        """Called under TRANSFERS. Never inspect or delete ordinary media receipts."""
        directory = _monitor_dir()
        if not directory.is_dir():
            return
        for item in directory.iterdir():
            # During upload only the prior digest is known. Protect that name
            # regardless of the outgoing or incoming media extension.
            if current in (item.name, item.stem) or not METER_NAME.fullmatch(item.name):
                continue
            if item.is_symlink() or not item.is_file() or item.stat().st_size != 64:
                continue
            raw = item.read_bytes()
            if not re.fullmatch(rb'[0-9a-f]{64}', raw):
                continue
            digest = raw.decode('ascii')
            if item.name[2:22] != digest[:20]:
                continue
            remote = '/sdcard/' + item.name
            exists = self.shell(f'if [ -e {remote} ]; then echo yes; else echo no; fi')
            if exists == 'yes':
                found = self.shell('sha256sum ' + remote).split()[:1]
                if found != [digest]:
                    continue
                if self.shell('rm ' + remote + ' && echo ok') != 'ok':
                    raise RuntimeError('無法清理舊的監看圖卡，已暫停更新。')
            elif exists != 'no':
                raise RuntimeError('無法確認監看圖卡檔案狀態。')
            item.unlink()

    def send(self, frame):
        if self.sock is None:
            self.sock = channel(self.target)
        self.sock.sendall(frame)
        reply = exact(self.sock, 1)
        return reply

    def show(self, name):
        return self.send(play(name))

    def pulse(self):
        return self.send(packet(0x15, bytes(150)))

    def awake(self):
        return 'state=ON' in self.shell('dumpsys power | grep "Display Power"')

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None
