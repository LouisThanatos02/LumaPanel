"""Clip selection and local framing presets. No media or filenames are saved."""
from dataclasses import asdict,replace
import json
import math
from PySide6.QtCore import Qt,QPointF,Signal,QSignalBlocker
from PySide6.QtGui import QPainter,QColor,QPen
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QDoubleSpinBox,QPushButton
from panel import HOME
from media import View, ZOOM_MIN, ZOOM_MAX

PRESETS=HOME/'framing.json'


def records():
    try:
        data=json.loads(PRESETS.read_text(encoding='utf8'))
        if isinstance(data,dict):return data
    except (ValueError,OSError):pass
    return {}


def remember(clip,view):
    remember_all([(clip,view)])


def remember_all(entries):
    data=records()
    for clip,view in entries:
        data.pop(clip.key,None)
        data[clip.key]=[asdict(view),clip.start,clip.end]
    temp=PRESETS.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(list(data.items())[-32:]),allow_nan=False),encoding='utf8')
    temp.replace(PRESETS)


def recall(clip):
    return decode(clip,records().get(clip.key))


def decode(clip,entry):
    try:
        values,a,b=entry
        v=View(**values)
        valid=(type(v.zoom)==int and ZOOM_MIN<=v.zoom<=ZOOM_MAX and type(v.angle)==int and
               v.angle in (0,90,180,270) and isinstance(v.fit,bool) and
               all(math.isfinite(x) for x in (v.x,v.y,a,b)) and
               ((a==b==0) or (clip.motion and 0<=a<(b or clip.duration)<=clip.duration)))
        if valid:
            v.rect(clip)
            return replace(clip,start=a,end=b),v,True
    except (KeyError,ValueError,TypeError,OverflowError):pass
    return clip,View(),False


class RangeBar(QWidget):
    changed=Signal(int,float)
    seek=Signal(float)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(30)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.ends=(0,1)
        self.handle=None
        self.scrubbing=False
        self._last_x=None
        self._offset=0
        self.position=0
        self.setAccessibleName('影片時間軸')
        self.setToolTip('點選或拖曳時間軸可定位。拖曳綠色端點可選段。靠近端點時，可點上緣定位。')

    def _at(self,value):
        return 12+value*max(1,self.width()-24)

    def _handles(self):
        a,b=map(self._at,self.ends)
        # Separate the grips when the entire selection is shorter than a few pixels.
        gap=max(0,(15-(b-a))/2)
        left,right=a-gap,b+gap
        shift=max(0,7-left)-max(0,right-(self.width()-7))
        return left+shift,right+shift

    def _hit(self,point):
        if point.y()<8 or point.y()>26:return None
        left,right=self._handles()
        x=point.x()
        near=0 if x<=(left+right)/2 else 1
        if abs(x-(left,right)[near])<=10:return near

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        x,y=map(self._at,self.ends)
        p.setPen(QPen(QColor('#354557'),6,Qt.SolidLine,Qt.RoundCap))
        p.drawLine(12,17,self.width()-12,17)
        p.setPen(QPen(QColor('#48c6b4'),6,Qt.SolidLine,Qt.RoundCap))
        p.drawLine(QPointF(x,17),QPointF(y,17))
        for i,pt in enumerate(self._handles()):
            p.setPen(QPen(QColor('#163f43'),1))
            p.setBrush(QColor('#d0fff3' if self.handle==i else '#86f1dd'))
            p.drawRoundedRect(round(pt)-6,8,12,18,4,4)
            p.setPen(QPen(QColor('#136054'),2))
            p.drawLine(round(pt),14,round(pt),20)
        # The playhead may be outside the selected loop while finding a new cut.
        pos=round(self._at(self.position))
        p.setPen(QPen(QColor('#0b1d29'),4))
        p.drawLine(pos,6,pos,27)
        p.setPen(QPen(QColor('#ffffff'),2))
        p.drawLine(pos,6,pos,27)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#ffffff'))
        p.drawPolygon([QPointF(pos-5,2),QPointF(pos+5,2),QPointF(pos,9)])
        p.end()

    def mousePressEvent(self,e):
        if e.button()!=Qt.LeftButton:return
        self.handle=self._hit(e.position())
        self.scrubbing=self.handle is None
        self._last_x=e.position().x()
        if self.scrubbing:
            self.seek.emit(self.fraction(e))
        else:
            self._offset=self._last_x-self._at(self.ends[self.handle])
            self.update()

    def fraction(self,e,offset=0):
        return min(1,max(0,(e.position().x()-offset-12)/max(1,self.width()-24)))

    def mouseMoveEvent(self,e):
        if self.handle is None and not self.scrubbing:
            self.setCursor(Qt.SizeHorCursor if self._hit(e.position()) is not None else Qt.PointingHandCursor)
            return
        if e.position().x()==self._last_x:return
        self._last_x=e.position().x()
        if self.scrubbing:self.seek.emit(self.fraction(e))
        else:self.changed.emit(self.handle,self.fraction(e,self._offset))

    def mouseReleaseEvent(self,e):
        if e.button()!=Qt.LeftButton:return
        self.mouseMoveEvent(e)
        self.cancel_drag()

    def cancel_drag(self):
        self.handle=None
        self.scrubbing=False
        self._last_x=None
        self.update()

    def changeEvent(self,event):
        if event.type()==event.Type.EnabledChange and not self.isEnabled():self.cancel_drag()
        super().changeEvent(event)

    def hideEvent(self,event):
        self.cancel_drag()
        super().hideEvent(event)


class Trim(QWidget):
    changed=Signal(float,float)
    seek=Signal(float)
    def __init__(self):
        super().__init__()
        self.total=0
        self.position=0.0
        self.edit_edge=None
        self.bar=RangeBar()
        self.bar.seek.connect(lambda t:self._seek(t*self.total))
        self.timecode=QLabel('0.00 秒')
        self.timecode.setAccessibleName('目前位置')
        self.timecode.setAlignment(Qt.AlignCenter)
        self.timecode.setStyleSheet('color:#e0eef5;font-size:14px;font-weight:600;')
        self.timecode.setMinimumWidth(74)
        self.timecode.setToolTip('目前預覽位置。只定位不會改動選段。')
        def control(text,tip,slot):
            b=QPushButton(text)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet('QPushButton{padding:4px 7px;font-size:13px;border-radius:8px;}')
            b.clicked.connect(slot)
            return b
        self.back=control('−0.1','往前 0.1 秒',lambda:self.step(-.1))
        self.forward=control('+0.1','往後 0.1 秒',lambda:self.step(.1))
        self.mark_in=control('設為起點  I','將目前位置設為起點（I）',self.mark_start)
        self.mark_out=control('設為終點  O','將目前位置設為終點（O）',self.mark_end)
        controls=QHBoxLayout()
        controls.setSpacing(5)
        for obj in [self.back,self.timecode,self.forward]:controls.addWidget(obj)
        controls.addStretch()
        controls.addWidget(self.mark_in)
        controls.addWidget(self.mark_out)
        self.start=QDoubleSpinBox()
        self.end=QDoubleSpinBox()
        self.reset=QPushButton('全片')
        self.reset.setObjectName('text')
        self.reset.setCursor(Qt.PointingHandCursor)
        self.reset.clicked.connect(lambda:self.select(0,self.total,edge='reset'))
        self.summary=QLabel()
        self.summary.setObjectName('teal')
        row=QHBoxLayout()
        row.setSpacing(6)
        for text,box in [('起',self.start),('迄',self.end)]:
            box.setKeyboardTracking(False)
            box.setDecimals(2)
            box.setButtonSymbols(QDoubleSpinBox.NoButtons)
            box.setAlignment(Qt.AlignCenter)
            box.setSingleStep(0.1)
            box.setSuffix(' 秒')
            box.setAccessibleName(text+'點秒數')
            box.setMinimumWidth(83)
            box.setStyleSheet('QDoubleSpinBox {background:#202e3c;border:1px solid #374858;border-radius:6px;padding:4px;font-size:13px;}')
            row.addWidget(QLabel(text))
            row.addWidget(box)
        row.addStretch()
        row.addWidget(self.summary)
        row.addWidget(self.reset)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(12,0,12,0)
        layout.setSpacing(2)
        layout.addLayout(controls)
        layout.addWidget(self.bar)
        layout.addLayout(row)
        self.bar.changed.connect(lambda i,t:self.adjust(i,t*self.total,('start','end')[i]))
        self.start.valueChanged.connect(lambda v:self.adjust(0,v))
        self.end.valueChanged.connect(lambda v:self.adjust(1,v))
        self.hide()

    def configure(self,clip):
        self.bar.cancel_drag()
        self.total=clip.duration if clip.motion else 0
        self.timecode.setMinimumWidth(max(74,self.timecode.fontMetrics().horizontalAdvance(f'{self.total:.2f} 秒')))
        self.setVisible(self.total>=0.1)
        if self.total>=0.1:self.select(clip.start,clip.end or self.total,False)
        else:self.tick(0)

    def adjust(self,i,value,edge=None):
        if self.total<0.1:return
        if i:
            self.select(self.start.value(),min(self.total,max(value,self.start.value()+.1)),edge=edge)
        else:
            self.select(max(0,min(value,self.end.value()-.1)),self.end.value(),edge=edge)

    def _seek(self,t):
        if self.total<.1 or not self.isEnabled():return
        self.tick(round(t,2))
        self.seek.emit(self.position)

    def step(self,delta):
        self._seek(self.position+delta)

    def mark_start(self):
        if self.total<.1 or not self.isEnabled():return
        a=min(round(self.position,2),round(self.total-.1,2))
        b=self.end.value()
        self.select(a,b if round(b-a,2)>=.1 else self.total,edge='start')

    def mark_end(self):
        if self.total<.1 or not self.isEnabled():return
        b=max(.1,round(self.position,2))
        a=self.start.value()
        self.select(a if round(b-a,2)>=.1 else 0,b,edge='end')

    def select(self,a,b,emit=True,edge=None):
        if not self.total:return
        with QSignalBlocker(self.start),QSignalBlocker(self.end):
            self.start.setRange(0,self.total)
            self.end.setRange(0,self.total)
            self.start.setValue(a)
            self.end.setValue(b)
        a,b=self.start.value(),self.end.value()
        self.bar.ends=(a/self.total,b/self.total)
        self.tick(b if edge=='end' else a)
        self.summary.setText(f'共 {b-a:.2f} 秒')
        if emit:
            self.edit_edge=edge
            try:self.changed.emit(a,0 if b==self.total else b)
            finally:self.edit_edge=None

    def tick(self,t):
        self.position=max(0.0,min(self.total,t))
        self.bar.position=self.position/self.total if self.total else 0.0
        self.timecode.setText(f'{self.position:.2f} 秒')
        self.bar.update()
