"""Native, opaque 480 px dashboard faces. Readings are a snapshot, not a live clock."""
import math
import re
from datetime import datetime
from functools import lru_cache

from PySide6.QtCore import QPointF,QRectF,Qt
from PySide6.QtGui import (QColor,QFont,QFontMetricsF,QImage,QLinearGradient,
                           QPainter,QPainterPath,QPen,QRadialGradient)


WHITE='#f4f8ff'
MUTED='#afc2d6'
CPU=('#428dff','#79ddff')
GPU=('#00bdb0','#80f7bc')
RAM=('#8974ff','#c4adff')
VRAM=('#ff9949','#ffd27c')
DASH='—'


def _number(value):
    if not isinstance(value,(float,int)) or isinstance(value,bool):return None
    if not (0<=value<=1e12) or not math.isfinite(value):return None
    return value


def _percent(value):
    value=_number(value)
    return min(100,value) if value is not None else None


def _integer(value):
    return str(int(value+.5)) if value is not None else DASH


def _memory(amount):
    if amount is None:return DASH
    if 0<amount<51.2:return '<0.1'
    return f'{amount/1024:.1f}'.removesuffix('.0')


def _name(name):
    original=' '.join(str(name or '').split())
    text=re.sub(r'\((?:R|TM)\)|[®™]','',original,flags=re.I)
    text=re.sub(r'^(?:NVIDIA|AMD|Intel)\s+','',text,flags=re.I)
    text=re.sub(r'^(?:GeForce|Radeon(?=\s+RX))\s+','',text,flags=re.I)
    text=re.sub(r'\s+(?:Laptop GPU|Graphics|with Max-Q Design)$','',text,flags=re.I)
    return text.strip() or original or DASH


def _stamp(ms):
    try:return datetime.fromtimestamp(ms/1000).strftime('%H:%M:%S')
    except (OSError,OverflowError,TypeError,ValueError):return DASH


@lru_cache(maxsize=96)
def _font(size,heading=False):
    font=QFont()
    font.setFamilies(['Segoe UI','Microsoft JhengHei UI'] if heading else
                     ['Bahnschrift','Segoe UI','Microsoft JhengHei UI'])
    font.setWeight(QFont.DemiBold if heading else QFont.Bold)
    font.setPixelSize(size)
    return font


def _text(p,x,y,text,size,color=WHITE,width=0,*,heading=False,minimum=18):
    """Center the actual ink, including Windows font substitutions."""
    if text==DASH:
        _line(p,x-size*.31,y,x+size*.31,y,color,max(2.5,size*.11))
        return
    while True:
        font=_font(size,heading)
        fm=QFontMetricsF(font)
        box=fm.tightBoundingRect(text)
        if not width or box.width()<=width:break
        if size<=minimum:
            text=fm.elidedText(text,Qt.ElideMiddle,width)
            box=fm.tightBoundingRect(text)
            break
        size-=1
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(QPointF(x-box.center().x(),y-box.center().y()),text)


def _line(p,x1,y1,x2,y2,color,width):
    p.setPen(QPen(QColor(color),width,Qt.SolidLine,Qt.RoundCap))
    p.drawLine(QPointF(x1,y1),QPointF(x2,y2))


def _point(x,y,r,degrees):
    a=math.radians(degrees)
    return QPointF(x+r*math.cos(a),y-r*math.sin(a))


def _gradient(colors,x1,y1,x2,y2):
    gradient=QLinearGradient(x1,y1,x2,y2)
    gradient.setColorAt(0,QColor(colors[0]))
    gradient.setColorAt(1,QColor(colors[1]))
    return gradient


def _face(p):
    glow=QRadialGradient(240,160,320)
    glow.setColorAt(0,QColor('#132332'))
    glow.setColorAt(.65,QColor('#09121c'))
    glow.setColorAt(1,QColor('#04080c'))
    p.setBrush(glow)
    p.setPen(QPen(QColor('#1a2e40'),1.5))
    p.drawEllipse(QPointF(240,240),233,233)
    p.setBrush(Qt.NoBrush)
    for a in range(0,360,3):
        major=a%30==0
        color='#8eacbf' if major else '#344759' if a%15 else '#587488'
        p.setPen(QPen(QColor(color),2.8 if major else 1.5))
        p.drawLine(_point(240,240,219 if major else 223,a),_point(240,240,229,a))


def _meter(p,x,y,r,value,colors,large):
    start,sweep,weight=(196,212,17) if large else (224,268,13)
    rect=QRectF(x-r,y-r,r*2,r*2)
    fraction=value/100 if value is not None else 0
    segments=20 if large else 12
    for i in range(segments+1):
        a=start-sweep*i/segments
        p.setPen(QPen(QColor(colors[1] if fraction and i/segments<=fraction else '#496175'),2))
        p.drawLine(_point(x,y,r-weight/2-5,a),_point(x,y,r-weight/2-(13 if i%4==0 else 9),a))
    p.setPen(QPen(QColor('#243749'),weight,Qt.SolidLine,Qt.RoundCap))
    p.drawArc(rect,start*16,-sweep*16)
    if fraction:
        grad=_gradient(colors,x-r,y+r*.4,x+r,y-r)
        p.setPen(QPen(grad,weight,Qt.SolidLine,Qt.RoundCap))
        p.drawArc(rect,start*16,round(-sweep*fraction*16))
        tip=_point(x,y,r,start-sweep*fraction)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#e5ffff'))
        p.drawEllipse(tip,3.5 if large else 2.8,3.5 if large else 2.8)
        p.setBrush(Qt.NoBrush)


def _value(p,x,y,value,suffix,size,unit_size,width,color):
    """Keep the smaller unit aligned to the same baseline as the number."""
    if value is None:
        _text(p,x,y,DASH,size,MUTED,width)
        return
    number=_integer(value)
    unit=_font(unit_size)
    u=QFontMetricsF(unit).tightBoundingRect(suffix)
    gap=5 if size>60 else 3
    while True:
        digits=_font(size)
        v=QFontMetricsF(digits).tightBoundingRect(number)
        if v.width()+u.width()+gap<=width or size<=22:break
        size-=1
    if v.width()+u.width()+gap>width:
        _text(p,x,y,DASH,34,MUTED)
        return
    left=x-(v.width()+u.width()+gap)/2
    base=y-v.center().y()
    p.setFont(digits)
    p.setPen(QColor(WHITE))
    p.drawText(QPointF(left-v.left(),base),number)
    p.setFont(unit)
    p.setPen(QColor(color))
    p.drawText(QPointF(left+v.width()+gap-u.left(),base),suffix)


def _small(p,x,label,value,colors,temperature=None):
    value=_percent(value)
    _meter(p,x,180,83,value,colors,False)
    _value(p,x,175,value,'%',70,29,109,colors[1])
    if temperature is None:
        _text(p,x,235,label,29,colors[1])
    else:
        _text(p,x,220,label,23,colors[1])
        _text(p,x,248,f'{_integer(temperature)}°C',27,WHITE,91)


def _large(p,label,value,colors):
    value=_percent(value)
    _meter(p,240,212,117,value,colors,True)
    _text(p,240,140,label,29,colors[1],146)
    _value(p,240,200,value,'%',107,43,163,colors[1])


def _memory_row(p,y,label,used,total,colors):
    total=_number(total) or None
    used=_number(used)
    if used is not None and total is not None:used=min(total,used)
    percent=used*100/total if used is not None and total is not None else None
    detail=f'{_memory(used)} / {_memory(total)} GiB' if used is not None or total else DASH
    _text(p,116,y,label,26,colors[1],74)
    _text(p,244,y,detail,23,WHITE,166)
    _text(p,371,y,_integer(percent)+'%' if percent is not None else DASH,26,WHITE,68)
    _line(p,87,y+22,393,y+22,'#243748',9)
    if percent:
        p.setPen(QPen(_gradient(colors,87,y,393,y),9,Qt.SolidLine,Qt.RoundCap))
        p.drawLine(QPointF(87,y+22),QPointF(87+306*percent/100,y+22))


def _sensors(p,card):
    _line(p,240,267,240,302,'#344858',2)
    # Thermometer and power glyphs use vector paths to avoid symbol-font dependencies.
    color='#ffab79'
    p.setPen(QPen(QColor(color),3))
    p.drawRoundedRect(QRectF(90,267,9,26),4.5,4.5)
    p.setBrush(QColor('#0b1520'))
    p.drawEllipse(QPointF(94.5,294),7.5,7.5)
    _line(p,94.5,282,94.5,294,color,3)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(94.5,294),3.5,3.5)
    bolt=QPainterPath(QPointF(279,266))
    for x,y in ((262,287),(272,287),(268,302),(287,280),(277,280)):
        bolt.lineTo(x,y)
    bolt.closeSubpath()
    p.fillPath(bolt,QColor('#ffda84'))
    p.setBrush(Qt.NoBrush)
    _value(p,167,285,_number(getattr(card,'temperature',None)),'°C',47,26,113,color)
    _value(p,351,285,_number(getattr(card,'power',None)),'W',47,26,118,'#ffda84')


def render(sample,index:int,mode:int)->QImage:
    """Render one snapshot using a zero-based GPU index, or -1 for a CPU-only face."""
    cards=sample.gpus or ()
    card=cards[index] if 0<=index<len(cards) else None
    cpu_temp=_number(getattr(sample,'cpu_temp',None))
    total=_number(sample.total) or None
    free=_number(sample.available)
    if total and free is not None:free=min(total,free)
    used=total-free if total and free is not None else None
    image=QImage(480,480,QImage.Format_RGB32)
    image.fill(Qt.black)
    with QPainter(image) as p:
        p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing)
        _face(p)
        _text(p,240,58,_name(card.name) if card else '系統總覽',25,WHITE,192,heading=True)
        if not card:
            heading='CPU' if cpu_temp is None else f'CPU   {_integer(cpu_temp)}°C'
            _large(p,heading,sample.cpu,CPU)
            _text(p,155,284,'可用記憶體',25,MUTED,144,heading=True)
            _text(p,319,284,_memory(free)+' GiB' if free is not None else DASH,37,WHITE,163)
            _memory_row(p,337,'RAM',used,total,RAM)
        else:
            if mode==1:
                _large(p,'GPU',card.util,GPU)
                _sensors(p,card)
            else:
                _small(p,144,'CPU',sample.cpu,CPU,cpu_temp)
                _small(p,336,'GPU',card.util,GPU)
                _memory_row(p,282,'RAM',used,total,RAM)
            _memory_row(p,337,'VRAM',card.used,card.total,VRAM)
        _text(p,240,405,_stamp(sample.stamp),36,WHITE,184)
    return image
