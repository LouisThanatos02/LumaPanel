"""Arrange reusable local shelf items without touching media or the device."""
from html import escape
from PySide6.QtCore import QSize,Qt,QSignalBlocker,Signal
from PySide6.QtGui import QColor,QFontMetrics,QKeySequence,QPainter,QPen,QShortcut
from PySide6.QtWidgets import (QFrame,QHBoxLayout,QLineEdit,QListWidget,QSpinBox,
                               QStyle,QStyledItemDelegate,QVBoxLayout,QWidget)
from cliptrack import ClipTrack
from review_ui import FPS,clock
from shelf_ui import _Item,_Row,_button,_info,_label


LIMIT=24
DEFAULT_HOLD=5

_STYLE="""
QPushButton {padding:6px 12px;border-radius:9px;}
QPushButton#join {background:#20443f;border-color:#387a70;color:#8ef7e1;}
QPushButton#join:hover {background:#285b53;border-color:#63e5cb;}
QPushButton#join:disabled {background:#222d39;color:#8191a3;border-color:#2a3746;}
QPushButton#uniform {font-size:14px;}
QPushButton#step {font:600 17px "Segoe UI";padding:0px;border-radius:7px;}
QSpinBox {background:#101b27;border:1px solid #3a5065;border-radius:8px;
          padding:5px 4px;color:#edfaf8;selection-background-color:#316d72;}
QSpinBox:focus {border-color:#61d6c2;}
QSpinBox:disabled {color:#8191a3;background:#1b2634;border-color:#2a3949;}
QFrame#holdBox {background:#192532;border:1px solid #304151;border-radius:12px;}
"""


class _Part(_Item):
    """A separate hold for each occurrence, including repeats of one file."""
    def __init__(self,entry):
        super().__init__(entry)
        self.entry=entry
        self.hold=DEFAULT_HOLD
        self.setFlags(self.flags()&~(Qt.ItemIsDropEnabled|Qt.ItemIsDragEnabled))
        self.setToolTip(f'<b>{escape(entry.name)}</b><br>拖曳調整順序，或按 Ctrl + ↑ / ↓。')

    def frames(self):
        return self.entry.frames if self.entry.suffix=='.mp4' else self.hold*FPS


class _Source(QListWidget):
    addRequested=Signal()

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Return,Qt.Key_Enter):
            if not event.isAutoRepeat():self.addRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _OrderRow(QStyledItemDelegate):
    def sizeHint(self,option,index):return QSize(260,50)

    def paint(self,p,option,index):
        r=option.rect.adjusted(1,2,-2,-2)
        selected=bool(option.state & QStyle.State_Selected)
        hover=bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor('#183d40' if selected else '#223243' if hover else '#1a2532'))
        p.setPen(QPen(QColor('#63dfc8' if selected else '#304052'),1))
        p.drawRoundedRect(r,10,10)
        font=option.font
        font.setPixelSize(13)
        p.setFont(font)
        p.setPen(QColor('#83f0dc' if selected else '#9db3c7'))
        p.drawText(r.left()+4,r.top(),30,r.height(),Qt.AlignCenter,f'{index.row()+1:02}')
        index.data(Qt.DecorationRole).paint(p,r.left()+36,r.top()+5,36,36)
        meta=index.data(Qt.UserRole+2)
        width=QFontMetrics(font).horizontalAdvance(meta)+3
        p.setPen(QColor('#b5d2db'))
        p.drawText(r.right()-width-10,r.top(),width,r.height(),Qt.AlignRight|Qt.AlignVCenter,meta)
        font.setPixelSize(15)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor('#ebf8fc'))
        available=max(1,r.width()-width-107)
        name=QFontMetrics(font).elidedText(index.data(),Qt.ElideMiddle,available)
        p.drawText(r.left()+82,r.top(),available,r.height(),Qt.AlignLeft|Qt.AlignVCenter,name)
        p.restore()


class _Order(ClipTrack):
    """Reuse the playlist's cancellable drag gesture on a vertical axis."""
    removeRequested=Signal()

    def __init__(self):
        super().__init__()
        self.setAccessibleName('輪播順序，可拖曳調整')
        self.setItemDelegate(_OrderRow(self))

    def keyPressEvent(self,event):
        if self.source<0 and self.currentRow()>=0:
            key=event.key()
            if event.modifiers()==Qt.ControlModifier and key in (Qt.Key_Up,Qt.Key_Down):
                row=self.currentRow()
                self.moveRequested.emit(row,row+(-1 if key==Qt.Key_Up else 1))
                event.accept()
                return
            if event.modifiers()==Qt.NoModifier and key in (Qt.Key_Delete,Qt.Key_Backspace):
                if not event.isAutoRepeat():self.removeRequested.emit()
                event.accept()
                return
        super().keyPressEvent(event)

    def locate(self,pos):
        self.pointer=pos
        self.slot=None
        self.speed=0
        if self.viewport().rect().contains(pos):
            y=pos.y()
            self.slot=next((i for i in range(self.count())
                            if y<self.visualItemRect(self.item(i)).center().y()),self.count())
            edge=24
            self.speed=min(0,y-edge)+max(0,y+edge+1-self.viewport().height())
        bar=self.verticalScrollBar()
        if ((self.speed<0 and bar.value()>bar.minimum()) or
                (self.speed>0 and bar.value()<bar.maximum())):
            if not self.edge_timer.isActive():self.edge_timer.start()
        else:self.edge_timer.stop()
        self.viewport().update()

    def scroll_edge(self):
        if not self.dragging:return
        bar=self.verticalScrollBar()
        bar.setValue(bar.value()+self.speed)
        self.locate(self.pointer)

    def paintEvent(self,event):
        QListWidget.paintEvent(self,event)
        if self.slot is None or not self.count():return
        if self.slot<self.count():y=self.visualItemRect(self.item(self.slot)).top()
        else:y=self.visualItemRect(self.item(self.count()-1)).bottom()
        y=max(2,min(self.viewport().height()-3,y))
        with QPainter(self.viewport()) as p:
            p.setPen(QPen(QColor('#7ff5db'),3,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(5,y,self.viewport().width()-6,y)


class MixEditor(QWidget):
    changed=Signal()

    def __init__(self,entries,initial=None,parent=None):
        super().__init__(parent)
        self.setStyleSheet(_STYLE)
        self._entries={e.digest:e for e in entries}
        layout=QHBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(16)
        left,right=QVBoxLayout(),QVBoxLayout()
        for column,stretch in ((left,43),(right,57)):
            column.setSpacing(8)
            layout.addLayout(column,stretch)

        find=QHBoxLayout()
        self.search=QLineEdit()
        self.search.setPlaceholderText('搜尋收藏名稱')
        self.search.setAccessibleName('搜尋收藏名稱')
        self.search.setClearButtonEnabled(True)
        self.search.setEnabled(bool(self._entries))
        self.add=_button('加入 →',self._add_selected,'join')
        self.add.setToolTip('加入輪播末尾，同一份收藏可重複加入。')
        find.addWidget(self.search,1)
        find.addWidget(self.add)
        left.addLayout(find)
        self.source=_Source()
        self.source.setAccessibleName('可加入的收藏')
        self.source.setItemDelegate(_Row(self.source))
        self.source.setMinimumWidth(280)
        self.no_source=self._placeholder(left,self.source,'')
        self.status=_label('','muted',True)
        self.status.setFixedHeight(52)
        self.status.setWordWrap(True)
        left.addWidget(self.status)

        actions=QHBoxLayout()
        self.summary=_label('','teal',True)
        self.summary.setAccessibleName('項目數和輪播總時長')
        self.up=_button('上移',lambda:self._shift(-1))
        self.down=_button('下移',lambda:self._shift(1))
        self.remove=_button('移除',self._remove,'danger')
        self.up.setToolTip('將選取的項目上移一格（Ctrl + ↑）')
        self.down.setToolTip('將選取的項目下移一格（Ctrl + ↓）')
        self.remove.setToolTip('只從輪播移除，保留原收藏（Delete）。')
        actions.addWidget(self.summary,1)
        for b in (self.up,self.down,self.remove):actions.addWidget(b)
        right.addLayout(actions)
        for w in (self.search,self.add,self.up,self.down,self.remove):w.setFixedHeight(37)
        self.queue=_Order()
        self.queue.setMinimumWidth(385)
        self.no_queue=self._placeholder(right,self.queue,'從左側加入 2 到 24 項收藏\n可混用圖片和影片。')
        for view in (self.source,self.queue):
            view.setMouseTracking(True)
            view.setUniformItemSizes(True)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            view.setVerticalScrollMode(QListWidget.ScrollPerPixel)

        group=QFrame()
        group.setObjectName('holdBox')
        group.setFixedHeight(52)
        options=QHBoxLayout(group)
        options.setContentsMargins(12,6,10,6)
        self.hold_title=_label('圖片停留','muted')
        self.hold=QSpinBox()
        self.hold.setRange(1,60)
        self.hold.setSuffix(' 秒')
        self.hold.setValue(DEFAULT_HOLD)
        self.hold.setKeyboardTracking(False)
        self.hold.setButtonSymbols(QSpinBox.NoButtons)
        self.hold.setAlignment(Qt.AlignCenter)
        self.hold.setFixedSize(66,34)
        self.hold.setAccessibleName('目前圖片停留秒數')
        self.hold.setToolTip('每張圖片可分別停留 1 到 60 秒。影片固定使用原長。')
        self.less=_button('−',self.hold.stepDown,'step')
        self.more=_button('+',self.hold.stepUp,'step')
        for b,tip in ((self.less,'減少 1 秒'),(self.more,'增加 1 秒')):
            b.setFixedSize(30,34)
            b.setAccessibleName(tip)
            b.setToolTip(tip)
            b.setAutoRepeat(True)
        self.uniform=_button('套用到所有圖片',self._apply_all,'uniform')
        self.uniform.setToolTip('將這張圖片的秒數套用到輪播中的其他圖片，保留影片原長。')
        options.addWidget(self.hold_title)
        options.addWidget(self.less)
        options.addWidget(self.hold)
        options.addWidget(self.more)
        options.addStretch()
        options.addWidget(self.uniform)
        right.addWidget(group)

        for e in self._entries.values():
            item=_Item(e)
            item.setData(Qt.UserRole+1,'已釘選' if e.pinned else '')
            item.setData(Qt.UserRole+2,_info(e))
            item.setToolTip(f'<b>{escape(e.name)}</b><br>連按兩下加入輪播。')
            self.source.addItem(item)
            if initial and e.digest==initial.digest:self.source.setCurrentItem(item)

        self.find=QShortcut(QKeySequence.Find,self)
        self.find.setContext(Qt.WidgetWithChildrenShortcut)
        self.find.activated.connect(self.search.setFocus)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._add_selected)
        self.source.itemDoubleClicked.connect(self._add_selected)
        self.source.addRequested.connect(self._add_selected)
        self.source.currentRowChanged.connect(self._enable_add)
        self.queue.currentRowChanged.connect(self._select)
        self.queue.moveRequested.connect(self._move)
        self.queue.removeRequested.connect(self._remove)
        self.hold.valueChanged.connect(self._duration)
        self._filter()
        if initial:self.add_entry(initial)
        else:self._refresh()

    @staticmethod
    def _placeholder(column,view,text):
        column.addWidget(view,1)
        empty=_label(text,'muted')
        empty.setAlignment(Qt.AlignCenter)
        empty.setWordWrap(True)
        empty.setStyleSheet('background:#18222e;border:1px solid #304051;border-radius:13px;')
        column.addWidget(empty,1)
        return empty

    def rows(self):
        return tuple((self.queue.item(i).entry,self.queue.item(i).hold) for i in range(self.queue.count()))

    def replace_rows(self,rows,selected=0):
        """Restore a complete sequence as one edit, including repeated entries."""
        rows=tuple(rows)
        if len(rows)>LIMIT:raise ValueError('輪播最多 24 項。')
        parts=[]
        for entry,hold in rows:
            if type(hold) is not int or not 1<=hold<=60:
                raise ValueError('圖片停留秒數必須介於 1 到 60。')
            part=_Part(entry)
            part.hold=hold
            parts.append(part)
        current=min(max(0,selected),len(parts)-1)
        self.queue.cancel_gesture()
        with QSignalBlocker(self.queue):
            self.queue.clear()
            for part in parts:self.queue.addItem(part)
            self.queue.setCurrentRow(current)
        self._edited()

    def _filter(self):
        terms=self.search.text().casefold().split()
        first=None
        with QSignalBlocker(self.source):
            for i in range(self.source.count()):
                item=self.source.item(i)
                show=all(t in item.text().casefold() for t in terms)
                item.setHidden(not show)
                if show and first is None:first=item
            current=self.source.currentItem()
            if current is None or current.isHidden():self.source.setCurrentItem(first)
        self.no_source.setText('沒有符合的收藏\n試試其他名稱。' if self._entries else '還沒有收藏。')
        self.no_source.setVisible(first is None)
        self.source.setVisible(first is not None)
        if self.source.currentItem():self.source.scrollToItem(self.source.currentItem())
        self._enable_add()

    def _enable_add(self):
        source=self.source.currentItem()
        self.add.setEnabled(source is not None and not source.isHidden() and self.queue.count()<LIMIT)

    def _add_selected(self):
        source=self.source.currentItem()
        if source and not source.isHidden():self.add_entry(self._entries[source.data(Qt.UserRole)])

    def add_entry(self,entry):
        if self.queue.count()>=LIMIT:
            self.set_error('輪播最多 24 項。請先移除一項再加入。')
            return False
        self.queue.cancel_gesture()
        with QSignalBlocker(self.queue):
            self.queue.addItem(_Part(entry))
            self.queue.setCurrentRow(self.queue.count()-1)
        self._edited()
        return True

    def _shift(self,delta):
        index=self.queue.currentRow()
        self._move(index,index+delta)

    def _move(self,old,new):
        count=self.queue.count()
        if not (0<=old<count and 0<=new<count) or old==new:return
        self.queue.cancel_gesture()
        with QSignalBlocker(self.queue):
            self.queue.insertItem(new,self.queue.takeItem(old))
            self.queue.setCurrentRow(new)
        self._edited()

    def _remove(self):
        current=self.queue.currentRow()
        if current<0:return
        self.queue.cancel_gesture()
        with QSignalBlocker(self.queue):
            self.queue.takeItem(current)
            self.queue.setCurrentRow(min(current,self.queue.count()-1))
        self._edited()

    def _duration(self,seconds):
        item=self.queue.currentItem()
        if item and item.entry.suffix=='.png' and item.hold!=seconds:
            item.hold=seconds
            self._edited()

    def _apply_all(self):
        selected=self.queue.currentItem()
        if not selected or selected.entry.suffix!='.png':return
        count=0
        for i in range(self.queue.count()):
            item=self.queue.item(i)
            if item.entry.suffix=='.png' and item.hold!=selected.hold:
                item.hold=selected.hold
                count+=1
        if count:
            self._edited()
            self._note(f'已將所有圖片統一為 {selected.hold} 秒，影片長度不變。')

    def _select(self):
        index=self.queue.currentRow()
        item=self.queue.currentItem()
        still=bool(item and item.entry.suffix=='.png')
        self.up.setEnabled(index>0)
        self.down.setEnabled(0<=index<self.queue.count()-1)
        self.remove.setEnabled(index>=0)
        self.hold.setEnabled(still)
        with QSignalBlocker(self.hold):self.hold.setValue(item.hold if still else DEFAULT_HOLD)
        self.less.setEnabled(still and item.hold>1)
        self.more.setEnabled(still and item.hold<60)
        # Shrink the video note before showing inputs to avoid expanding a small parent dialog.
        if still or not item:self.hold_title.setText('圖片停留')
        for w in (self.less,self.hold,self.more):w.setVisible(still or not item)
        if item and not still:self.hold_title.setText('影片保留原長　'+clock(item.frames()))
        self.uniform.setEnabled(still and any(e.suffix=='.png' and h!=item.hold for e,h in self.rows()))

    def _note(self,text,error=False):
        self.status.setStyleSheet('color:#ffbeaa;' if error else '')
        self.status.setToolTip(escape(text))
        if error:
            metrics=self.status.fontMetrics()
            width=max(235,self.status.width()-10)
            text=' '.join(text.split())
            if metrics.horizontalAdvance(text)>width:
                first=metrics.elidedText(text,Qt.ElideRight,width).removesuffix('…')
                text=first+'\n'+metrics.elidedText(text[len(first):].lstrip(),Qt.ElideRight,width)
        self.status.setText(text)

    def set_error(self,text):
        if text:self._note(text,True)
        else:self._help()

    def _help(self):
        if self.queue.count()>=LIMIT:self._note('已加入 24 項。要加入其他收藏，請先移除一項。')
        else:self._note('連按兩下可重複加入收藏。\n拖曳右側項目調整播放順序。')

    def _refresh(self):
        n=self.queue.count()
        self.no_queue.setVisible(not n)
        self.queue.setVisible(bool(n))
        frames=0
        for i in range(n):
            item=self.queue.item(i)
            frames+=item.frames()
            text=f'圖片　{item.hold} 秒' if item.entry.suffix=='.png' else '影片　'+clock(item.frames())
            item.setData(Qt.UserRole+2,text)
            item.setData(Qt.AccessibleDescriptionRole,text)
        self.summary.setText(f'{n} / {LIMIT} 項　·　{clock(frames)}')
        self.summary.setToolTip(f'總長 {clock(frames)}，共 {frames} 幀（每秒 {FPS} 幀）。')
        self._select()
        self._enable_add()
        self._help()
        if n:self.queue.scrollToItem(self.queue.currentItem())

    def _edited(self):
        self._refresh()
        self.changed.emit()
