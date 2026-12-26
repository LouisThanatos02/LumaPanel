"""Off-UI-thread conversion, USB upload, and panel playback lifetime."""
from contextlib import suppress
import hashlib
from pathlib import Path
import queue
import tempfile
import threading
import time
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage
import media
import native
import panel
import reel
import sources
import capacity
import delivery


def explain(e):
    if isinstance(e,(RuntimeError,ValueError)):
        return str(e)
    if isinstance(e, OSError):
        return "連線中斷或檔案無法讀取。請檢查 USB 和原始檔，再試一次。"
    return "操作逾時或檔案無法處理，請重新連線或換一個檔案。"


class Job(QThread):
    result = Signal(object)
    progress = Signal(str)
    error = Signal(str)
    transferring = Signal()
    missing = Signal(object)
    measured = Signal(object)

    def __init__(self, task, *args):
        super().__init__()
        self.task = task
        self.args = args
        self.gate=threading.Lock()
        self.cancelled=threading.Event()
        self.sealed=False
        self.rate=None
        self.adapt=False
        self.device_error=False
        self.review_digest=None
        self.no_space=False

    def cancel(self):
        with self.gate:
            if self.sealed:return False
            self.cancelled.set()
            return True

    def commit(self):
        with self.gate:
            if self.cancelled.is_set():raise media.Cancelled()
            self.sealed=True
        self.transferring.emit()

    def run(self):
        try:
            if self.task == 'open':
                self.result.emit(media.load(*self.args))
            elif self.task=='batch':
                result=reel.load(*self.args,self.progress.emit,self.cancelled.is_set)
                self.commit()
                self.result.emit(result)
            elif self.task in ('save','pack'):
                self.result.emit(sources.export(*self.args,self.task=='pack',self.progress.emit,
                                                self.cancelled.is_set,self.commit))
            elif self.task == 'probe':
                self.result.emit(panel.Panel().free())
            elif self.task in ('send','review','export'):
                if self.cancelled.is_set():raise media.Cancelled()
                self.device_error=self.task=='send'
                device = panel.Panel() if self.task=='send' else None
                with tempfile.TemporaryDirectory(prefix='LumaPanel-') as tmp:
                    if isinstance(self.args[0],list):
                        items,cache=self.args[:2]
                        if self.adapt and device is not None:
                            free=device.free()
                            self.measured.emit(free)
                            self.rate=capacity.plan(items,free-panel.RESERVE,True).rate
                        self.device_error=False
                        out=cache.prepare(items,self.progress.emit,self.cancelled.is_set,rate=self.rate,
                                          review_digest=self.review_digest)
                        self.output_digest=cache.single_check if len(items)==1 else cache.check
                    elif self.task=='send':
                        self.device_error=False
                        out = media.render(*self.args,tmp,self.progress.emit,self.cancelled.is_set,rate=self.rate)
                        self.output_digest=reel.digest(out)
                    else:
                        raise ValueError('請先選擇素材再試看或另存成品。')
                    self.output_bytes=out.stat().st_size
                    if self.task=='export':
                        path=delivery.write(self.args[2],out,self.output_digest,
                                            self.progress.emit,self.cancelled.is_set,self.commit)
                        self.result.emit(path)
                        return
                    if self.task=='review':
                        result=media.load(out)
                        self.frame_counts=cache.frame_counts
                        if result.motion and (len(self.frame_counts)!=len(items) or min(self.frame_counts)<1):
                            raise ValueError('無法核對成品的影片長度，請重新試看。')
                        self.commit()
                        self.result.emit(result)
                        return
                    self.commit()
                    self.progress.emit(f"正在傳送並核對檔案　{capacity.size(out.stat().st_size)}")
                    self.device_error=True
                    name=device.upload(out)
                    if hasattr(device,'remaining'):
                        self.measured.emit(device.remaining+panel.RESERVE)
                    self.result.emit((device,name))
            else:
                raise ValueError('無法辨識操作。')
        except panel.NoSpace as ex:
            self.device_error=False
            self.no_space=True
            self.measured.emit(ex.space+panel.RESERVE)
            self.error.emit(str(ex))
        except sources.RelinkRequired as ex:
            self.missing.emit(ex)
        except Exception as ex:
            if isinstance(ex,OSError) and self.task=='export':
                self.error.emit('無法另存成品，請確認原檔仍在，並檢查目的地權限及空間。')
                return
            if isinstance(ex,OSError) and self.task in ('pack','save'):
                self.error.emit('無法寫入清單或複製素材，請檢查檔案權限及磁碟空間。')
                return
            self.error.emit(explain(ex))


class _MeterLost(RuntimeError):
    """A display change was attempted and the previous display could not be restored."""


class _MeterRetry(RuntimeError):
    """The current playback channel failed its preflight heartbeat."""


class Playback(QThread):
    startedPlaying = Signal(str)
    playFailed = Signal(str)
    meterDone = Signal(object, str)
    notice = Signal(str)
    stopped = Signal(str)
    lost = Signal(str)
    reconnecting = Signal(str)
    recovered = Signal()
    heartbeat = 5
    retry_delays = (1,3,6)
    _retry_notice = '面板正在重連，本次監看更新已略過。'

    def __init__(self):
        super().__init__()
        self.commands = queue.Queue()
        self.preparing=threading.Event()
        self._forget_meter()

    def _forget_meter(self):
        self._meter_token = self._meter_device = None
        self._meter_identity = None
        self._meter_stamp = 0
        self._live = self._live_digest = None

    def _pulse(self, device):
        # The factory heartbeat is a zero-filled 0x15 values packet. Sending it
        # to a live layout would visibly erase the last accepted readings.
        if self._live is not None:
            native.update(device, self._live)
        elif device.pulse() != b'2':
            raise RuntimeError('面板回覆異常，請重新投放。')

    def _restore(self, device, name):
        device.close()
        panel.check_vendor()
        if name is None:
            if device.show(panel.CLOSE) != b'1':
                raise RuntimeError('面板未接受熄屏指令。')
            return
        if self._live is not None:
            device.digest = self._live_digest
        if device.show(name) != b'0':
            raise RuntimeError('面板未接受恢復指令。')
        if self._live is not None:
            native.activate(device, name, self._live)

    def _update_live(self, device, live, ready):
        if self._live is None or live.data or live.layout != self._live.layout:
            raise ValueError('監看版面不符，請重新投放。')
        ready()
        try:
            native.update(device, live)
        except Exception as exc:
            raise _MeterRetry('面板未確認監看數值，正在重連。') from exc
        try:
            ready()
        except Exception:
            # A cancellation may arrive while waiting for the acknowledgement.
            try:
                native.update(device, self._live)
            except Exception as exc:
                raise _MeterRetry('面板未確認原監看數值，正在重連。') from exc
            raise
        self._live = native.Live(b'', live.layout, live.values)

    def _reject_during_retry(self, value):
        token = value[0] if isinstance(value, (tuple, list)) and value else None
        self.meterDone.emit(token, self._retry_notice)

    def _queued_control(self):
        # A new sample can arrive on every slow reconnect. Acknowledge those
        # samples without abandoning a verified connection. Real controls win.
        for _ in range(self.commands.qsize()):
            command = self.commands.get_nowait()
            if command[0] != 'meter':
                return command
            self._reject_during_retry(command[1])
        return None

    def _with_pulses(self, operation, heartbeat_wait):
        """Only file I/O runs in parallel. This thread still owns the player socket."""
        abort = threading.Event()
        finished = threading.Event()
        result, errors = [], []

        def work():
            try:
                result.append(operation(abort.is_set))
            except Exception as exc:
                errors.append(exc.with_traceback(None))
            finally:
                finished.set()

        worker = threading.Thread(target=work, name='LumaMeterTransfer')
        worker.start()
        try:
            while not finished.wait(heartbeat_wait()):
                pass
        finally:
            abort.set()
            worker.join()
        if errors:
            raise errors.pop()
        return result[0]

    def _meter(self, request, device, name, retries, heartbeat_wait):
        token, payload, stamp, initial = request
        if not isinstance(token, threading.Event) or type(initial) is not bool:
            raise ValueError('監看指令格式不符。')
        if retries is not None:
            raise RuntimeError(self._retry_notice)
        if not initial and (token is not self._meter_token or device is not self._meter_device
                            or device is None or self.preparing.is_set()
                            or getattr(device, 'identity', None) != self._meter_identity):
            raise RuntimeError('監看已結束或面板已切換。')

        live = payload if isinstance(payload, native.Live) else None
        if live is not None:
            if (type(live.data) is not bytes or type(live.layout) is not bytes or not live.layout
                    or type(live.values) is not bytes or not live.values):
                raise ValueError('監看數值或版面格式不符。')
        elif not initial and self._live is not None:
            raise ValueError('監看模式已切換，請重新投放。')
        update = live is not None and not initial
        data = live.data if live is not None else payload
        extension = None if update else panel.meter_extension(data)
        video = extension == '.mp4'
        start_age, switch_age = (30000, 45000) if video else (4000, 8000)

        def cancelled():
            return token.is_set() or (not initial and self.preparing.is_set())

        def ready(limit=start_age):
            if cancelled():
                raise RuntimeError('已取消監看投放。')
            if (type(stamp) is not int or not (0 if video or update else -100) <= time.time_ns() // 1_000_000 - stamp <= limit
                    or (not initial and stamp <= self._meter_stamp)):
                raise RuntimeError('監看資料已過期，請重新整理。')

        def transfer_cancelled():
            if video:
                ready(switch_age)
            return cancelled()

        ready()
        if update:
            self._update_live(device, live, ready)
            return device, name
        if not video and (data[12:16] != b'IHDR' or data[16:24] != b'\x00\x00\x01\xe0' * 2
                          or QImage.fromData(data, 'PNG').isNull()):
            raise ValueError('監看圖卡必須是 480 × 480 的 PNG 圖片。')
        digest = hashlib.sha256(data).hexdigest()
        if initial and device is not None:
            # Do not switch away from a playing file on the edge of a reconnect.
            panel.check_vendor()
            ready()
            try:
                self._pulse(device)
            except Exception as exc:
                raise _MeterRetry('面板連線中斷，未啟動監看。') from exc
        # Accept only a fresh sample. Device validation (including wm size) and
        # the verified USB copy take additional time, independently of ARGUS.
        ready()
        candidate = device if device is not None else panel.Panel()
        previous = getattr(candidate, 'digest', None)
        attempted = displayed = False
        try:
            ready(switch_age)
            if device is not None:
                def upload(aborted):
                    return candidate.upload_meter(data, lambda: aborted() or transfer_cancelled())
                target, checksum = self._with_pulses(upload, heartbeat_wait)
            else:
                target, checksum = candidate.upload_meter(data, transfer_cancelled)
            if checksum != digest or target != 'lm' + digest[:20] + extension:
                raise ValueError('監看圖卡校驗失敗，未切換畫面。')
            ready(switch_age)
            panel.check_vendor()
            ready(switch_age)
            if live is not None and live.launch is not None:
                # The USB copy may be slow. Commit the latest confirmed reading
                # before changing the screen, never the one from before encoding.
                stamp, packet = live.launch.reading()
                live.launch.accepted = stamp
                live = native.Live(data, live.layout, packet)
                ready(4000)
            attempted = True
            if candidate.show(target) != b'0':
                raise RuntimeError('面板未接受監看圖卡。')
            displayed = True
            if cancelled():
                raise RuntimeError('已取消監看投放。')
            if live is not None:
                native.activate(candidate, target, live)
                if cancelled():
                    raise RuntimeError('已取消監看投放。')
            candidate.digest = checksum
            self._live = native.Live(b'', live.layout, live.values) if live is not None else None
            self._live_digest = checksum if live is not None else None
            return candidate, target
        except Exception:
            candidate.digest = previous
            if attempted:
                try:
                    if device is None and not displayed and not cancelled():
                        raise RuntimeError('沒有可恢復的播放。')
                    self._restore(candidate, name if device is not None else None)
                except Exception as restore:
                    with suppress(Exception):
                        candidate.close()
                    raise _MeterLost('監看投放失敗，無法確認面板畫面。請重新投放。') from restore
            if device is None:
                with suppress(Exception):
                    candidate.close()
            raise

    def run(self):
        device = None
        name = None
        tick = 0
        retries=None
        cleanup=False
        deadline = 0
        pending = None

        def heartbeat_wait():
            nonlocal tick, deadline
            remaining = deadline - time.monotonic()
            if remaining > 0:
                return remaining
            if tick % 3 == 0:
                panel.check_vendor()
            try:
                self._pulse(device)
            except Exception as exc:
                raise _MeterRetry('面板連線中斷，未切換監看畫面。') from exc
            tick += 1
            deadline = time.monotonic() + self.heartbeat
            return self.heartbeat

        while True:
            try:
                # Card refreshes and rejected commands must not postpone a heartbeat or retry.
                delay = max(0, deadline - time.monotonic()) if device is not None else None
                if pending is not None:
                    cmd, value = pending
                    pending = None
                else:
                    cmd, value = self.commands.get(timeout=delay)
            except queue.Empty:
                cmd, value = ('retry' if retries is not None else 'pulse'), None
            try:
                if cmd == 'meter' and device is not None and time.monotonic() >= deadline:
                    if retries is not None:
                        self._reject_during_retry(value)
                        cmd, value = 'retry', None
                    else:
                        pending = (cmd, value)
                        cmd, value = 'pulse', None
                if cmd == 'meter':
                    token = value[0] if isinstance(value, (tuple, list)) and value else None
                    try:
                        device, name = self._meter(value, device, name, retries, heartbeat_wait)
                    except Exception as exc:
                        self.meterDone.emit(token, explain(exc) or '監看投放失敗。')
                        if isinstance(exc, _MeterRetry):
                            cmd = 'pulse'
                            raise
                        if isinstance(exc, _MeterLost):
                            raise
                        continue
                    self._meter_token, self._meter_device = token, device
                    self._meter_identity = getattr(device, 'identity', None)
                    self._meter_stamp = value[2]
                    if isinstance(value[1],native.Live) and value[1].launch:
                        self._meter_stamp = value[1].launch.accepted
                    if value[3]:
                        tick = 0
                        deadline = time.monotonic() + self.heartbeat
                    if value[3] or self._live is None:
                        cleanup = True
                    self.meterDone.emit(token, '')
                    continue
                if cmd == 'play':
                    new_device, next_name, label = value
                    panel.check_vendor()
                    candidate = (new_device if device is None or new_device.target != device.target
                                 or retries is not None else device)
                    try:
                        if candidate.show(next_name) != b'0':
                            raise RuntimeError('面板未接受播放指令，請重試。')
                    except Exception:
                        if candidate is not device:
                            with suppress(Exception):
                                candidate.close()
                        if self._live is None or device is None or retries is not None:
                            raise
                        self._restore(device, name)
                        self.playFailed.emit('投放失敗，已恢復原本的監看畫面。')
                        continue
                    if device is not None and candidate is not device:
                        device.close()
                    device = candidate
                    device.digest = new_device.digest
                    name=next_name
                    retries=None
                    self._forget_meter()
                    self.startedPlaying.emit(label)
                    tick = 0
                    cleanup=True
                elif cmd=='retry':
                    fresh=device.reconnect(name)
                    if self._meter_token is not None and (
                            getattr(fresh, 'identity', None) != self._meter_identity
                            or fresh.digest != device.digest):
                        fresh.close()
                        raise RuntimeError('監看面板或內容不一致，已停止重連。')
                    pending = self._queued_control()
                    if pending is not None:
                        fresh.close()
                        continue
                    device=fresh
                    panel.check_vendor()
                    pending = self._queued_control()
                    if pending is not None:
                        device.close()
                        continue
                    if device.show(name)!=b'0':
                        raise RuntimeError('面板未接受復播指令。')
                    if self._live is not None:
                        native.activate(device, name, self._live)
                    if self._meter_token is not None:
                        self._meter_device = device
                    retries=None
                    tick=0
                    self.recovered.emit()
                elif cmd == 'pulse':
                    if tick % 3 == 0:
                        panel.check_vendor()
                    self._pulse(device)
                    tick += 1
                    deadline = time.monotonic() + self.heartbeat
                    if cleanup and not self.preparing.is_set() and panel.TRANSFERS.acquire(False):
                        try:
                            if not self.preparing.is_set():
                                cleanup=False
                                if self._meter_token is None:
                                    device.retire(name)
                                else:
                                    # Verifying a retired movie's SHA can also take several seconds.
                                    self._with_pulses(lambda _: device.retire_meter(name), heartbeat_wait)
                        except (_MeterRetry, panel.VendorRunning):
                            raise
                        except Exception:
                            self.notice.emit("投放中，部分舊的暫存副本未能清除。")
                        finally:
                            panel.TRANSFERS.release()
                    if tick == 4 and not device.awake():
                        self.notice.emit("面板仍在喚醒，請等候幾秒。")
                else:
                    self._forget_meter()
                    msg = "已停止投放"
                    if device and retries is not None:
                        msg='已取消重連。連線中斷，無法確認面板熄屏。'
                        device.close()
                        device=None
                        retries=None
                    if device:
                        panel.check_vendor()
                        if device.show(panel.CLOSE)==b'1':
                            msg = "已送出熄屏指令"
                        device.close()
                        device = None
                    self.stopped.emit(msg)
                if cmd != 'pulse':
                    deadline = time.monotonic() + self.heartbeat
            except Exception as ex:
                if device:
                    with suppress(Exception):
                        device.close()
                if cmd in ('pulse','retry') and device and not isinstance(ex,panel.VendorRunning):
                    retries=0 if retries is None else retries+1
                    if retries<len(self.retry_delays):
                        deadline = time.monotonic() + self.retry_delays[retries]
                        self.reconnecting.emit(f'面板斷線，準備重連 {retries+1}/{len(self.retry_delays)}')
                        continue
                if cmd in ('pulse', 'retry'):
                    # An initial request queued during a failed final reconnect
                    # belongs to that device. Never replay it on a different USB panel.
                    if pending is not None and pending[0] == 'meter':
                        self._reject_during_retry(pending[1])
                        pending = None
                    if pending is None:
                        pending = self._queued_control()
                retries=None
                self._forget_meter()
                device = None
                self.lost.emit(explain(ex))
            finally:
                # Queue.get() can wait indefinitely when idle. Drop the previous
                # request's potentially 100 MiB payload before blocking again.
                value = None
            if cmd=='exit':
                return
