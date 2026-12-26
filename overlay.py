"""A transparent 480 px sensor layer and its editor. No device or file access."""
from dataclasses import asdict,dataclass,replace
from functools import lru_cache
import math
import re

from PySide6.QtCore import QEvent,QPointF,QRectF,Qt,Signal
from PySide6.QtGui import QColor,QFont,QFontMetricsF,QImage,QPainter,QPainterPath,QPen,QTransform
from PySide6.QtWidgets import QSizePolicy,QWidget

from gauge import DASH,_font,_stamp


KEYS=('cpu','cpu_temp','ram','gpu','gpu_temp','power','vram','time')
LABELS=dict(zip(KEYS,('CPU 使用率','CPU 溫度','記憶體使用率','GPU 使用率','GPU 溫度',
                       'GPU 功耗','顯存使用率','取樣時間')))
_NAMES={'cpu':'CPU','cpu_temp':'CPU','ram':'RAM','gpu':'GPU','gpu_temp':'GPU',
        'power':'GPU','vram':'VRAM'}
_UNITS={'cpu_temp':'°C','gpu_temp':'°C','power':'W'}
_DECIMAL=('cpu','cpu_temp')
_FIELDS={'key','enabled','x','y','size','color','bg'}
_SAFE=226


def background_side(percent:int)->int:
    if type(percent) is not int or not 25<=percent<=100:
        raise ValueError('背景比例必須在 25% 至 100% 之間。')
    # Even offsets keep the preview and subsampled video centred identically.
    return 4*round(120*percent/100)


def _extent(key,size):
    # Fixed cells reserve room for three digits, four watts digits, or HH:mm:ss.
    return (5.5 if key=='power' else 5.2 if key=='time' else 5.0)*size,1.48*size


def _box(item):
    w,h=_extent(item.key,item.size)
    return QRectF(item.x-w/2,item.y-h/2,w,h)


def _inside(x,y,w,h):
    return (abs(x-240)+w/2)**2+(abs(y-240)+h/2)**2<=_SAFE**2


def _fit(item,x,y,size):
    w,h=_extent(item.key,size)
    if _inside(x,y,w,h):return x,y
    # Project the far corner onto the safe circle. Axis-only edits preserve
    # the other coordinate so repeated arrow presses never drift diagonally.
    hw,hh=w/2,h/2
    dx,dy=abs(x-240),abs(y-240)
    if item.size==size and x==item.x:
        dy=math.sqrt(_SAFE**2-(dx+hw)**2)-hh
    elif item.size==size and y==item.y:
        dx=math.sqrt(_SAFE**2-(dy+hh)**2)-hw
    else:
        factor=_SAFE/math.hypot(dx+hw,dy+hh)
        dx,dy=(dx+hw)*factor-hw,(dy+hh)*factor-hh
        if dx<0:dx,dy=0,math.sqrt(_SAFE**2-hw**2)-hh
        if dy<0:dx,dy=math.sqrt(_SAFE**2-hh**2)-hw,0
    return 240+int(dx)*(1 if x>=240 else -1),240+int(dy)*(1 if y>=240 else -1)


def _color(value):
    return type(value) is str and re.fullmatch(r'#[a-fA-F0-9]{6}',value) is not None


_BAD='監控圖層設定不完整或格式錯誤。'


@dataclass(frozen=True,slots=True)
class Item:
    key:str
    enabled:bool
    x:int
    y:int
    size:int
    color:str
    bg:str

    def __post_init__(self):
        if (type(self.key) is not str or self.key not in KEYS or type(self.enabled) is not bool
                or any(type(n) is not int for n in (self.x,self.y,self.size))
                or not (18<=self.size<=48 and 0<=self.x<=480 and 0<=self.y<=480)
                or not _inside(self.x,self.y,*_extent(self.key,self.size))
                or not _color(self.color) or not (_color(self.bg) or self.bg=='none')):
            raise ValueError(_BAD)


@dataclass(frozen=True,slots=True)
class Layer:
    items:tuple[Item,...]
    scale:int=100
    bx:int=0
    by:int=0

    def __post_init__(self):
        limit=(480-background_side(self.scale))//2
        if any(type(v) is not int or v%2 or abs(v)>limit for v in (self.bx,self.by)):
            raise ValueError(_BAD)
        if (type(self.items) is not tuple or len(self.items)!=len(KEYS) or
                any(type(item) is not Item or item.key!=key for key,item in zip(KEYS,self.items))):
            raise ValueError(_BAD)

    def get(self,key):
        return self.items[KEYS.index(key)]

    def pan(self,x,y,*,scale=None):
        scale=self.scale if scale is None else scale
        limit=(480-background_side(scale))//2
        def fit(n):return min(limit,max(-limit,round(n/2)*2))
        return replace(self,scale=scale,bx=fit(x),by=fit(y))

    def update(self,key,**changes):
        old=self.get(key)
        if not changes.keys()<=_FIELDS-{'key'}:raise ValueError(_BAD)
        x,y,size=(changes.get(k,getattr(old,k)) for k in ('x','y','size'))
        if any(type(n) is not int for n in (x,y,size)):raise ValueError(_BAD)
        size=min(48,max(18,size))
        x,y=_fit(old,max(-10000,min(10000,x)),max(-10000,min(10000,y)),size)
        changes.update(x=x,y=y,size=size)
        new=replace(old,**changes)
        return self if new==old else replace(self,items=tuple(new if i.key==key else i for i in self.items))

    def to_dict(self):
        doc={'version':1,'items':[asdict(i) for i in self.items]}
        if self.scale!=100:doc.update(version=2,scale=self.scale)
        if self.bx or self.by:doc.update(version=3,bx=self.bx,by=self.by)
        return doc

    @classmethod
    def from_dict(cls,obj):
        fields={1:{'version','items'},2:{'version','items','scale'},3:{'version','items','scale','bx','by'}}
        if (type(obj) is not dict or type(obj.get('version')) is not int
                or obj.keys()!=fields.get(obj['version'])
                or type(obj['items']) is not list or len(obj['items'])!=len(KEYS)):
            raise ValueError(_BAD)
        data={}
        for row in obj['items']:
            if type(row) is not dict or row.keys()!=_FIELDS:raise ValueError(_BAD)
            item=Item(**row)
            if item.key in data:raise ValueError(_BAD)
            data[item.key]=item
        return cls(tuple(data[k] for k in KEYS),obj.get('scale',100),obj.get('bx',0),obj.get('by',0))


def defaults():
    def field(key,x,y,color,on=True):
        return Item(key,on,x,y,30,color,'#08121e')
    return Layer((
        field('cpu',160,109,'#7ad9ff'),
        field('cpu_temp',160,368,'#7ad9ff'),
        field('ram',160,315,'#c8afff',False),
        field('gpu',320,109,'#78f3ca'),
        field('gpu_temp',320,368,'#78f3ca'),
        field('power',240,421,'#ffc78b',False),
        field('vram',320,315,'#ffd38a',False),
        field('time',240,56,'#ffffff'),
    ))


def _number(value,maximum=1e12):
    return value if type(value) in (int,float) and 0<=value<=maximum else None


def _readings(sample,index,*,live=False):
    cards=getattr(sample,'gpus',()) or ()
    card=cards[index] if 0<=index<len(cards) else None
    free=_number(getattr(sample,'available',None))
    memory=_number(getattr(sample,'total',None))
    used=_number(getattr(card,'used',None))
    vmem=_number(getattr(card,'total',None))
    stamp=getattr(sample,'stamp',None)
    values={
        'cpu':_number(getattr(sample,'cpu',None),100),
        'cpu_temp':_number(getattr(sample,'cpu_temp',None),999),
        'ram':max(0,100*(memory-free)/memory) if memory and free is not None else None,
        'gpu':_number(getattr(card,'util',None),100),
        'gpu_temp':_number(getattr(card,'temperature',None),999),
        'power':_number(getattr(card,'power',None),9999),
        'vram':min(100,100*used/vmem) if vmem and used is not None else None,
    }
    result={key:str(int(value+.5)) if value is not None else DASH for key,value in values.items()}
    if live:
        for key in _DECIMAL:
            if values[key] is not None:
                # Match the player's one-decimal field, including exact half steps.
                whole,tenth=divmod(int(values[key]*10+.5),10)
                result[key]=f'{whole}.{tenth}' if tenth else str(whole)
        if memory and free is not None:
            result['ram']=str(int(100*(1-free/memory)+.5)) if free<=memory else DASH
        if vmem and used is not None and used>vmem:result['vram']=DASH
    result['time']=_stamp(stamp) if type(stamp) is int and stamp>=0 else DASH
    return result


def missing(sample,index,layer):
    """A native clock uses device time and does not need a sensor field."""
    values=_readings(sample,index,live=True)
    return tuple(i.key for i in layer.items if i.enabled and i.key!='time' and values[i.key]==DASH)


@lru_cache(maxsize=384)
def _glyph(text,size):
    path=QPainterPath()
    path.addText(QPointF(),_font(size),text)
    return path


def _write(path,text,x,y,size,width):
    if text==DASH:
        path.addRoundedRect(QRectF(x-size*.34,y-size*.055,size*.68,size*.11),size*.05,size*.05)
        return
    source=_glyph(text,size)
    bounds=source.boundingRect()
    if bounds.isEmpty():return
    part=source.translated(-bounds.center())
    if bounds.width()>width:
        part=QTransform.fromScale(width/bounds.width(),1).map(part)
    path.addPath(part.translated(x,y))


def _badge(p,item,text):
    w,h=_extent(item.key,30)
    p.save()
    p.translate(item.x,item.y)
    p.scale(item.size/30,item.size/30)
    p.translate(-w/2,0)
    ink=QColor(item.color)
    bright=(ink.red()*3+ink.green()*6+ink.blue())>1200
    halo=QColor(0,0,0,225) if bright else QColor(255,255,255,235)
    outlined=item.bg=='none'
    if not outlined:
        bg=QColor(item.bg)
        outlined=abs(bg.lightness()-ink.lightness())<100
        bg.setAlpha(212)
        p.setBrush(bg)
        edge=QColor(ink)
        edge.setAlpha(86)
        p.setPen(QPen(edge,1.3))
        p.drawRoundedRect(QRectF(1,-h/2+1,w-2,h-2),13,13)
    letters=QPainterPath()
    letters.setFillRule(Qt.WindingFill)
    if item.key=='time':
        rim=QPainterPath()
        rim.addEllipse(QPointF(22,0),10.5,10.5)
        rim.addEllipse(QPointF(22,0),8,8)
        if outlined:p.strokePath(rim,QPen(halo,3))
        p.fillPath(rim,ink)
        if outlined:
            p.setPen(QPen(halo,5,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(QPointF(22,-5),QPointF(22,0))
            p.drawLine(QPointF(22,0),QPointF(26,2))
        p.setPen(QPen(ink,2.2,Qt.SolidLine,Qt.RoundCap))
        p.drawLine(QPointF(22,-5),QPointF(22,0))
        p.drawLine(QPointF(22,0),QPointF(26,2))
        if text==DASH:_write(letters,text,94,0,30,44)
        elif text is not None:
            x=40
            for ch in text:
                cell=7 if ch==':' else 15.5
                _write(letters,ch,x+cell/2,0,29,cell-1)
                x+=cell
    else:
        # The native CPU fields need room for 100.0, including the decimal point.
        decimal=text is None and item.key in _DECIMAL
        _write(letters,_NAMES[item.key],25 if decimal else 30,0,21,36 if decimal else 47)
        if not outlined:
            line=QColor(ink)
            line.setAlpha(95)
            p.setPen(QPen(line,1.4))
            divider=47 if decimal else 59
            p.drawLine(QPointF(divider,-10),QPointF(divider,10))
        if text==DASH:_write(letters,text,w-61,0,30,38)
        elif text is not None:
            for i,digit in enumerate(reversed(text)):
                _write(letters,digit,w-45-i*16,0,30,15)
        _write(letters,_UNITS.get(item.key,'%'),w-(19 if decimal else 21),1,21,25 if decimal else 27)
    if outlined:p.strokePath(letters,QPen(halo,3,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    p.fillPath(letters,ink)
    p.restore()


def _paint_layer(layer,values):
    image=QImage(480,480,QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        for item in layer.items:
            if item.enabled:_badge(painter,item,values[item.key] if values is not None else None)
    return image


def render(sample,index:int,layer:Layer)->QImage:
    """Return just the HUD. Selection and editing guides are never included."""
    return _paint_layer(layer,_readings(sample,index))


def plate(layer:Layer)->QImage:
    """Reusable pixel artwork only. The factory player supplies the digits."""
    return _paint_layer(layer,None)


def _window(key):
    # Left/right bounds at the reference 30 px size, then maximum em width.
    if key=='time':return 39,149,6*.56+2*.26
    if key in _DECIMAL:return 52,116,4*.56+.26
    if key=='power':return 62,131,4*.56
    return 63,115,3*.56


def slots(layer:Layer)->dict:
    """Stable left/top positions for Android TextViews, independent of current values."""
    fields={}
    for item in layer.items:
        if not item.enabled:continue
        start,end,em=_window(item.key)
        scale=item.size/30
        size=min(item.size,math.floor(((end-start)*scale-1)/em))
        center=_box(item).left()+(start+end)*scale/2
        x=round(center-em*size/2)
        y=round(item.y-.69*size)
        fields[item.key]=(x,y,size,item.color[1:].upper())
    return fields


@lru_cache(maxsize=48)
def _live_font(size):
    font=QFont()
    font.setFamilies(['Roboto','Segoe UI','Arial','Microsoft JhengHei UI'])
    font.setPixelSize(size)
    font.setWeight(QFont.Normal)
    return font


def render_live(sample,index:int,layer:Layer)->QImage:
    """Preview a native overlay. Text is drawn after all plates, as on the panel."""
    image=plate(layer)
    values=_readings(sample,index,live=True)
    with QPainter(image) as p:
        p.setRenderHints(QPainter.TextAntialiasing|QPainter.Antialiasing)
        for key,(x,y,size,color) in slots(layer).items():
            text=values[key]
            ink=QColor('#'+color)
            if text==DASH:
                center=x+_window(key)[2]*size/2
                p.setPen(QPen(ink,max(2.,size*.08),Qt.SolidLine,Qt.RoundCap))
                p.drawLine(QPointF(center-size*.32,y+.69*size),QPointF(center+size*.32,y+.69*size))
                continue
            font=_live_font(size)
            fm=QFontMetricsF(font)
            width=sum(.56 if ch.isdigit() else .26 for ch in text)*size
            p.save()
            p.translate(x,y+.69*size)
            p.scale(width/max(1.,fm.horizontalAdvance(text)),1)
            p.setPen(ink)
            p.setFont(font)
            p.drawText(QPointF(0,fm.capHeight()/2),text)
            p.restore()
    return image


_GAP=8
_CATCH=12
_BREAK=18


@dataclass(frozen=True)
class _Dock:
    target:str
    vertical:bool        # above/below the target, otherwise left/right
    sign:int
    align:int | None     # near edge, centre, far edge, or free along the side


def _snap(layer,item,held,group=()):
    """Use the unsnapped pointer position, never the previous preview position."""
    peers=[i for i in layer.items if i.enabled and i.key!=item.key and i.key not in group]
    w,h=_extent(item.key,item.size)
    options=[]
    for target in peers:
        tw,th=_extent(target.key,target.size)
        for vertical in (True,False):
            # Solve both orientations in coordinates perpendicular/parallel to the edge.
            if vertical:
                delta,along=item.y-target.y,item.x-target.x
                depth,span,other=(h+th)/2,w,tw
            else:
                delta,along=item.x-target.x,item.y-target.y
                depth,span,other=(w+tw)/2,h,th
            sign=1 if delta>=0 else -1
            same=bool(held and (held.target,held.vertical,held.sign)==(target.key,vertical,sign))
            distance=round(depth+_GAP)
            error=abs(abs(delta)-distance)
            if error>(_BREAK if same else _CATCH):continue
            # Mere proximity of two corners is not an invitation to dock.
            if (span+other)/2-abs(along)<(6 if same else 12):continue
            guides=[]
            for edge in (0,-1,1):
                offset=round(edge*(other-span)/2)
                # Similar sizes have nearly coincident centre and edge guides.
                # Collapse them to one centre line so rows don't look crooked.
                if edge and abs(offset)<=7:continue
                diff=abs(offset-along)
                locked=same and edge==held.align
                if diff<=(12 if locked else 7):
                    guides.append((not locked,diff,abs(edge),edge,offset))
            choices=[(g[3],g[4]) for g in sorted(guides)]+[(None,along)]
            for edge,offset in choices:
                dx,dy=(offset,sign*distance) if vertical else (sign*distance,offset)
                x,y=target.x+dx,target.y+dy
                if not _inside(x,y,w,h):continue
                box=QRectF(x-w/2,y-h/2,w,h)
                if any(box.intersects(_box(peer)) for peer in peers if peer is not target):continue
                rank=(not same,error,edge is None,abs(along),target.key)
                options.append((rank,x,y,_Dock(target.key,vertical,sign,edge)))
                break
    if not options:return item.x,item.y,None
    _,x,y,dock=min(options,key=lambda option:option[0])
    return x,y,dock


def _clear(layer,candidate,changing):
    """Disallow new or growing occlusion while letting old overlaps separate."""
    active=[i for i in candidate.items if i.enabled]
    for n,a in enumerate(active):
        for b in active[n+1:]:
            if a.key not in changing and b.key not in changing:continue
            overlap=_box(a).intersected(_box(b))
            if overlap.isEmpty():continue
            old=_box(layer.get(a.key)).intersected(_box(layer.get(b.key)))
            if overlap.width()*overlap.height()>old.width()*old.height()+1e-6:return False
    return True


def _arrange(layer,positions,guard=True):
    """Commit every coordinate exactly or reject the entire operation."""
    edits={}
    for key,(x,y) in positions.items():
        old=layer.get(key)
        if not _inside(x,y,*_extent(key,old.size)):return None
        if (old.x,old.y)!=(x,y):edits[key]=replace(old,x=x,y=y)
    if not edits:return layer
    result=replace(layer,items=tuple(edits.get(i.key,i) for i in layer.items))
    return result if not guard or _clear(layer,result,edits) else None


def _shift(layer,keys,dx,dy,guard=True):
    positions={k:(layer.get(k).x+dx,layer.get(k).y+dy) for k in keys}
    return _arrange(layer,positions,guard)


def _bounded_shift(layer,keys,dx,dy,guard):
    """Clamp a rigid translation along the drag direction without deforming the group."""
    dx=max(-480,min(480,dx))
    dy=max(-480,min(480,dy))
    result=_shift(layer,keys,dx,dy,guard)
    if result is not None:return result
    best=layer
    lo,hi=0,max(abs(dx),abs(dy))
    while lo+1<hi:
        distance=(lo+hi)//2
        ratio=distance/max(abs(dx),abs(dy))
        candidate=_shift(layer,keys,round(dx*ratio),round(dy*ratio),guard)
        if candidate is not None:
            lo,best=distance,candidate
        else:hi=distance
    return best


def _bounds(layer,keys):
    rect=QRectF()
    for key in keys:rect=rect.united(_box(layer.get(key)))
    return rect


def _aligned(layer,keys,mode,guard):
    """Align to the bounds of the selection. Distribution fixes both outer edges."""
    if len(keys)<2:return None
    bounds=_bounds(layer,keys)
    items=[layer.get(k) for k in keys]
    targets={}
    if mode in ('space_x','space_y'):
        if len(keys)<3:return None
        horizontal=mode=='space_x'
        def lead(r):return r.left() if horizontal else r.top()
        def span(r):return r.width() if horizontal else r.height()
        ordered=sorted(items,key=lambda i:lead(_box(i)))
        gap=(span(bounds)-sum(span(_box(i)) for i in items))/(len(items)-1)
        if gap<0:return None
        cursor=lead(bounds)
        for item in ordered:
            width=span(_box(item))
            value=round(cursor+width/2)
            targets[item.key]=(value,item.y) if horizontal else (item.x,value)
            cursor+=width+gap
    else:
        for item in items:
            x,y=item.x,item.y
            w,h=_extent(item.key,item.size)
            if mode=='left':x=round(bounds.left()+w/2)
            elif mode=='hcenter':x=round(bounds.center().x())
            elif mode=='right':x=round(bounds.right()-w/2)
            elif mode=='top':y=round(bounds.top()+h/2)
            elif mode=='vcenter':y=round(bounds.center().y())
            elif mode=='bottom':y=round(bounds.bottom()-h/2)
            else:raise ValueError('未知的對齊方式。')
            targets[item.key]=x,y
    return _arrange(layer,targets,guard)


def _resize(layer,key,grip,dx,dy,guard=True):
    """Project motion onto the active edge or diagonal. The opposite grip stays put."""
    item=layer.get(key)
    sx,sy=grip
    unit_w,unit_h=_extent(key,1)
    ux,uy=sx*unit_w,sy*unit_h
    change=round((ux*dx+uy*dy)/(ux*ux+uy*uy))
    size=min(48,max(18,item.size+change))
    # Never slide the fixed edge along the rim to force a larger size.
    while size!=item.size:
        steps=size-item.size
        x=round(item.x+ux*steps/2)
        y=round(item.y+uy*steps/2)
        if _inside(x,y,*_extent(key,size)):
            result=layer.update(key,size=size,x=x,y=y)
            if not guard or _clear(layer,result,(key,)):return result
        size+=1 if size<item.size else -1
    return layer


def _grip_cursor(grip):
    x,y=grip
    if not x:return Qt.SizeVerCursor
    if not y:return Qt.SizeHorCursor
    return Qt.SizeFDiagCursor if x==y else Qt.SizeBDiagCursor


class Canvas(QWidget):
    changed=Signal(object)
    selectedChanged=Signal(str)
    selectionChanged=Signal()
    backgroundPreview=Signal(int,int)
    sizePreview=Signal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.layer=defaults()
        self.selected=None
        self.selection=()
        self.background_mode=False
        self._marquee=None
        self._additive=False
        self._axes=(False,False)
        self._anchor=None
        self.live=False
        self._background=QImage()
        self._overlay=QImage()
        self._sample=None
        self._index=-1
        self._drag=None
        self._dock=None
        self._grip=None
        self.snapping=True
        self._alt=False
        self._delta=(0,0)
        self.setMinimumSize(220,220)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName('監控圖層位置')
        self.setToolTip('拖曳空白處框選，Ctrl 點選可增減成員。拖中間移動，單選時拉邊角縮放。\nAlt 暫停吸附與防重疊。方向鍵微移 1 像素，搭配 Shift 移動 10 像素。Esc 取消。')

    def set_background_mode(self,enabled):
        self._cancel()
        self.background_mode=bool(enabled)
        self.unsetCursor()
        self.update()

    def set_snapping(self,enabled):
        self.snapping=bool(enabled)
        if self._drag:self._move_drag()

    def set_background(self,image):
        self._background=QImage(image) if image is not None else QImage()
        self.update()

    def set_live(self,enabled):
        if self.live!=bool(enabled):
            self.live=bool(enabled)
            self._invalidate()

    def set_sample(self,sample,index):
        self._sample=sample
        self._index=index
        self._invalidate()

    def _invalidate(self):
        self._overlay=QImage()
        self.update()

    def set_layer(self,layer):
        if not isinstance(layer,Layer):raise ValueError(_BAD)
        self._cancel()
        self.layer=layer
        self._invalidate()

    def select(self,key):
        self.select_many(() if key in ('',None) else (key,))

    def select_many(self,keys):
        keys=tuple(dict.fromkeys(keys))
        if any(k not in KEYS for k in keys):raise ValueError(_BAD)
        if self.selection==keys:return
        self._cancel()
        previous=self.selected
        self.selection=keys
        self.selected=keys[-1] if keys else None
        self.update()
        if previous!=self.selected:self.selectedChanged.emit(self.selected or '')
        self.selectionChanged.emit()

    def resize_selected(self,size):
        if not self.selected:return self.layer
        current=self.layer.get(self.selected)
        size=min(48,max(18,size))
        while size!=current.size:
            result=self.layer.update(current.key,size=size)
            if not self.snapping or _clear(self.layer,result,(current.key,)):return result
            size+=1 if size<current.size else -1
        return self.layer

    def align(self,mode):
        if self.background_mode or self._drag:return False
        result=_aligned(self.layer,self.selection,mode,self.snapping)
        if result is None or result==self.layer:return False
        self.layer=result
        self._invalidate()
        self.changed.emit(result)
        return True

    def _rect(self):
        side=min(self.width(),self.height())-12
        return QRectF((self.width()-side)/2,(self.height()-side)/2,side,side)

    def _point(self,pos):
        r=self._rect()
        return (pos-r.topLeft())*(480/r.width())

    def _target(self,pos):
        # The selected outline is just outside the badge. Keep enough usable
        # interior for moving even the shortest badge at minimum dialog size.
        radius=5.5*480/self._rect().width()
        candidates=[self.layer.get(self.selected)] if self.selected else []
        candidates.extend(i for i in reversed(self.layer.items) if i.enabled and i.key!=self.selected)
        for item in candidates:
            dx,dy=pos.x()-item.x,pos.y()-item.y
            w,h=_extent(item.key,item.size)
            outside=radius if item.key==self.selected else 0
            if abs(dx)>w/2+outside or abs(dy)>h/2+outside:continue
            if len(self.selection)>1 and item.key in self.selection:return item.key,None
            sx=(1 if dx>0 else -1) if abs(dx)>=w/2-min(radius,w*.23) else 0
            sy=(1 if dy>0 else -1) if abs(dy)>=h/2-min(radius,h*.23) else 0
            return item.key,(sx,sy) if sx or sy else None
        return None,None

    def _hit(self,pos):
        return self._target(pos)[0]

    def paintEvent(self,event):
        if self._overlay.isNull():
            draw=render_live if self.live else render
            self._overlay=draw(self._sample,self._index,self.layer)
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
            rect=self._rect()
            mask=QPainterPath()
            mask.addEllipse(rect)
            p.fillPath(mask,QColor('#09131e'))
            p.setClipPath(mask)
            if not self._background.isNull():
                pad=(480-background_side(self.layer.scale))*rect.width()/960
                if pad:p.fillPath(mask,QColor('black'))
                frame=rect.adjusted(pad,pad,-pad,-pad)
                frame.translate(self.layer.bx*rect.width()/480,self.layer.by*rect.width()/480)
                p.drawImage(frame,self._background)
                if self.background_mode:
                    p.setPen(QPen(QColor('#ffd38a'),1.4,Qt.DashLine))
                    p.drawRect(frame.adjusted(1,1,-1,-1))
            p.drawImage(rect,self._overlay)
            if self._dock:self._draw_dock(p,rect)
            if any(self._axes):
                p.setPen(QPen(QColor('#ffd38a'),1.4,Qt.DashLine))
                mid=rect.center()
                if self._axes[0]:p.drawLine(QPointF(mid.x(),rect.top()),QPointF(mid.x(),rect.bottom()))
                if self._axes[1]:p.drawLine(QPointF(rect.left(),mid.y()),QPointF(rect.right(),mid.y()))
            p.setClipping(False)
            p.setPen(QPen(QColor('#66ddc9' if self.hasFocus() else '#4d667b'),1.5))
            p.drawEllipse(rect.adjusted(-2,-2,2,2))
            if self.background_mode or not self.isEnabled():return
            scale=rect.width()/480
            if self._marquee is not None:
                box=self._marquee
                p.setPen(QPen(QColor('#94ffe8'),1.2,Qt.DashLine))
                p.setBrush(QColor(100,230,205,34))
                p.drawRect(QRectF(rect.topLeft()+box.topLeft()*scale,box.size()*scale))
                p.setBrush(Qt.NoBrush)
            for key in self.selection:
                item=self.layer.get(key)
                box=_box(item)
                target=QRectF(rect.topLeft()+box.topLeft()*scale,box.size()*scale).adjusted(-2,-2,2,2)
                p.setPen(QPen(QColor(5,12,18,205),3.5))
                p.drawRoundedRect(target,9,9)
                pen=QPen(QColor('#94ffe8' if key==self.selected else '#7acfff'),1.8)
                if not item.enabled:pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                p.drawRoundedRect(target,9,9)
                if len(self.selection)==1 and (not self._drag or self._grip):
                    r=min(3.,target.height()/7)
                    mid=target.center()
                    for gx,gy in ((-1,-1),(0,-1),(1,-1),(-1,0),(1,0),(-1,1),(0,1),(1,1)):
                        inset=2 if gx and gy else 0
                        pt=mid+QPointF(gx*(target.width()/2-inset),gy*(target.height()/2-inset))
                        active=self._grip==(gx,gy)
                        p.setPen(QPen(QColor('#061722'),1.2))
                        p.setBrush(QColor('#ffd38a' if active else '#9bffea'))
                        p.drawEllipse(pt,r+active,r+active)

    def _draw_dock(self,p,rect):
        """Editor-only guides. Never draw on either output image."""
        p.save()
        p.translate(rect.topLeft())
        scale=rect.width()/480
        p.scale(scale,scale)
        dock=self._dock
        fixed=_box(self.layer.get(dock.target))
        moving=_box(self.layer.get(self._anchor))
        bounds=fixed.united(moving)
        path=QPainterPath()
        path.addRoundedRect(fixed.adjusted(-2,-2,2,2),11,11)
        if dock.align is not None:
            if dock.vertical:
                x=fixed.center().x()+dock.align*fixed.width()/2
                path.moveTo(x,bounds.top()-9)
                path.lineTo(x,bounds.bottom()+9)
            else:
                y=fixed.center().y()+dock.align*fixed.height()/2
                path.moveTo(bounds.left()-9,y)
                path.lineTo(bounds.right()+9,y)
        for color,width in ((QColor(5,12,18,190),3),(QColor('#ffd38a'),1.4)):
            pen=QPen(color,width/scale,Qt.DashLine,Qt.RoundCap)
            pen.setDashPattern([4/width,3/width])
            p.setPen(pen)
            p.drawPath(path)
        p.restore()

    def _cancel(self):
        if not self._drag:return
        self.layer=self._drag[2]
        if self.background_mode:self.backgroundPreview.emit(self.layer.bx,self.layer.by)
        self._end_drag()
        self._invalidate()

    def _end_drag(self):
        if self._grip:self.sizePreview.emit(self.layer.get(self._drag[0]).size)
        self._drag=self._dock=None
        self._anchor=self._marquee=None
        self._axes=(False,False)
        self._grip=None
        self._alt=False
        self.unsetCursor()
        self.update()

    def _pan(self,layer,dx,dy):
        moved=layer.pan(layer.bx+dx,layer.by+dy)
        if self.layer!=moved:
            self.layer=moved
            self.backgroundPreview.emit(moved.bx,moved.by)
            self.update()

    def _move_drag(self):
        key,start,layer=self._drag
        dx,dy=self._delta
        if self.background_mode:
            self._pan(layer,round(dx),round(dy))
        elif not key:
            self._marquee=QRectF(start,start+QPointF(dx,dy)).normalized()
            self.update()
        elif self._grip:
            resized=_resize(layer,key,self._grip,dx,dy,self.snapping and not self._alt)
            if resized!=self.layer:
                self.layer=resized
                self.sizePreview.emit(resized.get(key).size)
                self._invalidate()
        else:self._position(layer,key,round(dx),round(dy))

    def _position(self,layer,key,dx,dy):
        keys=self.selection
        guard=self.snapping and not self._alt
        if len(keys)==1:
            item=layer.get(key)
            raw=layer.update(key,x=item.x+dx,y=item.y+dy)
            dx,dy=raw.get(key).x-item.x,raw.get(key).y-item.y
        else:raw=_bounded_shift(layer,keys,dx,dy,False)
        moved=None
        dock=None
        axes=(False,False)
        if self._drag and (dx or dy) and guard:
            # Prioritise the grabbed member. Group offsets always stay rigid.
            order=[key]+[k for k in keys if k!=key]
            for anchor in order:
                source=layer.get(anchor)
                x,y,candidate=_snap(layer,raw.get(anchor),self._dock if self._anchor==anchor else None,keys)
                if not candidate:continue
                moved=_shift(layer,keys,x-source.x,y-source.y)
                if moved:
                    self._anchor=anchor
                    dock=candidate
                    break
            if not dock:
                center=_bounds(raw,keys).center()
                delta=round(240-center.x()),round(240-center.y())
                nearby=tuple(abs(d)<=(10 if held else 6) for d,held in zip(delta,self._axes))
                for sx,sy in ((True,True),(True,False),(False,True)):
                    if sx and not nearby[0] or sy and not nearby[1]:continue
                    nx=raw.get(key).x-layer.get(key).x+(delta[0] if sx else 0)
                    ny=raw.get(key).y-layer.get(key).y+(delta[1] if sy else 0)
                    moved=_shift(layer,keys,nx,ny)
                    if moved:
                        axes=sx,sy
                        break
        if moved is None:
            moved=raw if not guard or _clear(layer,raw,keys) else _bounded_shift(layer,keys,dx,dy,True)
        if dock!=self._dock or axes!=self._axes:
            self._dock,self._axes=dock,axes
            self.update()
        if self.layer!=moved:
            self.layer=moved
            self._invalidate()

    def _pointer(self,event):
        _,start,_=self._drag
        delta=self._point(event.position())-start
        self._delta=delta.x(),delta.y()
        self._alt=bool(event.modifiers()&Qt.AltModifier)
        self._move_drag()

    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton:
            super().mousePressEvent(event)
            return
        self._cancel()
        self.setFocus(Qt.MouseFocusReason)
        pos=self._point(event.position())
        if self.background_mode:
            self._drag=None,pos,self.layer
            self._delta=(0,0)
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        key,grip=self._target(pos)
        self._additive=bool(event.modifiers()&Qt.ControlModifier)
        if key and self._additive:
            chosen=list(self.selection)
            if key in chosen:chosen.remove(key)
            else:chosen.append(key)
            self.select_many(chosen)
            event.accept()
            return
        if key and key not in self.selection:self.select(key)
        self._drag=key,pos,self.layer
        self._delta=(0,0)
        self._alt=bool(event.modifiers()&Qt.AltModifier)
        if key:
            self._grip=grip
            self.setCursor(_grip_cursor(grip) if grip else Qt.ClosedHandCursor)
        else:self.setCursor(Qt.CrossCursor)
        self.update()
        event.accept()

    def mouseMoveEvent(self,event):
        if self._drag:
            if not event.buttons()&Qt.LeftButton:
                self._cancel()
                return
            self._pointer(event)
        elif self.background_mode:self.setCursor(Qt.OpenHandCursor)
        else:
            key,grip=self._target(self._point(event.position()))
            self.setCursor(_grip_cursor(grip) if grip else Qt.OpenHandCursor if key else Qt.ArrowCursor)
        event.accept()

    def mouseReleaseEvent(self,event):
        if not self._drag or event.button()!=Qt.LeftButton:
            super().mouseReleaseEvent(event)
            return
        key,_,layer=self._drag
        self._pointer(event)
        box=self._marquee
        self._end_drag()
        if box is not None:
            members=[i.key for i in layer.items if i.enabled and box.intersects(_box(i))]
            self.select_many((*self.selection,*members) if self._additive else members)
        elif key and not any(self._delta) and len(self.selection)>1:self.select(key)
        if self.layer!=layer:self.changed.emit(self.layer)
        event.accept()

    def keyPressEvent(self,event):
        if self._drag and event.key()==Qt.Key_Alt:
            self._alt=True
            self._move_drag()
            event.accept()
            return
        if self._drag and event.key()==Qt.Key_Escape:
            self._cancel()
            event.accept()
            return
        moves={Qt.Key_Left:(-1,0),Qt.Key_Right:(1,0),Qt.Key_Up:(0,-1),Qt.Key_Down:(0,1)}
        if (not self._drag and (self.selected or self.background_mode) and event.key() in moves
                and not event.modifiers()&(Qt.ControlModifier|Qt.MetaModifier)):
            delta=10 if event.modifiers()&Qt.ShiftModifier else (2 if self.background_mode else 1)
            dx,dy=moves[event.key()]
            old=self.layer
            self._alt=bool(event.modifiers()&Qt.AltModifier)
            if self.background_mode:self._pan(old,dx*delta,dy*delta)
            else:self._position(old,self.selected,dx*delta,dy*delta)
            self._alt=False
            if self.layer!=old:self.changed.emit(self.layer)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self,event):
        if self._drag and event.key()==Qt.Key_Alt:
            self._alt=False
            self._move_drag()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self,event):
        self._cancel()
        super().focusOutEvent(event)

    def hideEvent(self,event):
        self._cancel()
        super().hideEvent(event)

    def changeEvent(self,event):
        if event.type()==QEvent.EnabledChange and not self.isEnabled():self._cancel()
        super().changeEvent(event)
