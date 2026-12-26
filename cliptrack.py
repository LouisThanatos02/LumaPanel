"""Horizontal playlist strip. Only a completed gesture requests a model edit."""
from PySide6.QtCore import Qt,QEvent,QTimer,Signal
from PySide6.QtGui import QColor,QPainter,QPen
from PySide6.QtWidgets import QApplication,QListWidget


class ClipTrack(QListWidget):
    moveRequested=Signal(int,int)
    reviewRequested=Signal(int)

    def __init__(self):
        super().__init__()
        # The main window still owns file drops. This view never uses Qt's
        # internal move, which would change the display without updating items.
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.setDragEnabled(False)
        self.setAccessibleName('輪播素材，可拖曳排序')
        self.reviewing=False
        self.source=-1
        self.dragging=False
        self.slot=None
        self.edge_timer=QTimer(self)
        self.edge_timer.setInterval(30)
        self.edge_timer.timeout.connect(self.scroll_edge)
        self.model().modelAboutToBeReset.connect(self.cancel_gesture)

    def set_review(self,value):
        if value==self.reviewing:return
        self.cancel_gesture()
        self.reviewing=value
        self.setAccessibleName('試播素材，選擇項目可跳轉' if value else '輪播素材，可拖曳排序')
        self.setToolTip('點選縮圖跳至段首。' if value else '拖曳縮圖調整順序，按右鍵複製或移除。')
        if value:self.viewport().setCursor(Qt.PointingHandCursor)
        else:self.viewport().unsetCursor()

    def cancel_gesture(self):
        self.edge_timer.stop()
        self.source=-1
        self.slot=None
        if self.dragging:
            self.dragging=False
            self.viewport().unsetCursor()
            self.viewport().update()

    def changeEvent(self,event):
        if event.type()==QEvent.EnabledChange and not self.isEnabled():
            self.cancel_gesture()
        super().changeEvent(event)

    def hideEvent(self,event):
        self.cancel_gesture()
        super().hideEvent(event)

    def focusOutEvent(self,event):
        self.cancel_gesture()
        super().focusOutEvent(event)

    def keyPressEvent(self,event):
        if self.source>=0:
            self.cancel_gesture()
            if event.key()==Qt.Key_Escape:
                event.accept()
                return
        super().keyPressEvent(event)

    def mousePressEvent(self,event):
        self.cancel_gesture()
        pos=event.position().toPoint()
        index=self.indexAt(pos)
        if self.reviewing:
            if event.button()==Qt.LeftButton and index.isValid() and self.isEnabled():
                self.setFocus(Qt.MouseFocusReason)
                self.reviewRequested.emit(index.row())
            event.accept()
            return
        if event.button()==Qt.LeftButton and index.isValid() and self.isEnabled():
            self.setFocus(Qt.MouseFocusReason)
            self.setCurrentRow(index.row())
            self.source=index.row()
            self.anchor=pos
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self.reviewing and event.buttons():return
        if self.source<0:
            super().mouseMoveEvent(event)
            return
        if not event.buttons() & Qt.LeftButton:
            self.cancel_gesture()
            return
        pos=event.position().toPoint()
        if not self.dragging and (pos-self.anchor).manhattanLength()>=QApplication.startDragDistance():
            self.dragging=True
            self.viewport().setCursor(Qt.ClosedHandCursor)
        if self.dragging:self.locate(pos)
        event.accept()

    def locate(self,pos):
        self.pointer=pos
        self.slot=None
        self.speed=0
        if self.viewport().rect().contains(pos):
            x=pos.x()
            self.slot=next((i for i in range(self.count())
                            if x<self.visualItemRect(self.item(i)).center().x()),self.count())
            # Keep scrolling while the pointer rests at a horizontal edge.
            edge=32
            self.speed=min(0,x-edge)+max(0,x+edge+1-self.viewport().width())
        bar=self.horizontalScrollBar()
        if ((self.speed<0 and bar.value()>bar.minimum()) or
                (self.speed>0 and bar.value()<bar.maximum())):
            if not self.edge_timer.isActive():self.edge_timer.start()
        else:self.edge_timer.stop()
        self.viewport().update()

    def scroll_edge(self):
        if not self.dragging:return
        bar=self.horizontalScrollBar()
        bar.setValue(bar.value()+self.speed)
        self.locate(self.pointer)

    def mouseReleaseEvent(self,event):
        if self.reviewing:return
        if self.source<0 or event.button()!=Qt.LeftButton:
            super().mouseReleaseEvent(event)
            return
        if self.dragging:self.locate(event.position().toPoint())
        source,slot=self.source,self.slot
        self.cancel_gesture()
        if slot is not None and self.isEnabled() and self.currentRow()==source:
            target=slot-int(slot>source)
            if source!=target:self.moveRequested.emit(source,target)
        event.accept()

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.slot is None or not self.count():return
        if self.slot<self.count():
            x=self.visualItemRect(self.item(self.slot)).left()-self.spacing()
        else:
            x=self.visualItemRect(self.item(self.count()-1)).right()+self.spacing()
        x=max(3,min(self.viewport().width()-4,x))
        painter=QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#7ff5db'),3,Qt.SolidLine,Qt.RoundCap))
        painter.drawLine(x,4,x,self.viewport().height()-6)
        painter.end()
