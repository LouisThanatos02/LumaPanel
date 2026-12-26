"""On-demand hardware previews and time-stamped snapshots on the factory player."""
from dataclasses import dataclass,replace
import json
from math import ceil
from threading import Event
from time import monotonic, localtime, strftime

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, QSaveFile, QIODevice
from PySide6.QtGui import QAction

import capacity
import gauge
import media
import native
import sources
import telemetry
import standalone
import overlay
import overlay_media as layers
from meter_ui import MeterDialog


class Reader(QThread):
    """Only this thread touches the source. A slow read cannot queue a backlog."""
    result=Signal(int,object,str)

    def __init__(self,parent):
        super().__init__(parent)
        self.wake=Event()
        self.request=None
        self.factory=standalone.source

    def poll(self,epoch):
        self.request=epoch
        if not self.isRunning():self.start()
        self.wake.set()

    def idle(self):
        self.request=None
        self.wake.set()

    def shutdown(self):
        self.requestInterruption()
        self.wake.set()
        self.wait()

    def run(self):
        source=None
        try:
            while True:
                self.wake.wait()
                self.wake.clear()
                if self.isInterruptionRequested():return
                epoch=self.request
                if epoch is None:
                    if source:
                        source.close()
                        source=None
                    continue
                try:
                    if source is None:source=self.factory()
                    sample=source.read()
                    if not telemetry.fresh(sample):raise ValueError('等待最新監測資料…')
                    self.result.emit(epoch,sample,'')
                except ValueError as exc:
                    self.result.emit(epoch,None,str(exc))
                except Exception:
                    self.result.emit(epoch,None,'無法讀取硬體資訊，請確認監測元件可用。')
        finally:
            if source:source.close()


@dataclass(frozen=True)
class Display:
    index:int=0
    name:str=''
    mode:int=0
    interval:int=30

    def matches(self,sample):
        if self.index==-1:return self.mode in (0,2)
        return (0<=self.index<len(sample.gpus) and sample.gpus[self.index].name==self.name)


def snapshot(sample,selection):
    if not telemetry.fresh(sample):raise ValueError('取樣已過期，請等待新數值。')
    if not selection.matches(sample):raise ValueError('找不到原顯卡，請重新選擇。')
    return layers.png(gauge.render(sample,selection.index,selection.mode))


@dataclass(frozen=True)
class Feed:
    background:layers.Background
    layer:overlay.Layer
    layout:bytes=b''

    def same_display(self,other):
        if not (self.layout and self.layout==other.layout and self.background.digest
                and self.background.digest==other.background.digest):
            return False
        def visible(layer):
            return (layer.scale,layer.bx,layer.by,tuple(i for i in layer.items if i.enabled))
        return visible(self.layer)==visible(other.layer)


def _prepare(source,cached,progress,cancelled):
    """One verified private preview, including crop/trim/rate, never file names alone."""
    path=source.clip.path
    # A large original may be several GB even for a short selection. Avoid a full
    # extra read in that case. The ordinary renderer still validates file_key.
    if source.clip.key and media.file_key(path)!=source.clip.key:
        raise ValueError('背景檔案已變更，請重新載入素材。')
    if path.stat().st_size>capacity.LIMIT and not source.clip.checksum:
        return None,layers.prepare(source,progress,cancelled)
    digest=bytes.fromhex(sources.fingerprint(path,cancelled))
    if source.clip.checksum and source.clip.checksum!=digest.hex():
        raise ValueError('背景內容已改變，請使用「清單 → 修復素材連結」。')
    if source.digest is not None and source.digest!=digest:
        raise ValueError('試播成品內容已變更，請重新試播。')
    # View.rect may clamp the mutable view during render, so snapshot it first.
    key=(source.clip,replace(source.view) if source.view is not None else None,
         source.rate,source.frames,source.digest,digest)
    if cached and cached[0]==key:
        bg=cached[1]
        try:valid=bg.digest and sources.fingerprint(bg.clip.path,cancelled)==bg.digest.hex()
        except OSError:valid=False
        if valid and (not source.clip.key or media.file_key(path)==source.clip.key):
            return cached
    return key,layers.prepare(source,progress,cancelled)


@dataclass
class Playhead:
    """Virtual 24 fps playhead. The origin follows the first acknowledged play."""
    origin:float
    delay:float=0.

    def offset(self,now,frames):
        return int(max(0,now-self.origin+self.delay)*24+.5)%frames

    def observe(self,latency):
        self.delay=.5*self.delay+.5*min(8,max(0,latency))


def timing(path):
    try:
        if path.stat().st_size<=1024:
            data=json.loads(path.read_text('utf8'))
            interval=data['interval']
            if type(interval) is int and 1<=interval<=3600:
                return interval
    except (ValueError,OSError,KeyError,TypeError,RecursionError):
        pass
    return 30


class Monitor(QObject):
    """Keep telemetry and editor jobs independent. Playback serializes panel commands."""
    def __init__(self,window,button):
        super().__init__(window)
        self.window=window
        self.dialog=None
        self.reader=Reader(self)
        self.reader.result.connect(self.receive)
        self.timer=QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.refresh=QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.setTimerType(Qt.PreciseTimer)
        self.refresh.timeout.connect(self.tick)
        self.epoch=0
        self.sample=None
        self.timing_file=window.draft_path.parent/'monitor.json'
        self.interval=timing(self.timing_file)
        self.playhead=None
        self.current=Display(interval=self.interval)
        self.token=None
        self.pending=None
        self.sending=False
        self.disconnected=False
        self.problem=''
        self.next_update=0
        self.last_stamp=0
        self.jobs=set()
        self.preparing=None
        self._cache=None
        self._recover_due=False
        self.encoding=None
        self.source=None
        self.prepared=None
        self.outgoing=None
        self.initial=None
        self.feed=None
        self.layout_file=window.draft_path.parent/'overlay.json'
        self.layout=layers.read_layout(self.layout_file)
        self.snapping=True
        self.player=layers.Preview(self)
        self.player.frame.connect(self.frame)
        self.player.failed.connect(self.preview_failed)
        self.button=button('硬體監看',self.open)
        self.action=QAction('硬體監看…',window)
        self.action.setShortcut('Ctrl+M')
        self.action.setAutoRepeat(False)
        self.action.triggered.connect(self.open)
        window.addAction(self.action)
        self.custom=QAction('在素材上疊加硬體數值…',window)
        self.custom.setShortcut('Ctrl+Shift+M')
        self.custom.setAutoRepeat(False)
        self.custom.triggered.connect(lambda:self.open(custom=True))
        window.addAction(self.custom)
        window.files.menu().addAction(self.custom)
        window.tray_menu.insertAction(window.tray_browse,self.action)
        window.link.meterDone.connect(self.sent)
        self.controls()

    def controls(self):
        self.custom.setEnabled(not self.window.busy and bool(self.window.items))
        for obj in (self.button,self.action):
            obj.setEnabled(not self.window.busy)
        self.button.setObjectName('' if not self.token else 'meterOn')
        self.button.setToolTip(self.problem or '硬體即時監看　Ctrl+M\n在選取的素材上疊加數值　Ctrl+Shift+M')
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)

    def open(self,checked=False,*,custom=False):
        w=self.window
        if w.busy or self.dialog:return
        if not w.isVisible() or w.isMinimized():w.restore()
        w.end_preview()
        w.lock(True)
        c=self.current
        source=self.source=layers.Selection.from_window(w)
        mode=2 if custom and source else c.mode
        if mode==2 and not source:mode=0
        dlg=self.dialog=MeterDialog(w,c.index,mode,self.interval,bool(self.token),c.name,
                                    self.layout,source.title if source else '',
                                    bool(source and source.clip.motion),source.clip.seconds if source else 0,
                                    live=not self.feed or bool(self.feed.layout))
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.editor.snap.setChecked(self.snapping)
        dlg.editor.preset_path=self.layout_file.with_name('overlay-presets.json')
        dlg.modes.idClicked.connect(self.change_page)
        dlg.cast.connect(self.cast)
        dlg.stop.connect(self.stop)
        dlg.finished.connect(self.closed)
        dlg.open()
        if self.sample and telemetry.fresh(self.sample):dlg.present(self.sample,'')
        else:dlg.present(None,'正在讀取硬體資料…')
        self.change_page(mode)
        self.sync()

    def launch(self,job):
        self.jobs.add(job)
        job.progress.connect(self.progress)
        job.finished.connect(self.complete)
        job.start()

    def change_page(self,mode):
        if mode!=2 or not self.source:
            self.player.stop()
        elif self.prepared:
            self.player.display(self.prepared)
        elif not self.preparing:
            self.preparing=layers.Worker(_prepare,self.source,self._cache)
            self.preview_failed('正在準備素材…')
            self.launch(self.preparing)

    def frame(self,image):
        if self.dialog:self.dialog.set_background(image)

    def preview_failed(self,message):
        from PySide6.QtGui import QImage
        if self.dialog:self.dialog.set_background(QImage(),message)

    def progress(self,message):
        job=self.sender()
        if self.preparing is job:self.preview_failed(message)
        elif self.encoding is job and not job.cancelled():self.window.note(message)

    def complete(self):
        job=self.sender()
        self.jobs.discard(job)
        job.deleteLater()
        if job.fn is _prepare:
            if job is not self.preparing:return
            self.preparing=None
            self._cache=job.output if job.output and job.output[0] else None
            self.prepared=job.output[1] if job.output else None
            if not self.prepared:self.preview_failed(job.error)
            elif self.dialog and self.dialog.mode==2:self.player.display(self.prepared)
            return
        first=job is self.encoding
        if first:
            self.encoding=None
            self.window.cancel.hide()
        elif job.token is not self.token:return
        if job.cancelled() or job.error:
            self.sent(job.token,'已取消合成，面板畫面不變。' if job.cancelled() else job.error)
            return
        if first:self.window.note('正在傳送疊圖成品…')
        payload=job.output
        if first and self.outgoing.layout:
            try:job.stamp,values=self.initial.reading()
            except ValueError as exc:
                self.sent(job.token,str(exc))
                return
            payload=native.Live(payload,self.outgoing.layout,values,self.initial)
        self.window.link.commands.put(('meter',(job.token,payload,job.stamp,first)))

    def cancel_pending(self):
        if not self.encoding:return False
        # QThread ignores interruption after run() returns, even when its
        # finished signal is still queued for delivery on the UI thread.
        self.encoding.token.set()
        self.encoding.requestInterruption()
        self.window.cancel.setEnabled(False)
        self.window.note('正在取消合成…')
        return True

    def closed(self,*_):
        self.snapping=self.dialog.editor.snap.isChecked()
        if self.dialog.editor.committed!=self.layout:
            self.layout=self.dialog.editor.committed
            try:layers.write_layout(self.layout_file,self.layout)
            except OSError:self.window.note('無法寫入疊圖配置，本次執行仍會保留。',True)
        if self.preparing:self.preparing.requestInterruption()
        self.preparing=None
        self.player.stop()
        self.prepared=self.source=None
        self.dialog=None
        self.sync()
        if not self.pending:
            self.window.lock(False)
            self.window.start_preview()

    def stop(self):
        if self.dialog and self.token:
            self.dialog.reject()
            self.window.stop_cast()

    def sync(self):
        if self.dialog or self.token or self.initial:
            self.timer.start()
            self.tick()
        else:
            self.timer.stop()
            self.epoch+=1
            self.sample=None
            self.reader.idle()

    def recovered(self):
        self.disconnected=False
        if not self.token:return
        # Drop queued pre-disconnect samples. The device has only replayed the
        # last acknowledged reading and must not wait a whole interval for data.
        self.epoch+=1
        self.refresh.stop()
        self.next_update=0
        self._recover_due=self.sending
        if not self.sending:self.reader.poll(self.epoch)

    def tick(self):
        if self._switching():
            if self.pending[2] is None and not self.sending:
                if monotonic()-self._pending_start>5:
                    self._finish_switch('未取得新的讀值，保留原本的顯卡。')
                else:self.reader.poll(self.epoch)
            return
        if self.initial:
            self.reader.poll(self.epoch)
            return
        # With no preview open, read only near the next panel refresh.
        if self.refresh.isActive() and 0<=self.refresh.remainingTime()<500:return
        if self.dialog or (self.token and not self.sending and not self.pending
                           and not self.disconnected and monotonic()>=self.next_update-5):
            self.reader.poll(self.epoch)

    def receive(self,epoch,sample,message):
        if epoch!=self.epoch:return
        if sample and not telemetry.fresh(sample):
            sample=None
            message='等待最新監測資料…'
        self.sample=sample
        if self.dialog:self.dialog.present(sample,message)
        if self._switching():
            self._send_switch(sample,message)
            return
        if self.initial:
            try:
                self.initial.latest=(sample.stamp,self.make_frame(sample,self.pending[1],self.outgoing)) if sample else None
            except (ValueError,RuntimeError):
                self.initial.latest=None
            return
        if (not self.token or self.disconnected or self.pending or self.sending
                or self.window.link.preparing.is_set() or monotonic()<self.next_update):
            return
        if not sample:
            self.warn(message or '等待最新監測資料…')
            return
        if sample.stamp<=self.last_stamp:
            # The producer and panel clocks are independent. Poll again, never
            # transmit a second copy just because a timer expired.
            if self.current.interval<=2:self.refresh.start(250)
            return
        try:payload=self.make_frame(sample,self.current,self.feed)
        except (ValueError,RuntimeError) as exc:
            self.warn(str(exc))
            return
        self.sending=True
        self._sending_start=monotonic()
        self._sending_stamp=sample.stamp
        self.submit(self.token,payload,self.feed,sample.stamp,False)

    def make_frame(self,sample,config,feed):
        if not feed:return snapshot(sample,config)
        if not config.matches(sample):raise ValueError('找不到原顯卡，請重新選擇。')
        if feed.layout:
            return native.values(sample,config.index,(i.key for i in feed.layer.items if i.enabled))
        return overlay.render(sample,config.index,feed.layer)

    def submit(self,token,payload,feed,stamp,first):
        if feed:
            if feed.layout and not first:
                packet=native.Live(b'',feed.layout,payload)
                self.window.link.commands.put(('meter',(token,packet,stamp,False)))
                return
            offset=0
            if not first and self.playhead:
                offset=self.playhead.offset(self._sending_start,feed.background.frames)
            image=overlay.plate(feed.layer) if feed.layout else payload
            job=layers.Worker(layers.compose,feed.background,image,offset,token=token,
                              scale=feed.layer.scale,bx=feed.layer.bx,by=feed.layer.by)
            job.stamp=stamp
            if first:
                self.encoding=job
                if feed.background.clip.motion:
                    self.window.note('正在合成硬體數值與動態素材…')
                    self.window.cancel.setText('取消合成')
                    self.window.cancel.setEnabled(True)
                    self.window.cancel.show()
            self.launch(job)
        else:self.window.link.commands.put(('meter',(token,payload,stamp,first)))

    def schedule(self,started,failed=False):
        # Start-to-start cadence. There is never more than one periodic
        # encode/transfer in flight and no backlog to replay after a slow copy.
        now=monotonic()
        self.next_update=started+self.current.interval
        if failed:self.next_update=max(now+5,self.next_update)
        self.refresh.start(max(1,ceil(1000*(self.next_update-now))))

    def remember_timing(self,interval):
        if self.interval==interval:return
        self.interval=interval
        try:
            self.timing_file.parent.mkdir(parents=True,exist_ok=True)
            f=QSaveFile(str(self.timing_file))
            data=json.dumps(dict(interval=interval)).encode('utf8')
            if not f.open(QIODevice.WriteOnly) or f.write(data)!=len(data) or not f.commit():
                raise OSError()
        except OSError:
            self.window.note('投放成功，更新間隔只保留到程式關閉。',True)

    def _switching(self):
        # Only a data-only card switch reuses the current playback token.
        return bool(self.token and self.pending and self.pending[0] is self.token)

    def _send_switch(self,sample,message):
        token,config,stamp=self.pending
        if self.sending or stamp is not None:return
        if self.disconnected or not sample:
            self._finish_switch(message or '未取得新讀值，保留原本的顯卡。')
            return
        if sample.stamp<=self.last_stamp:
            # Wait for a distinct timestamp (including a concurrent periodic ack).
            self.refresh.start(250)
            return
        try:payload=self.make_frame(sample,config,self.outgoing)
        except (ValueError,RuntimeError) as exc:
            self._finish_switch(str(exc))
            return
        self.pending=(token,config,sample.stamp)
        self.submit(token,payload,self.outgoing,sample.stamp,False)

    def _finish_switch(self,error):
        w=self.window
        _,config,stamp=self.pending
        self.pending=None
        outgoing,self.outgoing=self.outgoing,None
        if error:
            w.note(error,True)
        else:
            # The backend retains the previous packet on a failed ack.
            self.current=config
            self.feed=outgoing
            self.last_stamp=stamp
            self.problem=''
            self.schedule(monotonic())
            self._live_status('已更新監看來源，背景繼續播放。')
        self.sync()
        w.lock(False)
        w.start_preview()

    def _live_status(self,message):
        w=self.window
        seconds=self.current.interval
        w.active=f'只傳數值 · 每 {seconds} 秒'
        if w.tray:w.tray.setToolTip('圓映　·　'+w.active)
        w.note(message)
        self.remember_timing(seconds)

    def cast(self,index,mode,seconds):
        s=self.sample
        d=self.dialog
        if not d or self.pending:return
        if not s or not telemetry.fresh(s):
            d.present(None,'取樣已過期，請稍候再試。')
            self.tick()
            return
        config=Display(index,d.name if index>=0 else '',mode,seconds)
        if mode==2 and not self.prepared:return
        if seconds and not 1<=seconds<=3600:return
        try:
            layout=native.layout(overlay.slots(d.layer)) if mode==2 and seconds and d.live.isChecked() else b''
            feed=Feed(self.prepared,d.layer,layout) if mode==2 else None
            payload=self.make_frame(s,config,feed)
        except (ValueError,RuntimeError) as exc:
            d.present(None,str(exc))
            return
        if layout and self.token and self.feed and self.feed.same_display(feed):
            if self.disconnected:
                d.present(None,'面板正在重連，請稍後再試。')
                return
            if index!=self.current.index or config.name!=self.current.name:
                self._pending_start=monotonic()
                self.pending=(self.token,config,None)
                self.outgoing=feed
                d.accept()
                self.window.note('正在切換監看來源…')
                self._send_switch(s,'')
                return
            # Changing the interval alone must not restart an animation.
            self.current=config
            self.feed=feed
            self.next_update=0
            self.refresh.start(1)
            d.accept()
            self._live_status(f'更新間隔已設為 {seconds} 秒，背景繼續播放。')
            return
        token=Event()
        self._pending_start=monotonic()
        self.pending=(token,config,s.stamp)
        self.outgoing=feed
        if layout:self.initial=native.Launch((s.stamp,payload))
        d.accept()
        self.window.note('正在傳送硬體圖卡…')
        self.submit(token,payload,feed,s.stamp,True)

    def sent(self,token,error):
        w=self.window
        if self._switching() and token is self.token and not self.sending:
            self._finish_switch(error)
            return
        if self.pending and self.pending[0] is token and token is not self.token:
            _,config,stamp=self.pending
            self.pending=None
            if self.initial:
                stamp=self.initial.accepted or stamp
                self.initial=None
            outgoing,self.outgoing=self.outgoing,None
            if error:
                w.note(error,True)
                self.sync()
            else:
                self.clear()
                self.current=config
                self.last_stamp=stamp
                title='素材疊圖' if outgoing else '硬體監看'
                if config.interval:
                    self.token=token
                    self.feed=outgoing
                    if outgoing and outgoing.layout:
                        title='只傳數值'
                    elif outgoing and outgoing.background.clip.motion:
                        self.playhead=Playhead(monotonic(),min(1,monotonic()-self._pending_start))
                    self.schedule(monotonic())
                    w.active=f'{title} · 每 {config.interval} 秒'
                else:
                    w.active=('素材疊圖 · ' if outgoing else '硬體快照 · ')+self.clock()
                w.active_digest=None
                if outgoing:
                    bg=outgoing.background
                    w.lights.cast(bg.clip.path,bg.digest,bg)
                else:
                    w.lights.cast()
                w.stop.setText('停止並熄屏')
                w.tray_stop.setText('停止並熄屏')
                if w.tray:w.tray.setToolTip('圓映　·　'+w.active)
                w.show_space()
                w.note(f'已投放「{w.active}」。'+('背景留在面板播放，更新數值不重傳素材。'
                       if outgoing and outgoing.layout else
                       '縮到系統匣後仍會更新。' if config.interval else '數值固定在本次取樣。'))
                if config.interval:self.remember_timing(config.interval)
                self.sync()
            w.lock(False)
            w.start_preview()
        elif self.token is token:
            self.sending=False
            self.schedule(self._sending_start,bool(error))
            if self._recover_due:self.recovered()
            if error:
                self.warn(error)
                if self._switching():self._finish_switch(error)
                return
            self.last_stamp=self._sending_stamp
            if self.playhead:self.playhead.observe(monotonic()-self._sending_start)
            recovered=bool(self.problem)
            self.problem=''
            self.controls()
            if self._switching():self.tick()
            if recovered and not w.busy:w.note('硬體監看已恢復更新。')

    def clock(self):
        return strftime('%H:%M:%S',localtime(self.last_stamp/1000))

    def warn(self,reason):
        if self.problem:return
        self.problem=f'圖卡停在 {self.clock()}，將自動重試。{reason}'
        w=self.window
        self.controls()
        if not w.busy:w.note(self.problem,True)
        w.tray_notice(self.problem)

    def clear(self):
        if self._switching():
            self.pending=self.outgoing=None
        self._recover_due=False
        self.refresh.stop()
        self.playhead=None
        if self.token:self.token.set()
        self.token=None
        self.feed=None
        self.sending=False
        self.disconnected=False
        self.problem=''
        if self.dialog:self.dialog.set_active(False)
        self.sync()
        self.controls()

    def shutdown(self):
        self.clear()
        self._cache=None
        self.player.stop()
        for job in self.jobs:job.requestInterruption()
        for job in self.jobs:job.wait()
        self.reader.shutdown()
