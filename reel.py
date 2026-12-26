"""Edit and encode a sequence as one local, silent 480x480 loop."""
from dataclasses import dataclass, replace, asdict
import hashlib
import json
from pathlib import Path
import tempfile
import editor
import media

import sources
from sources import MAX_ITEMS, Sequence, read_list

from capacity import LIMIT


@dataclass
class Item:
    clip: media.Clip
    view: media.View
    hold: int=5

    @property
    def seconds(self):
        return self.clip.seconds if self.clip.motion else self.hold

    def snapshot(self):
        return Item(self.clip,replace(self.view),self.hold)

    def description(self):
        c=self.clip
        return dict(key=c.key,edit=[asdict(self.view),c.start,c.end],hold=self.hold)


def save(path,items,current=0):
    # Keep automatic drafts inexpensive. Manual exports verify full content in a worker.
    sources.atomic_write(path,sources.document(items,current))


def load(paths,progress,cancelled):
    request = paths if isinstance(paths,sources.Request) else None
    if request is None and len(paths)==1:
        candidate=Path(paths[0])
        if candidate.is_dir() and (candidate/sources.LIST_NAME).is_file():
            candidate=candidate/sources.LIST_NAME
        if candidate.suffix.lower()=='.luma':
            request=sources.Request(read_list(candidate))
    if request:
        rows=request.rows
        located=sources.resolve(request,progress,cancelled)
    else:
        rows=[{'path':p} for p in paths]
    if not 1<=len(rows)<=MAX_ITEMS:raise ValueError(f'每份輪播清單最多 {MAX_ITEMS} 項。')
    items=Sequence()
    if request:items.selected=rows.selected
    loaded={}
    for index,row in enumerate(rows):
        sources.check_cancelled(cancelled)
        src=located[index][0] if request else Path(row['path'])
        n=index+1
        progress(f'正在準備第 {n} / {len(rows)} 項　{src.name[:32]}')
        try:
            if src not in loaded:loaded[src]=media.load(src)
            clip=loaded[src]
        except (ValueError,OSError) as exc:
            raise ValueError(f'第 {n} 項「{src.name[:36]}」無法讀取，原本的清單已保留。') from exc
        if request:
            _,key,checksum=located[index]
            if clip.key!=key:
                raise ValueError(f'第 {n} 項讀取時已改變，請重試。')
            if index in request.choices or src!=Path(row['path']):
                items.moved+=1
            clip,view,ok=editor.decode(replace(clip,checksum=checksum),row['edit'])
            if not ok:
                raise ValueError(f'第 {n} 項構圖或片段範圍不符，請選擇能涵蓋原片段的素材。')
        else:clip,view,_=editor.recall(clip)
        items.append(Item(clip,view,row.get('hold',5)))
    sources.check_cancelled(cancelled)
    return items


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').digest()


class Cache:
    """Reuse validated clips during this session. Only keep parts for the current list."""
    def __init__(self):
        self.temp=tempfile.TemporaryDirectory(prefix='LumaReel-')
        self.root=Path(self.temp.name)
        self.out=self.root/'loop.mp4'
        self.key=None
        self.check=None
        self.parts={}
        self._part_counts={}
        self._loop_counts=()
        self._single_counts=()
        # One measured 24 fps count per entry in the prepared output. A lone PNG has none.
        self.frame_counts=()
        self.stats={}
        self.single_key=None
        self.single_out=None
        self.single_check=None

    def close(self):
        self.temp.cleanup()

    def prepare(self,items,progress,cancelled,rate=None,review_digest=None):
        self.stats={'rendered':0,'reused':0,'full':False}
        self.frame_counts=()
        if not 1<=len(items)<=MAX_ITEMS:raise ValueError('請選擇 1 至 24 項素材。')
        verified={}
        for idx,item in enumerate(items,1):
            c=item.clip
            if not c.path.is_file() or media.file_key(c.path)!=c.key:
                raise ValueError(f'第 {idx} 項已移動或變更，請使用「清單 → 修復素材連結」。')
            if c.checksum:
                if c.key not in verified:
                    progress(f'正在核對第 {idx} 項原檔…')
                    verified[c.key]=sources.fingerprint(c.path,cancelled)
                if c.checksum!=verified[c.key]:
                    raise ValueError(f'第 {idx} 項內容已改變，請使用「清單 → 修復素材連結」。')
        if cancelled():raise media.Cancelled()
        key=[]
        for it in items:
            it.view.rect(it.clip)
            desc=it.description()
            if it.clip.motion or len(items)==1:desc.pop('hold')
            if rate:desc['rate']=rate
            if it.clip.checksum:desc['checksum']=it.clip.checksum
            key.append(hashlib.sha256(json.dumps(desc,sort_keys=True).encode('utf8')).hexdigest())
        if review_digest is not None:
            old_key,path,checksum=((self.single_key,self.single_out,self.single_check) if len(items)==1
                                   else (self.key,self.out,self.check))
            if (old_key!=key or review_digest!=checksum or not path.is_file()
                    or digest(path)!=review_digest):
                raise ValueError('試看成品已變動，請返回編輯並重新試看。未切換面板。')
            if cancelled():raise media.Cancelled()
            self.stats.update(full=True,reused=len(items))
            self.frame_counts=self._single_counts if len(items)==1 else self._loop_counts
            return path
        if len(items)==1:
            if (self.single_key==key and self.single_out.is_file()
                    and digest(self.single_out)==self.single_check):
                self.stats.update(full=True,reused=1)
                progress('沿用已試看的成品…')
                self.frame_counts=self._single_counts
                return self.single_out
            it=items[0]
            counts=[]
            with tempfile.TemporaryDirectory(dir=self.root) as folder:
                out=media.render(it.clip,it.view,folder,progress,cancelled,rate=rate,
                                 on_frames=counts.append if it.clip.motion else None)
                if cancelled():raise media.Cancelled()
                if media.file_key(it.clip.path)!=it.clip.key:
                    raise ValueError('素材已變更，請使用「清單 → 修復素材連結」。')
                if self.single_out:self.single_out.unlink(missing_ok=True)
                self.single_out=out.replace(self.root/out.name)
            self.single_check=digest(self.single_out)
            self.single_key=key
            self.frame_counts=self._single_counts=tuple(counts)
            self.stats['rendered']=1
            return self.single_out
        if self.key==key and self.out.is_file() and digest(self.out)==self.check:
            self.stats.update(full=True,reused=len(items))
            progress('沿用已轉好的輪播影片…')
            self.frame_counts=self._loop_counts
            return self.out
        self.key=None
        self.out.unlink(missing_ok=True)
        for old in set(self.parts)-set(key):
            (self.root/(old+'.mp4')).unlink(missing_ok=True)
            del self.parts[old]
            self._part_counts.pop(old,None)
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            parts=[]
            counts=[]
            total=0
            for n,item in enumerate(items,1):
                if cancelled():raise media.Cancelled()
                token=key[n-1]
                part=self.root/(token+'.mp4')
                if (token in self.parts and token in self._part_counts
                        and part.is_file() and digest(part)==self.parts[token]):
                    counts.append(self._part_counts[token])
                    self.stats['reused']+=1
                    progress(f'沿用第 {n} / {len(items)} 項')
                else:
                    prefix=f'正在轉換第 {n} / {len(items)} 項'
                    progress(prefix)
                    def update(text):progress(prefix+'　'+text.split()[-1])
                    fresh=media.render(item.clip,item.view,folder,update,cancelled,segment=n,hold=item.hold,
                                       rate=rate,on_frames=counts.append)
                    if media.file_key(item.clip.path)!=item.clip.key:
                        raise ValueError(f'第 {n} 項已變更，請重新加入。')
                    if total+fresh.stat().st_size>LIMIT:
                        raise ValueError('輪播超過 100 MiB，請減少項目或縮短片段。')
                    fresh.replace(part)
                    self.parts[token]=digest(part)
                    self._part_counts[token]=counts[-1]
                    self.stats['rendered']+=1
                total+=part.stat().st_size
                if total>LIMIT:raise ValueError('輪播超過 100 MiB，請減少項目或縮短片段。')
                parts.append(part)
            if cancelled():raise media.Cancelled()
            progress(f"正在合併輪播影片，沿用 {self.stats['reused']} 項…")
            manifest=self.root/'segments.txt'
            manifest.write_text(''.join(f'file {p.name}\n' for p in parts),encoding='ascii')
            output=Path(folder)/'loop.mp4'
            args=[media.FFMPEG,*media.BASE,'-loglevel','error','-progress','pipe:1',
                  '-f','concat','-safe','1','-i',str(manifest),'-map','0:v:0','-c:v','copy',
                  '-an','-movflags','+faststart','-y',str(output)]
            merged=[]
            media.encode(args,output,sum(counts)/24,progress,cancelled,on_frames=merged.append)
            if cancelled():raise media.Cancelled()
            if merged!=[sum(counts)]:
                raise ValueError('合併後的影格數與片段不符，請重新試播。')
            output.replace(self.out)
        self.check=digest(self.out)
        self.key=key
        self.frame_counts=self._loop_counts=tuple(counts)
        return self.out
