"""Render the editor selection once. Compose each reading over that same private original."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import tempfile
from time import monotonic
from PySide6.QtCore import QBuffer, QIODevice, QObject, QProcess, QSaveFile, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QPainter

import capacity
import media
import overlay


def read_layout(path):
    try:
        if path.stat().st_size<=65536:
            return overlay.Layer.from_dict(json.loads(path.read_text('utf8')))
    except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):
        pass
    return overlay.defaults()


def write_layout(path,layer):
    data=json.dumps(layer.to_dict(),ensure_ascii=False,indent=2).encode('utf8')
    path.parent.mkdir(parents=True,exist_ok=True)
    target=QSaveFile(str(path))
    if (not target.open(QIODevice.WriteOnly) or target.write(data)!=len(data)
            or not target.commit()):
        raise OSError('無法儲存疊圖配置。')


@dataclass(frozen=True)
class Selection:
    clip:media.Clip
    view:media.View | None
    digest:bytes | None
    rate:int | None
    title:str
    frames:int=0

    @classmethod
    def from_window(cls,window):
        if window.review:
            title='試播成品' if len(window.items)==1 else f'試播成品 · {len(window.items)} 項輪播'
            return cls(window.review,None,window.review_digest,window.output_rate,title,
                       window.review_bounds[-1] if window.review.motion else 1)
        if window.items:
            item=window.snapshots()[window.current]
            return cls(item.clip,item.view,None,window.output_rate,item.clip.path.name)
        return None


@dataclass(frozen=True)
class Background:
    folder:tempfile.TemporaryDirectory
    clip:media.Clip
    first:QImage
    rate:int | None
    frames:int
    digest:bytes=b''

    @property
    def duration(self):
        return self.frames/24 if self.clip.motion else 0


def prepare(selection,progress,cancelled):
    """Separate the background lifetime from editor caches and user files."""
    folder=tempfile.TemporaryDirectory(prefix='LumaLayer-')
    base=Path(folder.name)
    try:
        clip=selection.clip
        counts=[]
        if selection.view is None:
            path=base/('preview.mp4' if clip.motion else 'preview.png')
            h=hashlib.sha256()
            with clip.path.open('rb') as src,path.open('xb') as dest:
                while data:=src.read(1024*1024):
                    if cancelled():raise media.Cancelled()
                    if dest.tell()+len(data)>capacity.LIMIT:raise ValueError('試播成品超過 100 MiB。')
                    dest.write(data)
                    h.update(data)
            if h.digest()!=selection.digest:
                raise ValueError('試播成品內容已變更，請重新試播。')
        else:
            path=media.render(clip,selection.view,base,progress,cancelled,
                              rate=selection.rate,on_frames=counts.append)
            if clip.key and media.file_key(clip.path)!=clip.key:
                raise ValueError('背景檔案已變更，請重新載入素材。')
        if cancelled():raise media.Cancelled()
        ready=media.load(path)
        if (ready.width,ready.height)!=(480,480) or ready.motion!=clip.motion:
            raise ValueError('無法取得 480 × 480 素材。')
        image=QImage.fromData(ready.first,'PNG')
        if image.isNull():raise ValueError('無法讀取背景畫面。')
        frames=counts[0] if counts else selection.frames
        if frames<1:raise ValueError('無法確認素材影格數，請重新試播。')
        digest=selection.digest
        if digest is None:
            with path.open('rb') as src:
                digest=hashlib.file_digest(src,'sha256').digest()
        return Background(folder,ready,image,selection.rate,frames,digest)
    except BaseException:
        folder.cleanup()
        raise


def _background_rect(scale,bx,by):
    """Use identical even-pixel origins for stills and 4:2:0 video."""
    side=overlay.background_side(scale)
    edge=(480-side)//2
    if any(type(n) is not int or n%2 or abs(n)>edge for n in (bx,by)):
        raise ValueError('背景位移須為偶數像素，且不得超出畫布。')
    return edge+bx,edge+by,side


def compose_image(background,layer_image,*,scale=100,bx=0,by=0):
    x,y,side=_background_rect(scale,bx,by)
    if side==480:
        image=background.copy()
    else:
        image=QImage(480,480,QImage.Format_ARGB32_Premultiplied)
        image.fill(0xff000000)
    with QPainter(image) as painter:
        if side!=480:
            scaled=background.scaled(side,side,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
            painter.drawImage(x,y,scaled)
        painter.drawImage(0,0,layer_image)
    return image


def png(image):
    buffer=QBuffer()
    if not buffer.open(QIODevice.WriteOnly) or not image.save(buffer,'PNG'):
        raise ValueError('硬體圖卡編碼失敗。')
    return bytes(buffer.data())


def compose(background,layer_image,offset,progress,cancelled,*,scale=100,bx=0,by=0):
    if cancelled():raise media.Cancelled()
    if not background.clip.motion:
        return png(compose_image(background.first,layer_image,scale=scale,bx=bx,by=by))
    x,y,side=_background_rect(scale,bx,by)
    start=monotonic()
    def check():
        if monotonic()-start>25:
            raise ValueError('本次疊圖轉檔超過 25 秒，請縮短片段後再試。')
        return cancelled()
    with tempfile.TemporaryDirectory(prefix='LumaBlend-') as tmp:
        layer=Path(tmp)/'layer.png'
        if not layer_image.save(str(layer),'PNG'):
            raise ValueError('無法建立透明數值圖層。')
        dest=Path(tmp)/'overlay.mp4'
        maximum=background.rate or capacity.NORMAL
        offset%=background.frames
        loop=['-stream_loop','1'] if offset else []
        timeline=(f'trim=start_frame={offset}:end_frame={offset+background.frames},'
                  'settb=1/24000,setpts=N*1000')
        # Resize only the background. Even padding keeps 4:2:0 chroma aligned
        # while the transparent sensor layer retains its 480 px coordinates.
        if side!=480:
            timeline+=f',scale={side}:{side}:flags=area,pad=480:480:{x}:{y}:black'
        # A single transparent frame is repeated for the life of the prepared video.
        # Neither input nor its path is interpolated into the filter expression.
        args=[media.FFMPEG,*media.BASE,'-loglevel','error','-progress','pipe:1',
              '-protocol_whitelist','file,pipe',*loop,'-i',str(background.clip.path),
              '-protocol_whitelist','file,pipe','-i',str(layer),'-filter_complex_threads','2',
              '-filter_complex',f'[0:v:0]{timeline}[base];[base][1:v:0]overlay=0:0:eof_action=repeat:format=yuv420[v]',
              '-map','[v]','-map_metadata','-1','-an','-sn','-dn','-c:v','libx264',
              '-profile:v','baseline','-pix_fmt','yuv420p','-preset','veryfast','-crf','18',
              '-threads','2','-maxrate',f'{maximum}k','-bufsize',f'{maximum*capacity.BUFFER_SECONDS}k',
              '-g','48','-movflags','+faststart','-y',str(dest)]
        counts=[]
        media.encode(args,dest,background.duration,progress,check,on_frames=counts.append)
        if counts!=[background.frames]:raise ValueError('動態疊圖影格數不符，已保留原畫面。')
        if check():raise media.Cancelled()
        return dest.read_bytes()


class Worker(QThread):
    progress=Signal(str)

    def __init__(self,fn,*args,token=None,**kwargs):
        super().__init__()
        self.fn=fn
        self.args=args
        self.kwargs=kwargs
        self.token=token
        self.output=None
        self.error=''

    def cancelled(self):
        return self.isInterruptionRequested() or (self.token is not None and self.token.is_set())

    def run(self):
        try:
            self.output=self.fn(*self.args,self.progress.emit,self.cancelled,**self.kwargs)
        except (ValueError,RuntimeError) as exc:
            self.error=str(exc)
        except Exception:
            self.error='素材無法處理，請確認原檔、空間或縮短片段後再試。'


class Preview(QObject):
    """One private 15 fps preview decoder while the overlay page is visible."""
    frame=Signal(QImage)
    failed=Signal(str)
    frame_bytes=480*480*4

    def __init__(self,parent):
        super().__init__(parent)
        self.replay=QTimer(self)
        self.replay.setSingleShot(True)
        self.replay.timeout.connect(self.start)
        self.process=None
        self.current=None

    def display(self,background):
        if background is self.current:return
        self.stop()
        self.current=background
        if background:
            self.frame.emit(background.first)
            if background.clip.motion:self.start()

    def start(self):
        if not self.current or self.process:return
        self.buffer=bytearray()
        self.decoded=False
        p=self.process=QProcess(self)
        p.setStandardErrorFile(QProcess.nullDevice())
        p.readyReadStandardOutput.connect(self.read)
        p.finished.connect(self.finished)
        p.errorOccurred.connect(self.error)
        p.start(media.FFMPEG,self.current.clip.preview())

    def read(self):
        if self.sender()!=self.process or not self.process:return
        self.buffer.extend(self.process.readAllStandardOutput().data())
        count=len(self.buffer)//self.frame_bytes
        if count:
            end=count*self.frame_bytes
            data=bytes(self.buffer[end-self.frame_bytes:end])
            del self.buffer[:end]
            self.decoded=True
            self.frame.emit(QImage(data,480,480,QImage.Format_RGBA8888).copy())

    def finished(self,code,*_):
        if self.sender()!=self.process or not self.process:return
        self.read()
        self.process.deleteLater()
        self.process=None
        if code or not self.decoded:
            self.failed.emit('無法解碼動態背景，請重新選擇素材。')
        else:self.replay.start(20)

    def error(self,kind):
        if self.sender()==self.process and kind==QProcess.FailedToStart:
            self.stop()
            self.failed.emit('背景預覽無法啟動。')

    def stop(self):
        self.replay.stop()
        p,self.process=self.process,None
        if p:
            p.blockSignals(True)
            p.kill()
            p.waitForFinished(2000)
            p.deleteLater()
        self.current=None
