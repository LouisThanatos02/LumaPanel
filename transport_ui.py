"""Local playback. A seek changes the playhead, never the saved clip or the USB player."""
from collections import OrderedDict
from dataclasses import replace
import math
import media

from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtGui import QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QAbstractSpinBox, QLineEdit
from review_ui import FPS

FRAME_CACHE_BYTES = 12 * 1024 * 1024
SEEK_DELAY_MS = 55


class TransportUI:
    def setup_transport(self):
        self.player=None
        self.still=False
        self.has_frame=False
        self.frames=0
        self._position=0.0
        self._shown_sample=0.0
        self._requested=None
        self._return_to=None
        self._frame_cache=OrderedDict()
        self.refresh_clip=QTimer(self)
        self.refresh_clip.setSingleShot(True)
        self.refresh_clip.setInterval(SEEK_DELAY_MS)
        self.refresh_clip.timeout.connect(self.start_preview)
        self.loop_timer=QTimer(self)
        self.loop_timer.setSingleShot(True)
        self.loop_timer.setInterval(15)
        self.loop_timer.timeout.connect(self._loop_clip)
        self.trim.seek.connect(self.seek_to)
        self.pause.setToolTip('空白鍵暫停或續播。播放位置在選段外時，會從選段起點播放。')
        self.transport_keys=[]
        for key,action in (
            (Qt.Key_Space,self.toggle), (Qt.Key_I,self.trim.mark_start),
            (Qt.Key_O,self.trim.mark_end), (Qt.Key_Comma,lambda:self.step_transport(-1)),
            (Qt.Key_Period,lambda:self.step_transport(1))
        ):
            shortcut=QShortcut(QKeySequence(key),self)
            shortcut.setAutoRepeat(key in (Qt.Key_Comma,Qt.Key_Period))
            shortcut.activated.connect(action)
            self.transport_keys.append(shortcut)
        self.trim.back.setToolTip('往前 0.1 秒（,）')
        self.trim.forward.setToolTip('往後 0.1 秒（.）')
        QApplication.instance().focusChanged.connect(self.transport_controls)

    def transport_controls(self,*_):
        clip=self.preview.clip
        editable=not isinstance(self.focusWidget(),(QAbstractSpinBox,QLineEdit))
        play=bool(clip and clip.motion and not self.busy and editable)
        for i,key in enumerate(self.transport_keys):
            key.setEnabled(play and (i==0 or (i>=3 if self.review else self.trim.total>=.1)))

    def step_transport(self,direction):
        if self.review:self.step_review(direction)
        else:self.trim.step(direction*.1)

    def _set_paused(self,paused):
        self.paused=paused
        self.pause.setText('播放預覽' if paused else '暫停預覽')

    def _set_position(self,position):
        self._position=position
        if self.review:self.highlight_review(position)
        else:self.trim.tick(position)

    def remember_playhead(self):
        # The position shown at an exclusive out point and its last included frame differ.
        sample=self._requested if self._requested is not None else self._shown_sample
        self._return_to=(self.preview.clip.key,self.paused,self._position,sample)

    def begin_clip(self,clip):
        self._frame_cache.clear()
        self.frames=0
        self.has_frame=False
        self._requested=None
        self._position=clip.start
        self._shown_sample=clip.start
        self._set_paused(False)
        if self.review is None:
            saved,self._return_to=self._return_to,None
            if saved and clip.motion and saved[0]==clip.key:
                _,paused,position,sample=saved
                self._set_paused(paused)
                self._set_position(position)
                if paused:self._requested=sample
        self.start_preview()

    def toggle(self):
        clip=self.preview.clip
        if self.busy or not clip or not clip.motion:return
        self.end_preview()
        self._set_paused(not self.paused)
        if self.paused:
            if not self.has_frame and self._requested is None:
                self._requested=self._position
            if self._requested is not None:self.start_preview()
        else:
            self._requested=None
            end=clip.end or clip.duration
            if end and not clip.start<=self._position<end:
                self._set_position(clip.start)
            self.start_preview()

    def seek_to(self,position):
        clip=self.preview.clip
        if (self.busy or self.review or not clip or not clip.motion or clip.duration<.1
                or not math.isfinite(position)):return
        position=max(0,min(position,clip.duration))
        self._show_at(position,position)
        self.note('已暫停定位。按 I 設起點、O 設終點，空白鍵續播。')

    def _show_at(self,position,sample):
        """One in-flight decoder plus one latest request, including fast slider drags."""
        if self.player and not self.still:self.end_preview()
        self.loop_timer.stop()
        self._set_paused(True)
        self._set_position(position)
        self._requested=sample
        self.has_frame=False
        key=round(sample*1_000_000)
        if key in self._frame_cache:
            self.end_preview()
            self._frame_cache.move_to_end(key)
            self.preview.frame=self._frame_cache[key]
            self._shown_sample=sample
            self.preview.update()
            self.has_frame=True
            self._requested=None
        elif self.player is None and not self.refresh_clip.isActive():
            self.refresh_clip.start()

    def select_range(self,a,b):
        clip=replace(self.preview.clip,start=a,end=b)
        self.preview.clip=clip
        self.update_summary()
        edge=self.trim.edit_edge
        if self.paused or edge in ('start','end'):
            if edge=='end':
                # The out point is exclusive. Show the last sample included at 24 fps.
                count=max(1,math.floor(clip.seconds*24+.5))
                self._show_at(b or clip.duration,a+(count-1)/24)
            else:self._show_at(a,a)
        else:
            self.end_preview()
            self._requested=None
            self._set_position(a)
            self.has_frame=False
            self.refresh_clip.start()
        self.dirty('trim-'+(edge or 'input'))
        self.refresh_capacity()

    def start_preview(self):
        clip=self.preview.clip
        if self.shelf_dialog is not None or self.monitor.dialog or self.monitor.pending:return
        if not clip or not clip.motion or self.player or not self.isVisible():return
        if self.converting or self.refresh_clip.isActive() or self.isMinimized():return
        if self.paused and self._requested is None:return
        self.loop_timer.stop()
        self.still=self.paused
        self._origin=self._requested if self.still else self._position
        self.frames=0
        self.buf=bytearray()
        self.has_frame=False
        proc=QProcess(self)
        self.player=proc
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.readyReadStandardOutput.connect(self.read_frame)
        proc.finished.connect(self.ended)
        proc.errorOccurred.connect(self.preview_error)
        args=self.review_input(clip) if self.review else clip.preview(self.still,self._origin)
        proc.start(media.FFMPEG,args)

    def preview_error(self,error):
        if self.sender()!=self.player or error!=QProcess.FailedToStart:return
        proc,self.player=self.player,None
        proc.deleteLater()
        self._requested=None
        self.note('無法啟動預覽，請確認程式旁的 _internal 資料夾完整。',True)

    def read_frame(self):
        proc=self.player
        if proc is None or self.sender()!=proc:return
        self.buf.extend(bytes(proc.readAllStandardOutput()))
        c=self.preview.clip
        size=c.width*c.height*4
        count=len(self.buf)//size
        if not count:return
        self.frames+=count
        block=memoryview(self.buf)[(count-1)*size:count*size]
        image=QImage(block,c.width,c.height,QImage.Format_RGBA8888).copy()
        del block
        del self.buf[:count*size]
        if self.still:
            key=round(self._origin*1_000_000)
            self._frame_cache[key]=image
            while len(self._frame_cache)>1 and len(self._frame_cache)*size>FRAME_CACHE_BYTES:
                self._frame_cache.popitem(last=False)
            if self._requested is not None and round(self._requested*1_000_000)!=key:
                return
            self._requested=None
            self._shown_sample=self._origin
        else:
            position=self._origin+(self.frames-1)/(FPS if self.review else 15)
            stop=c.end or c.duration
            self._set_position(min(position,stop) if stop else position)
            self._shown_sample=self._position
        self.preview.frame=image
        if (len(self.items)>1 and not self.review and self.frames==1 and c.start and
                abs(self._origin-c.start)<.000001):
            self.thumbnails.accept(c,image)
        self.preview.update()
        self.has_frame=True

    def ended(self,code,status):
        proc=self.sender()
        if self.player!=proc:return
        if proc.bytesAvailable():self.read_frame()
        self.player=None
        proc.deleteLater()
        if self.still and self._requested is not None and self._requested!=self._origin:
            self.start_preview()
        elif code==0 and (self.has_frame or not self.still and self._origin>self.preview.clip.start):
            if not self.still:
                self.loop_timer.start()
        else:
            self._requested=None
            self.note('無法預覽此位置，請改選其他時間或重新載入素材。',True)

    def _loop_clip(self):
        if self.paused or not self.preview.clip:return
        self._position=self.preview.clip.start
        self.start_preview()

    def end_preview(self):
        self.refresh_clip.stop()
        self.loop_timer.stop()
        proc,self.player=self.player,None
        if proc:
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(2000)
            proc.deleteLater()
