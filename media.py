from dataclasses import dataclass
import math
from pathlib import Path
import re
import subprocess
import sys
import struct
import time
import hashlib
import threading
import capacity

if getattr(sys, "frozen", False):
    FFMPEG = str(Path(sys._MEIPASS) / 'ffmpeg.exe')
else:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

MOVIES = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v'}
PICTURES = {'.jpg', '.png', '.jpeg', '.bmp', '.webp'}
ACCEPT = MOVIES | PICTURES | {'.gif'}
ZOOM_MIN, ZOOM_MAX = 25, 300
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
BASE = ['-nostdin', '-hide_banner', '-threads', '3', '-filter_threads', '2']


def source(path, start=0, length=0):
    # GIF timestamps are centiseconds. Rounding up would select the following frame.
    if start and Path(path).suffix.lower()=='.gif':
        start=math.floor(start*100+1e-7)/100
    seek = ['-ss', f'{start:.6f}'] if start else []
    limit = ['-t', f'{length:.3f}'] if length else []
    return ['-protocol_whitelist', 'file,pipe', *seek, '-i', str(path), *limit, '-map', '0:V:0',
            '-an', '-sn', '-dn', '-map_metadata', '-1']


@dataclass(frozen=True)
class Clip:
    path: Path
    width: int
    height: int
    motion: bool
    duration: float
    first: bytes
    key: str = ''
    start: float = 0
    end: float = 0
    checksum: str = ''

    @property
    def seconds(self):
        return (self.end or self.duration) - self.start

    def inputs(self):
        if not self.motion or not self.duration:
            return source(self.path)
        if not 0 <= self.start < (self.end or self.duration) <= self.duration:
            raise ValueError('播放範圍超出素材長度。')
        return source(self.path,self.start,self.seconds if self.end and self.end<self.duration else 0)

    def preview(self, still=False, position=None):
        """Decode the image visible at position without changing the saved selection."""
        start=self.start if position is None else position
        if not self.duration:start=0
        stop=self.end or self.duration
        # Preserve the packet preceding a non-frame-aligned seek. The fps filter discards
        # the preroll at time zero. A short cloned tail makes the endpoint seekable too.
        inputs=source(self.path,start,stop-start if not still and stop>start else 0)
        retain=['-noaccurate_seek'] if start else []
        # Pace output frames, not input packets. The latter can burst half a
        # second at startup and skip the first few shots of a short loop.
        pace='' if still else ',setpts=PTS-STARTPTS,realtime'
        frames=['-frames:v','1'] if still else []
        tail='tpad=stop_mode=clone:stop_duration=0.15,' if still else ''
        return [*BASE, '-loglevel', 'error', *retain, *inputs, *frames,
                '-vf', tail+f'fps=15:start_time=0:round=up,scale={self.width}:{self.height}:flags=bilinear'+pace,
                '-threads:v','1','-pix_fmt', 'rgba', '-f', 'rawvideo', 'pipe:1']


def file_key(path,original=None):
    stat=path.stat()
    key=f'{str(original or path).casefold()}|{stat.st_size}|{stat.st_mtime_ns}'
    return hashlib.sha256(key.encode('utf8')).hexdigest()


def load(path):
    path = Path(path).resolve()
    if path.suffix.lower() not in ACCEPT or not path.is_file():
        raise ValueError("請選擇本機的圖片、GIF 或影片。")
    proc = subprocess.run([FFMPEG, *BASE, *source(path), '-frames:v', '1', '-vf',
                           "scale=w='min(iw,960)':h='min(ih,960)':force_original_aspect_ratio=decrease:reset_sar=1",
                           '-pix_fmt', 'rgba', '-vcodec', 'png', '-f', 'image2pipe', 'pipe:1'],
                          capture_output=True, timeout=20, creationflags=FLAGS)
    if proc.returncode or not proc.stdout.startswith(b'\x89PNG') or len(proc.stdout) < 24:
        raise ValueError("讀不到畫面，請確認檔案完整，或改用 PNG、GIF、MP4。")
    w,h = struct.unpack('>II', proc.stdout[16:24])
    if min(w,h) < 2 or max(w,h)/min(w,h) > 12:
        raise ValueError("長寬比超出支援範圍（最大 12:1）。")
    match = re.search(rb'Duration: (\d+):(\d+):([\d.]+)', proc.stderr)
    secs = int(match[1])*3600 + int(match[2])*60 + float(match[3]) if match else 0
    motion = path.suffix.lower() in MOVIES or (path.suffix.lower()=='.gif' and secs > 0)
    return Clip(path,w,h,motion,secs,proc.stdout,file_key(path))


@dataclass
class View:
    zoom: int = 100
    angle: int = 0
    x: float = 0
    y: float = 0
    fit: bool = False

    def rect(self, clip):
        w,h = clip.width,clip.height
        if self.angle % 180:
            w,h = h,w
        factor = (478 / math.hypot(w,h) if self.fit else 480 / min(w,h))*self.zoom/100
        w,h = max(1,round(w*factor)), max(1,round(h*factor))
        self.x = min(abs(w-480)/2,max(-abs(w-480)/2,self.x))
        self.y = min(abs(h-480)/2,max(-abs(h-480)/2,self.y))
        return round((480-w)/2+self.x),round((480-h)/2+self.y),w,h

    def filters(self, clip):
        x,y,w,h = self.rect(clip)
        filters = ['fps=24:start_time=0:round=up'] if clip.motion else []
        if self.angle:
            filters.append({90:'transpose=clock',180:'hflip,vflip',270:'transpose=cclock'}[self.angle])
        if clip.path.suffix.lower() in {'.gif','.png','.webp','.mov','.avi','.webm'}:
            filters += ['format=gbrap','premultiply=inplace=1']
        filters += [f'scale={w}:{h}:flags=lanczos', 'format=rgb24',
                    f'crop={min(w,480)}:{min(h,480)}:{max(0,-x)}:{max(0,-y)}',
                    f'pad=480:480:{max(0,x)}:{max(0,y)}:black', 'setsar=1']
        return ','.join(filters)


class Cancelled(RuntimeError):
    def __init__(self):
        super().__init__('已取消轉檔，未切換畫面。')


def render(clip, view, directory, progress=lambda msg: None, cancelled=lambda:False,
           *, segment=None, hold=5, rate=None, on_frames=None):
    if cancelled():raise Cancelled()
    if clip.key and (not clip.path.is_file() or file_key(clip.path)!=clip.key):
        raise ValueError('素材已移動或變更，請使用「清單 → 修復素材連結」。')
    movie=clip.motion or segment is not None
    out = Path(directory) / (f'part{segment:03d}.mp4' if segment is not None else
                              ('frame.mp4' if clip.motion else 'frame.png'))
    filters=view.filters(clip)
    maximum=rate or capacity.NORMAL
    # Under a tight VBV budget x264 frame threading can vary the output on every run.
    # Stable bytes also let the panel recognize an existing copy without uploading it again.
    opts = ['-c:v','libx264','-profile:v','baseline','-pix_fmt','yuv420p','-preset','veryfast',
            '-crf','23' if rate else '19','-maxrate',f'{maximum}k',
            '-bufsize',f'{maximum*capacity.BUFFER_SECONDS}k','-g','48','-movflags','+faststart',
            '-threads','1' if rate else '3'] if movie else ['-frames:v','1']
    if segment is not None:
        opts+=['-video_track_timescale','24000']
        if not clip.motion:
            filters+=f',trim=end_frame=1,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={hold+1},fps=24'
            opts+=['-frames:v',str(hold*24)]
        # Concatenation uses a single MP4 track. Ensure every segment has identical color metadata.
        filters+=(',scale=480:480:in_range=full:out_range=tv:out_color_matrix=bt601,format=yuv420p,'
                  'setparams=range=limited:color_primaries=smpte170m:color_trc=smpte170m:colorspace=smpte170m')
    inputs=clip.inputs()
    if clip.motion and clip.seconds>0 and (clip.start or clip.end):
        # A seek between source frames can otherwise leave an initial PTS gap.
        inputs=(['-noaccurate_seek'] if clip.start else [])+source(clip.path,clip.start)
        opts+=['-frames:v',str(max(1,math.floor(clip.seconds*24+0.5)))]
    args = [FFMPEG,*BASE,'-loglevel','error','-progress','pipe:1',*inputs,
            '-vf',filters,*opts,'-y',str(out)]
    return encode(args,out,clip.seconds if clip.motion else hold,progress,cancelled,on_frames)


def encode(args,out,seconds,progress,cancelled,on_frames=None):
    with subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          creationflags=FLAGS) as child:
        start = time.monotonic()
        last=-1
        latest=[0]
        completed_frames=0
        def consume():
            nonlocal completed_frames
            frames=0
            for line in child.stdout:
                if line.startswith(b'out_time_us='):
                    digits=line.partition(b'=')[2].strip()
                    if digits.isdigit():latest[0]=int(digits)
                elif line.startswith(b'frame='):
                    digits=line.partition(b'=')[2].strip()
                    if digits.isdigit():frames=int(digits)
                elif line.strip()==b'progress=end':
                    # Only the final block describes every frame actually muxed.
                    completed_frames=frames
        reader=threading.Thread(target=consume,daemon=True)
        reader.start()
        try:
            while True:
                try:
                    child.wait(timeout=0.12)
                    break
                except subprocess.TimeoutExpired:
                    if cancelled():raise Cancelled()
                    if time.monotonic()-start > 300 or (out.exists() and out.stat().st_size>capacity.LIMIT):
                        raise RuntimeError("影片太長或超過 100 MiB，請試用「省空間」或縮短播放範圍。")
                    if seconds:
                        pct=min(99,int(latest[0]/10000/seconds))
                        if pct!=last:
                            progress(f"正在轉換影片　{pct}%")
                            last=pct
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            reader.join()
        if cancelled():raise Cancelled()
        if child.wait() or not out.exists() or not out.stat().st_size:
            raise ValueError("轉換失敗，請確認檔案可正常播放，並且磁碟有空間。")
    if out.stat().st_size>capacity.LIMIT:
        raise RuntimeError("轉檔超過 100 MiB，請試用「省空間」或縮短播放範圍。")
    if on_frames is not None:
        if not completed_frames:raise ValueError('無法確認成品影格數，請重新轉檔。')
        on_frames(completed_frames)
    return out
