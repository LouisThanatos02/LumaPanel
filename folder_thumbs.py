"""One local first-frame process, scoped to the visible portion of the folder picker."""
from collections import OrderedDict
from PySide6.QtCore import QEvent,QObject,QProcess,QSize,Qt,QTimer
from PySide6.QtGui import QColor,QIcon,QImage,QPainter,QPen,QPixmap
import media


WIDTH,HEIGHT=132,90


def _icon(data=None,error=False):
    tile=QPixmap(WIDTH,HEIGHT)
    tile.fill(QColor('#192634'))
    with QPainter(tile) as p:
        if data:
            image=QImage(data,WIDTH,HEIGHT,WIDTH*4,QImage.Format_RGBA8888)
            p.drawImage(0,0,image)
        else:
            p.setRenderHint(QPainter.Antialiasing)
            color='#ffb699' if error else '#658299'
            p.setPen(QPen(QColor(color),7,Qt.SolidLine,Qt.RoundCap))
            if error:
                p.drawLine(66,24,66,47)
                p.drawPoint(66,64)
            else:
                for x in (48,66,84):p.drawPoint(x,45)
    icon=QIcon(tile)
    icon.addPixmap(tile,QIcon.Selected)
    return icon


class FolderThumbs(QObject):
    LIMIT=96
    DELAY=160
    TIMEOUT=8000

    def __init__(self,table,check):
        super().__init__(table)
        self.table=table
        self.rows=table.model()
        self.check=check
        self.process=None
        self.pending=None
        self.closed=False
        self.cache=OrderedDict()
        self.empty=_icon()
        self.broken=_icon(error=True)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.fetch)
        self.timeout=QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.expire)
        table.setIconSize(QSize(44,30))
        table.verticalHeader().setDefaultSectionSize(38)
        table.verticalScrollBar().valueChanged.connect(self.schedule)
        self.rows.modelReset.connect(self.schedule)
        table.viewport().installEventFilter(self)

    def icon(self,i):
        if i not in self.cache:return self.empty
        self.cache.move_to_end(i)
        return self.cache[i] or self.broken

    def eventFilter(self,obj,event):
        if event.type() in (QEvent.Show,QEvent.Hide,QEvent.Resize):
            self.schedule()
        return False

    def visible(self):
        """Stable source index -> current visible table row after filtering."""
        if self.closed or not self.table.viewport().isVisible() or not self.table.isEnabled():return {}
        top=self.table.rowAt(0)
        if top<0:return {}
        bottom=self.table.rowAt(self.table.viewport().height()-1)
        end=len(self.rows.visible) if bottom<0 else bottom+1
        return {i:row for row,i in enumerate(self.rows.visible[top:min(top+self.LIMIT,end)],top)}

    def schedule(self):
        if self.closed:return
        self.timer.start(self.DELAY)
        if self.process is not None and self.pending not in self.visible():
            # Its old table row can now refer to a completely different file.
            self.pending=None
            self.process.kill()

    def fetch(self):
        if self.closed or self.process is not None:return
        visible=self.visible()
        for i in visible:
            if i in self.cache:self.cache.move_to_end(i)
        pending=next((i for i in visible if i not in self.cache),None)
        if pending is None:return
        path=self.rows.paths[pending]
        try:self.check(path)
        except (OSError,ValueError):
            self.store(pending,None)
            self.timer.start(10)
            return
        self.pending=pending
        proc=QProcess(self)
        self.process=proc
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.finished.connect(self.finished)
        proc.errorOccurred.connect(self.error)
        self.timeout.start(self.TIMEOUT)
        scale=f'scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:reset_sar=1:flags=bilinear'
        pad=f'pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=0x192634'
        proc.start(media.FFMPEG,['-nostdin','-hide_banner','-loglevel','error','-threads','1',
                   '-filter_threads','1',*media.source(path),'-frames:v','1','-vf',f'{scale},format=rgba,{pad}',
                   '-threads:v','1','-pix_fmt','rgba','-f','rawvideo','pipe:1'])

    def store(self,i,icon):
        row=self.visible().get(i)
        if row is None:return
        self.cache[i]=icon
        while len(self.cache)>self.LIMIT:self.cache.popitem(last=False)
        index=self.rows.index(row,1)
        self.rows.dataChanged.emit(index,index,[Qt.DecorationRole,Qt.ToolTipRole])

    def error(self,code):
        if code==QProcess.FailedToStart:self.finish(self.sender(),False)

    def expire(self):
        if self.process is not None:self.process.kill()

    def finished(self,code,status):
        self.finish(self.sender(),code==0 and status==QProcess.NormalExit)

    def finish(self,proc,success):
        if proc!=self.process:return
        self.timeout.stop()
        i,self.pending=self.pending,None
        self.process=None
        data=bytes(proc.readAllStandardOutput()) if success else b''
        proc.deleteLater()
        if i is not None:
            self.store(i,_icon(data) if len(data)==WIDTH*HEIGHT*4 else None)
        if not self.closed and not self.timer.isActive():self.timer.start(10)

    def stop(self):
        self.closed=True
        self.timer.stop()
        self.timeout.stop()
        proc,self.process=self.process,None
        self.pending=None
        if proc is not None:
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(1500)
            proc.deleteLater()
        self.cache.clear()
