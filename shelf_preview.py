"""Small local player for a single verified copy of a favorite."""
from pathlib import Path
import tempfile
import threading

from PySide6.QtCore import Qt,QPointF,QRectF,QSignalBlocker,QProcess,QTimer,Signal
from PySide6.QtGui import QColor,QImage,QImageReader,QPainter,QPainterPath,QPen
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QSizePolicy,QSlider
import media
from review_ui import FPS,clock

SIDE=480
FRAME_BYTES=SIDE*SIDE*4


class _Snapshot(threading.Thread):
    """Transfer ownership of a verified video copy to the GUI only after the copy succeeds."""
    def __init__(self,library,entry):
        super().__init__(daemon=True)
        self.library=library
        self.entry=entry
        self.cancelled=threading.Event()
        self.lock=threading.Lock()
        self.folder=None
        self.path=None
        self.image=None
        self.error=''

    def release(self):
        self.cancelled.set()
        with self.lock:
            folder,self.folder=self.folder,None
        if folder:folder.cleanup()

    def run(self):
        temp=None
        try:
            temp=tempfile.TemporaryDirectory(prefix='LumaShelf-')
            root=Path(temp.name)
            path=Path(self.library.snapshot(self.entry,root,lambda _:None,self.cancelled.is_set))
            if self.cancelled.is_set():return
            if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
                raise ValueError('無法讀取收藏副本。')
            if self.entry.suffix=='.png':
                reader=QImageReader(str(path),b'png')
                try:
                    if reader.size().toTuple()!=(SIDE,SIDE):
                        raise ValueError('收藏圖片的尺寸不符。')
                    self.image=reader.read()
                finally:del reader
                if self.image.isNull():raise ValueError('無法讀取收藏圖片。')
            else:
                with self.lock:
                    if not self.cancelled.is_set():
                        self.path=path
                        self.folder,temp=temp,None
        except ValueError as ex:
            self.error=str(ex) or '無法讀取收藏。'
        except Exception:
            self.error='無法核對收藏，請確認檔案完整並重試。'
        finally:
            if temp:temp.cleanup()


class _Circle(QWidget):
    def __init__(self):
        super().__init__()
        self.image=QImage()
        self.setMinimumSize(154,148)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)

    def paintEvent(self,event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
            center=QPointF(self.width()/2,self.height()/2)
            r=min(SIDE,self.width(),self.height())/2-7
            rect=QRectF(center.x()-r,center.y()-r,r*2,r*2)
            circle=QPainterPath()
            circle.addEllipse(rect)
            p.fillPath(circle,QColor('#141f2b' if self.image.isNull() else '#000000'))
            if self.image.isNull():
                p.setPen(QColor('#94a9bd'))
                p.drawText(rect,Qt.AlignCenter,'選取成品預覽')
            else:
                p.setClipPath(circle)
                p.drawImage(rect,self.image)
                p.setClipping(False)
            p.setPen(QPen(QColor('#5d7c8d'),1.3))
            p.drawPath(circle)
            p.setPen(QPen(QColor('#293e50'),1.5))
            p.drawEllipse(center,r+4,r+4)


class _Seek(QSlider):
    """Clicking a groove sets the playhead directly instead of paging."""
    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName('收藏預覽時間軸')
        self.setToolTip('點選或拖曳定位，左右鍵逐幀移動。')
        self.setFixedHeight(22)

    def _place(self,e):
        ratio=max(0,min(1,(e.position().x()-8)/max(1,self.width()-16)))
        self.setValue(round(ratio*self.maximum()))

    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton:
            self.setSliderDown(True)
            self._place(e)

    def mouseMoveEvent(self,e):
        if self.isSliderDown():self._place(e)

    def mouseReleaseEvent(self,e):
        if e.button()==Qt.LeftButton and self.isSliderDown():
            self._place(e)
            self.setSliderDown(False)


class ShelfPreview(QWidget):
    errorOccurred=Signal(str)

    def __init__(self,library,parent=None):
        super().__init__(parent)
        self.library=library
        self.entry=None
        self.paused=True
        self.canvas=_Circle()
        self.slider=_Seek()
        self.play=QPushButton('播放')
        self.play.setAutoDefault(False)
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.setFixedSize(74,30)
        self.play.setStyleSheet('QPushButton{padding:3px 8px;font-size:14px;border-radius:8px;}')
        self.play.setToolTip('只在電腦上預覽，不會切換面板。')
        self.status=QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setObjectName('muted')
        self.status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.status.setMinimumHeight(27)
        self.status.setStyleSheet('font: 14px "Segoe UI";')
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(5)
        layout.addWidget(self.canvas,1)
        layout.addWidget(self.slider)
        row=QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.play)
        row.addWidget(self.status,1)
        layout.addLayout(row)
        self.play.clicked.connect(self.toggle)
        self.slider.sliderPressed.connect(self.pause)
        self.slider.valueChanged.connect(self.seek_frame)
        self._task=None
        self._source=None
        self._pending=False
        self.player=None
        self._frame=0
        self._target=None
        self._buffer=bytearray()
        self._poll=self._timer(self._check)
        self._seek_delay=self._timer(self._seek_still)
        self._timeout=self._timer(self._expired)
        self.set_entry(None)

    def _timer(self,slot):
        timer=QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(slot)
        return timer

    @property
    def position(self):
        return self._frame/FPS

    def _time(self):
        self.status.setText(f'{clock(self._frame)} / {clock(self.entry.frames)}')

    def _show(self,image):
        self.canvas.image=image
        self.canvas.update()

    def _poster(self):
        self._frame=0
        with QSignalBlocker(self.slider):
            self.slider.setSliderDown(False)
            self.slider.setValue(0)
        self._show(QImage.fromData(self.entry.cover,'PNG') if self.entry else QImage())

    def set_entry(self,entry):
        if entry is not None and self.entry is not None and entry.digest==self.entry.digest:
            self.entry=entry
            return
        self._clear()
        self.entry=entry
        self._poster()
        video=bool(entry and entry.suffix=='.mp4')
        self.play.setVisible(video)
        self.play.setEnabled(video)
        self.play.setText('播放')
        self.slider.setVisible(video)
        self.slider.setRange(0,max(0,entry.frames-1) if video else 0)
        self.status.setToolTip('')
        if video:self._time()
        elif entry:self._request(80)
        else:self.status.clear()

    def _request(self,delay=0):
        self._pending=True
        self.status.setToolTip('')
        self.status.setText('正在核對成品…')
        self.play.setText('取消')
        self._poll.start(delay)

    def _check(self):
        # Never start a second copy while a cancelled selection is unwinding.
        job=self._task
        if job:
            if job.is_alive():
                self._poll.start(20)
                return
            self._task=None
            if not job.cancelled.is_set() and self._pending and self.entry and job.entry.digest==self.entry.digest:
                self._pending=False
                if job.error:
                    job.release()
                    self._fail(job.error)
                elif job.image is not None:
                    self._show(job.image)
                    self.status.setText('靜態圖片　·　480 × 480')
                elif job.path:
                    self._source=job
                    self.slider.setEnabled(self.entry.frames>1)
                    self._start(0,False)
                else:self._fail('無法讀取收藏。')
                return
            job.release()
        if self._pending and self.entry:
            self._task=_Snapshot(self.library,self.entry)
            self._task.start()
            self._poll.start(20)

    def toggle(self):
        if not self.entry:return
        if self.entry.suffix=='.png':
            self.play.hide()
            self._request()
            return
        if self._pending:
            self._clear()
            self.play.setText('播放')
            self._time()
        elif not self._source:
            self._request()
        elif not self.paused:
            self.pause()
        else:
            frame=self._target if self._target is not None else self._frame
            # A newly requested still may not have delivered its pixels before Resume.
            if self._target is None and self.player and not self._got:frame=self._next
            self._stop()
            self._start(frame,False)

    def suspend(self):
        # A not-yet-verified video still reports paused. Do not let it begin
        # decoding behind the next dialog when the pending snapshot finishes.
        if self._pending and self.entry and self.entry.frames:self.toggle()
        else:self.pause()

    def pause(self):
        if self.paused:return
        self._stop()
        self.paused=True
        self.play.setText('續播')
        self._time()

    def seek_frame(self,frame):
        if not self._source:return
        self.pause()
        self._target=max(0,min(frame,self.entry.frames-1))
        if self.player is None:self._seek_delay.start(45)

    def _seek_still(self):
        if self._target is not None and self._source:
            self._start(self._target,True)

    def _start(self,frame,still):
        # The verified file is our 24 fps H.264 output. Seek slightly before the PTS,
        # then advance in output-frame order, including the wrap at the end.
        self.paused=still
        self._target=None
        self._next=frame
        self._buffer.clear()
        self.play.setText('續播' if still else '暫停')
        self.status.setText('定位中…' if still else '準備播放…')
        args=[*media.BASE,'-loglevel','error']
        # With an input seek, FFmpeg may repeat the end of the last GOP before
        # the first full loop. Play the suffix once, then loop without a seek.
        self._partial=bool(frame and not still)
        if not still and not self._partial:args+=['-stream_loop','-1']
        args+=media.source(self._source.path,max(0,(frame-.1)/FPS))
        args+=['-frames:v','1'] if still else ['-vf',f'setpts=N/({FPS}*TB),realtime']
        args+=['-threads:v','1','-fps_mode','passthrough','-pix_fmt','rgba','-f','rawvideo','pipe:1']
        self.player=proc=QProcess(self)
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.readyReadStandardOutput.connect(self._read)
        proc.finished.connect(self._ended)
        proc.errorOccurred.connect(self._error)
        self._got=False
        self._timeout.start(10000)
        proc.start(media.FFMPEG,args)

    def _read(self):
        if self.sender() is not self.player or not self.player:return
        self._buffer.extend(bytes(self.player.readAllStandardOutput()))
        n=len(self._buffer)//FRAME_BYTES
        if not n:return
        self._got=True
        self._timeout.start(10000)
        index=(self._next+n-1)%self.entry.frames
        self._next=index+1
        block=memoryview(self._buffer)[(n-1)*FRAME_BYTES:n*FRAME_BYTES]
        frame=QImage(block,SIDE,SIDE,SIDE*4,QImage.Format_RGBA8888).copy()
        del block
        del self._buffer[:n*FRAME_BYTES]
        if self._target is not None and self._target!=index:return
        self._target=None
        self._frame=index
        self._show(frame)
        with QSignalBlocker(self.slider):self.slider.setValue(index)
        self._time()

    def _ended(self,code,status):
        proc=self.sender()
        if proc is not self.player:return
        if proc.bytesAvailable():self._read()
        self.player=None
        self._timeout.stop()
        proc.deleteLater()
        if self._target is not None:self._seek_delay.start(20)
        elif (self._partial and status==QProcess.NormalExit and not code
              and self._got and self._next==self.entry.frames):
            self._start(0,False)
        elif not self.paused or code or not self._got:self._fail('成品無法播放，請重新選取或重試。')

    def _error(self,error):
        if self.sender() is self.player and error==QProcess.FailedToStart:
            self._fail('無法啟動預覽，請確認程式檔案完整。')

    def _expired(self):
        if self.player:self._fail('預覽逾時，請重試。')

    def _fail(self,message):
        self._clear()
        self._poster()
        self.play.setVisible(True)
        self.play.setEnabled(True)
        self.play.setText('重試')
        self.status.setText('無法預覽')
        self.status.setToolTip(message)
        self.errorOccurred.emit(message)

    def _stop(self):
        self._seek_delay.stop()
        self._timeout.stop()
        proc,self.player=self.player,None
        if proc:
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(2000)
            proc.deleteLater()
        self._buffer.clear()

    def _clear(self):
        self._stop()
        self._poll.stop()
        self._pending=False
        self.paused=True
        self._target=None
        self.slider.setEnabled(False)
        if self._source:
            self._source.release()
            self._source=None
        if self._task:
            self._task.release()
            if not self._task.is_alive():self._task=None

    def shutdown(self):
        self.set_entry(None)
        if self._task:
            self._task.join(.25)
            if not self._task.is_alive():self._task=None

    def hideEvent(self,event):
        self.suspend()
        super().hideEvent(event)

    def closeEvent(self,event):
        self.shutdown()
        super().closeEvent(event)
