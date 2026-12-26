"""Local, circular playlist thumbnails. Call on the GUI thread with a decoded frame."""
from collections import OrderedDict
from dataclasses import replace
from PySide6.QtCore import QObject, QProcess, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from framing import paint_frame
import media

__all__=['thumb_icon','Filmstrip']


def thumb_icon(clip,view,frame) -> QIcon:
    # A 480 px intermediate preserves the exact crop edges and avoids bilinear aliasing
    # when a detailed source is reduced to a small playlist icon.
    panel=QImage(480,480,QImage.Format_RGB32)
    panel.fill(Qt.black)
    with QPainter(panel) as p:
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        p.translate(240,240)
        paint_frame(p,clip,replace(view),frame,240)
    size=114  # 38 logical pixels at up to 3x density
    reduced=panel.scaled(size,size,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
    tile=QPixmap(size,size)
    tile.fill(Qt.transparent)
    ring=QPainterPath()
    ring.addEllipse(QRectF(0.5,0.5,size-1,size-1))
    with QPainter(tile) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setClipPath(ring)
        p.drawImage(0,0,reduced)
        p.setClipping(False)
        p.setPen(QPen(QColor('#7595a3'),1))
        p.drawPath(ring)
    return QIcon(tile)


class Filmstrip(QObject):
    """Keep bounded source and icon caches. Only decode missing in-points."""
    SIDE=320
    LIMIT=48

    def __init__(self,window):
        super().__init__(window)
        self.window=window
        self.frames=OrderedDict()
        self.icons=OrderedDict()
        self.pending=None
        self.process=None
        self.failed=set()
        self.queue=QTimer(self)
        self.queue.setSingleShot(True)
        self.queue.timeout.connect(self.fetch)
        self.timeout=QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.expired)

    @staticmethod
    def key(clip):
        return (clip.key,clip.checksum,round(clip.start*1_000_000))

    def put(self,key,image):
        if max(image.width(),image.height())>self.SIDE:
            image=image.scaled(self.SIDE,self.SIDE,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        self.frames[key]=image
        self.frames.move_to_end(key)
        while len(self.frames)>self.LIMIT:self.frames.popitem(last=False)

    def icon(self,item):
        c=item.clip
        key=self.key(c)
        if key not in self.frames:
            # Reuse the file's poster until the selected in-point has been decoded.
            key=(c.key,c.checksum,0)
            if key not in self.frames:self.put(key,QImage.fromData(c.first))
        self.frames.move_to_end(key)
        frame=self.frames[key]
        # A decoded in-point can replace the temporary poster without an edit.
        # Use the actual pixels and integer paint geometry; rect clamps its view.
        crop=(frame.cacheKey(),item.view.angle,replace(item.view).rect(c))
        if crop not in self.icons:
            self.icons[crop]=thumb_icon(c,item.view,frame)
            if len(self.icons)>self.LIMIT:self.icons.popitem(last=False)
        self.icons.move_to_end(crop)
        return QIcon(self.icons[crop])

    def refresh(self,index):
        w=self.window
        row=w.track.item(index)
        if row is not None and 0<=index<len(w.items):
            row.setIcon(self.icon(w.items[index]))

    def accept(self,clip,image):
        key=self.key(clip)
        if not clip.start or key in self.frames:return
        self.put(key,image)
        for i,item in enumerate(self.window.items):
            if self.key(item.clip)==key:self.refresh(i)

    def active(self):
        w=self.window
        return (len(w.items)>1 and not w.busy and not w.review and not w.converting
                and w.isVisible() and not w.isMinimized())

    def schedule(self):
        if not self.active():
            self.stop()
            return
        if not self.process:self.queue.start(150)

    def fetch(self):
        if not self.active() or self.process:return
        clips={self.key(i.clip):i.clip for i in self.window.items if i.clip.start}
        self.failed.intersection_update(clips)
        key=next((k for k in clips if k not in self.frames and k not in self.failed),None)
        if key is None:return
        clip=clips[key]
        scale=min(1,self.SIDE/max(clip.width,clip.height))
        self.pending=replace(clip,width=max(1,round(clip.width*scale)),
                             height=max(1,round(clip.height*scale)))
        proc=QProcess(self)
        self.process=proc
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.finished.connect(self.finished)
        proc.errorOccurred.connect(self.error)
        self.timeout.start(12000)
        proc.start(media.FFMPEG,self.pending.preview(True))

    def error(self,code):
        if code==QProcess.FailedToStart and self.sender()==self.process:self.expired()

    def expired(self):
        if self.pending:self.failed.add(self.key(self.pending))
        self.stop()
        self.schedule()

    def finished(self,code,status):
        proc=self.sender()
        if proc!=self.process:return
        self.timeout.stop()
        c,self.pending=self.pending,None
        data=bytes(proc.readAllStandardOutput())
        self.process=None
        proc.deleteLater()
        if code==0 and len(data)==c.width*c.height*4:
            self.accept(c,QImage(data,c.width,c.height,QImage.Format_RGBA8888).copy())
        else:self.failed.add(self.key(c))
        if self.active():self.queue.start(10)

    def stop(self):
        self.queue.stop()
        self.timeout.stop()
        proc,self.process=self.process,None
        self.pending=None
        if proc:
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(2000)
            proc.deleteLater()
