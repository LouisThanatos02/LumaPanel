"""Round panel preview. Grid and framing controls never enter media.View or exported content."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget
import media

MINT='#62e3cb'
CENTER=Qt.AlignmentFlag.AlignCenter


def paint_frame(p,clip,view,frame,radius,mask=None):
    """Draw around the current origin in 480 px panel coordinates, regardless of frame size."""
    p.save()
    if mask is not None:p.setClipPath(mask)
    p.scale(radius/240,radius/240)
    x,y,iw,ih=view.rect(clip)
    p.translate(x+iw/2-240,y+ih/2-240)
    p.rotate(view.angle)
    if view.angle%180:iw,ih=ih,iw
    p.drawImage(QRectF(-iw/2,-ih/2,iw,ih),frame)
    p.restore()


class Preview(QWidget):
    browse=Signal()
    adjust=Signal(int)
    moved=Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(325,228)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self._clip=None
        self._wheel_anchor=None
        self.frame=QImage()
        self.view=media.View()
        self.origin=None
        self.hovering=False
        self.grid_button=self._tool('格線','切換構圖格線。只在編輯時顯示，不會投放到面板。')
        self.center_button=self._tool('置中','保留目前的縮放與旋轉，將畫面移回中心。')
        self.grid_button.setCheckable(True)
        self.grid_button.toggled.connect(self._toggle_grid)
        self.center_button.clicked.connect(self.center_view)
        self.setAccessibleName('圓形預覽')
        self.setAccessibleDescription('點一下後用方向鍵微移 1 像素，按住 Shift 移動 10 像素。')
        self.setCursor(Qt.PointingHandCursor)

    def _tool(self,title,tip):
        button=QPushButton(title,self)
        button.setToolTip(tip)
        button.setAccessibleDescription(tip)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet("""
            QPushButton {font-size:13px;padding:0;border-radius:8px;color:#c0d1dd;
                         background:#192531;border:1px solid #344759;}
            QPushButton:hover, QPushButton:focus {color:#eafaf8;border:1px solid #75cabc;}
            QPushButton:checked {color:#82f2dc;background:#193d40;border:1px solid #54ccb9;}
        """)
        button.setFixedSize(56,30)
        button.hide()
        return button

    @property
    def clip(self):
        return self._clip

    @clip.setter
    def clip(self,value):
        self._clip=value
        self._sync_tools()

    def _sync_tools(self):
        edit=self.clip is not None and self.isEnabled()
        self.grid_button.setVisible(edit)
        self.center_button.setVisible(edit)
        self.setFocusPolicy(Qt.StrongFocus if edit else Qt.NoFocus)
        if not edit:
            self.origin=None
            self._wheel_anchor=None
        self.update()

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.EnabledChange:self._sync_tools()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.grid_button.move(6,6)
        self.center_button.move(self.width()-self.center_button.width()-6,6)

    def _toggle_grid(self):
        self.setFocus(Qt.OtherFocusReason)
        self.update()

    def center_view(self):
        if not self.clip or not self.isEnabled():return
        self.setFocus(Qt.OtherFocusReason)
        self._position(0,0)

    def _position(self,x,y):
        v=self.view
        before=(v.x,v.y)
        v.x,v.y=x,y
        v.rect(self.clip)
        if before!=(v.x,v.y):
            self.moved.emit()
            self.update()

    def radius(self):
        return min(self.width(),self.height())/2-36

    def _grid(self,p,path,r):
        # A light stroke over a dark hairline remains legible on either background.
        p.save()
        p.setClipPath(path)
        lines=QPainterPath()
        for d in (-r/3,r/3):
            lines.moveTo(d,-r)
            lines.lineTo(d,r)
            lines.moveTo(-r,d)
            lines.lineTo(r,d)
        lines.moveTo(-6,0)
        lines.lineTo(6,0)
        lines.moveTo(0,-6)
        lines.lineTo(0,6)
        for color,width in ((QColor(8,17,24,140),2.4),(QColor(240,255,252,205),1.0)):
            p.setPen(QPen(color,width))
            p.drawPath(lines)
        p.restore()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        w,h=self.width(),self.height()
        p.translate(w/2,h/2)
        r=self.radius()
        p.setPen(QPen(QColor('#26313e'),1.5))
        for x in range(0,int(w/2),20):
            for y in range(0,int(h/2),20):
                if x*x+y*y>(r+26)**2:
                    for sx,sy in [(1,1),(-1,-1),(1,-1),(-1,1)]:
                        p.drawPoint(sx*x,sy*y)
        for i in range(120):
            major=i%10==0
            p.setPen(QPen(QColor('#71cabb' if major else '#394957'),2 if major else 1))
            p.drawLine(QPointF(0,-r-12),QPointF(0,-r-(22 if major else 16)))
            p.rotate(3)
        path=QPainterPath()
        path.addEllipse(QPointF(0,0),r,r)
        p.fillPath(path,QColor('#000000'))
        if self.clip:
            paint_frame(p,self.clip,self.view,self.frame,r,path)
            if self.isEnabled() and self.grid_button.isChecked():self._grid(p,path,r)
        else:
            grad=QRadialGradient(0,-r*.8,r*2)
            grad.setColorAt(0,QColor('#1d4047'))
            grad.setColorAt(1,QColor('#131e2b'))
            p.fillPath(path,grad)
            p.setPen(QPen(QColor(MINT),2.7,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
            p.drawRoundedRect(QRectF(-28,-74,56,45),8,8)
            p.drawEllipse(QPointF(13,-61),4,4)
            p.drawPolyline([QPointF(-27,-41),QPointF(-12,-57),QPointF(3,-42),QPointF(10,-49),QPointF(27,-34)])
            p.setFont(QFont('Microsoft JhengHei UI',15,QFont.Bold))
            p.setPen(QColor('#ecf8fc'))
            p.drawText(QRectF(-r,-10,2*r,38),CENTER,'放開以載入' if self.hovering else '將素材拖到這裡')
            p.setFont(QFont('Microsoft JhengHei UI',10))
            p.setPen(QColor('#a9becf'))
            p.drawText(QRectF(-r,32,2*r,28),CENTER,'圖片、GIF、影片或資料夾')
            p.setPen(QColor(MINT))
            p.drawText(QRectF(-r,64,2*r,26),CENTER,'或點一下選擇檔案')
        focused=self.isEnabled() and self.hasFocus()
        p.setPen(QPen(QColor(MINT if focused or self.hovering or not self.clip else '#60788b'),
                      3 if self.hovering else 2 if focused else 1.4))
        p.drawPath(path)
        p.end()

    def mousePressEvent(self,e):
        if not self.isEnabled() or e.button()!=Qt.LeftButton:return
        if not self.clip:self.browse.emit()
        else:
            self.setFocus(Qt.MouseFocusReason)
            self.origin=e.position()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self,e):
        if self.isEnabled() and self.origin is not None and self.clip:
            delta=(e.position()-self.origin)*(240/self.radius())
            self.origin=e.position()
            self._position(self.view.x+delta.x(),self.view.y+delta.y())

    def mouseReleaseEvent(self,e):
        self.origin=None
        self.setCursor(Qt.OpenHandCursor if self.clip else Qt.PointingHandCursor)

    def wheelEvent(self,e):
        dy=e.angleDelta().y() or e.pixelDelta().y()
        if not self.clip or not self.isEnabled() or not dy:
            e.ignore()
            return
        e.accept()
        point=e.position()-QPointF(self.width()/2,self.height()/2)
        if QPointF.dotProduct(point,point)<=self.radius()**2:
            self._wheel_anchor=point*(240/self.radius())
        try:
            self.adjust.emit((5 if dy>0 else -5)*max(1,round(abs(dy)/120)))
        finally:self._wheel_anchor=None

    def zoom_to(self,n):
        """The zoom slider calls this synchronously for wheel and slider input."""
        if not self.clip:return
        v=self.view
        anchor=self._wheel_anchor
        if anchor is not None:
            # Work in the rotated panel coordinates used by View.rect and the encoder.
            _,_,w,h=v.rect(self.clip)
            old_x,old_y=v.x,v.y
        v.zoom=max(media.ZOOM_MIN,min(media.ZOOM_MAX,int(n)))
        if anchor is not None:
            _,_,nw,nh=v.rect(self.clip)
            v.x=round(anchor.x()+(old_x-anchor.x())*nw/w,10)
            v.y=round(anchor.y()+(old_y-anchor.y())*nh/h,10)
        v.rect(self.clip)
        self.update()

    @staticmethod
    def _nudge(edge,length,pixels,current):
        # The rounded edge is what the encoder will crop. Avoid spurious history at limits.
        span=480-length
        dest=max(min(0,span),min(max(0,span),edge+pixels))
        if dest==edge:return current
        if dest==round(span/2):return 0
        return dest-span/2

    def keyPressEvent(self,e):
        directions={Qt.Key_Left:(-1,0),Qt.Key_Right:(1,0),Qt.Key_Up:(0,-1),Qt.Key_Down:(0,1)}
        if (not self.clip or not self.isEnabled() or not self.hasFocus() or e.key() not in directions
                or e.modifiers() not in (Qt.NoModifier,Qt.ShiftModifier)):
            return super().keyPressEvent(e)
        e.accept()
        dx,dy=directions[e.key()]
        step=10 if e.modifiers()==Qt.ShiftModifier else 1
        # Move the actual rounded image edge. Odd sizes otherwise skip every other step.
        x,y,w,h=self.view.rect(self.clip)
        next_x=self._nudge(x,w,dx*step,self.view.x)
        next_y=self._nudge(y,h,dy*step,self.view.y)
        self._position(next_x,next_y)
