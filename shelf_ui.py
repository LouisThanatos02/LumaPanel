"""Manage the local collection. Media reads and device commands are delegated."""
from html import escape
from PySide6.QtCore import Qt,QRectF,QSize,Signal,QSignalBlocker
from PySide6.QtGui import QColor,QFontMetrics,QIcon,QPainter,QPainterPath,QPen,QPixmap,QKeySequence,QShortcut
from PySide6.QtWidgets import (QCheckBox,QDialog,QFrame,QHBoxLayout,QLabel,QLineEdit,QListWidget,
                               QListWidgetItem,QPushButton,QSizePolicy,QStackedWidget,
                               QStyle,QStyledItemDelegate,QVBoxLayout)
import capacity
from shelf import clean_name
from shelf_preview import ShelfPreview


_STYLE="""
QDialog#collection {background:#10161f;}
QFrame#viewBox {background:#18222e;border:1px solid #304051;border-radius:16px;}
QLineEdit {background:#182432;border:1px solid #384b60;border-radius:9px;
           padding:7px 11px;color:#f1f7f9;selection-background-color:#316d72;}
QLineEdit:focus {border-color:#61d6c2;}
QCheckBox {spacing:9px;color:#dce9f3;}
QCheckBox::indicator {width:16px;height:16px;}
QCheckBox::indicator:unchecked {background:#202e40;border:1px solid #829aac;border-radius:4px;}
QCheckBox::indicator:unchecked:hover {border-color:#62e3cb;}
QCheckBox:checked {color:#80ebd5;}
QPushButton {padding:8px 12px;}
QPushButton#danger {color:#ffbdaf;background:#36282c;border-color:#714448;}
QPushButton#danger:hover {color:#ffe7e1;background:#5a3034;}
QPushButton#danger:disabled {color:#907a7e;background:#28252d;border-color:#39343c;}
QListWidget {background:transparent;border:0;outline:none;}
QScrollBar:vertical {width:6px;background:#1a2735;border-radius:3px;}
QScrollBar::handle:vertical {background:#55778a;border-radius:3px;min-height:26px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
"""


def _label(text='',kind='muted',flex=False):
    label=QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setObjectName(kind)
    if flex:label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
    return label


def _button(text,action,style=''):
    button=QPushButton(text)
    button.setObjectName(style)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(action)
    return button


def _dialog(dialog,title):
    dialog.setObjectName('collection')
    dialog.setWindowTitle(title)
    dialog.setStyleSheet(_STYLE)
    layout=QVBoxLayout(dialog)
    layout.setContentsMargins(20,18,20,18)
    layout.setSpacing(12)
    return layout


class NameDialog(QDialog):
    def __init__(self,parent,title,initial,*,with_pin=False):
        super().__init__(parent)
        layout=_dialog(self,title)
        layout.addWidget(_label(title,'head'))
        if title!='重新命名':
            layout.addWidget(_label('只保存 480 × 480 成品和封面。\n不複製原檔，也不會自動投放。'))
        self.input=QLineEdit(initial)
        self.input.setPlaceholderText('輸入收藏名稱，最多 40 個字')
        self.input.setAccessibleName('收藏名稱')
        self.input.selectAll()
        layout.addWidget(self.input)
        hints=QHBoxLayout()
        self.error=_label('','error',True)
        hints.addWidget(self.error,1)
        self.count=_label()
        self.count.setMinimumWidth(self.count.fontMetrics().horizontalAdvance('32767 / 40')+6)
        self.count.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        hints.addWidget(self.count)
        layout.addLayout(hints)
        if with_pin:
            self.pin=QCheckBox('同時釘選，方便從系統匣投放')
            self.pin.setToolTip('系統匣顯示前 8 項釘選收藏。未勾選時，已釘選的收藏仍會保留原狀。')
            layout.addWidget(self.pin)
        actions=QHBoxLayout()
        actions.addStretch()
        self.cancel=_button('取消',self.reject)
        actions.addWidget(self.cancel)
        self.confirm=_button('確定',self.accept,'cast')
        self.confirm.setMinimumSize(100,40)
        self.confirm.setDefault(True)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)
        self.input.textChanged.connect(self.validate)
        self.validate()
        self.resize(420,self.sizeHint().height())

    def validate(self):
        raw=self.input.text()
        self.count.setText(f'{len(raw.strip())} / 40')
        try:
            self.value=clean_name(raw)
            self.error.clear()
        except ValueError as exc:
            self.value=None
            self.error.setText(str(exc))
        self.confirm.setEnabled(self.value is not None)

    def accept(self):
        self.validate()
        if self.value is not None:super().accept()


def ask_name(parent,title,initial):
    dialog=NameDialog(parent,title,initial)
    try:return dialog.value if dialog.exec()==QDialog.Accepted else None
    finally:dialog.deleteLater()


def ask_favorite(parent,initial):
    dialog=NameDialog(parent,'加入收藏',initial,with_pin=True)
    try:
        if dialog.exec()==QDialog.Accepted:return dialog.value,dialog.pin.isChecked()
    finally:dialog.deleteLater()


class RemoveDialog(QDialog):
    def __init__(self,parent,entry,active):
        super().__init__(parent)
        self.entry=entry
        layout=_dialog(self,'移除收藏')
        layout.addWidget(_label('要移除這份收藏嗎？','head'))
        name=_label(entry.name,'teal')
        name.setWordWrap(True)
        layout.addWidget(name)
        self.detail=_label()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.set_active(active)
        actions=QHBoxLayout()
        actions.addStretch()
        self.cancel=_button('取消',self.reject)
        self.cancel.setDefault(True)
        self.cancel.setFocus()
        actions.addWidget(self.cancel)
        self.confirm=_button('移除本機副本',self.accept,'danger')
        actions.addWidget(self.confirm)
        layout.addLayout(actions)
        self.resize(424,self.sizeHint().height())

    def set_active(self,active):
        self.detail.setText('只移除本機收藏。原始素材與另存的成品都會保留。'
                            +('\n面板會繼續播放目前的畫面。' if active else ''))


def _info(entry):
    if entry.suffix=='.png':kind='PNG　靜態'
    else:
        seconds=f'{entry.frames/24:.2f}'.rstrip('0').rstrip('.')
        kind=f'MP4　{seconds} 秒'
    return f'{kind}　·　{capacity.size(entry.size)}'


def _cover(data):
    cover=QPixmap()
    cover.loadFromData(data,'PNG')
    circle=QPixmap(96,96)
    circle.fill(Qt.transparent)
    mask=QPainterPath()
    mask.addEllipse(QRectF(.5,.5,95,95))
    with QPainter(circle) as p:
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        p.fillPath(mask,QColor('#080e15'))
        p.setClipPath(mask)
        if not cover.isNull():p.drawPixmap(circle.rect(),cover)
        p.setClipping(False)
        p.setPen(QPen(QColor('#7897a6'),1))
        p.drawPath(mask)
    return QIcon(circle)


class _Item(QListWidgetItem):
    """Decode a circular cover only when the view first requests it."""
    def __init__(self,entry):
        super().__init__(entry.name)
        self._cover_bytes=entry.cover
        self._icon=None
        self.setData(Qt.UserRole,entry.digest)

    def data(self,role):
        if role==Qt.DecorationRole:
            if self._icon is None:self._icon=_cover(self._cover_bytes)
            return self._icon
        return super().data(role)


class _Row(QStyledItemDelegate):
    def sizeHint(self,option,index):return QSize(240,68)

    def paint(self,p,option,index):
        r=option.rect.adjusted(1,2,-2,-2)
        selected=bool(option.state & QStyle.State_Selected)
        hover=bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor('#183d40' if selected else '#223243' if hover else '#1a2532'))
        p.setPen(QPen(QColor('#63dfc8' if selected else '#304052'),1))
        p.drawRoundedRect(r,11,11)
        index.data(Qt.DecorationRole).paint(p,r.left()+10,r.top()+9,46,46)
        left=r.left()+67
        width=r.right()-left-11
        font=option.font
        font.setPixelSize(13)
        p.setFont(font)
        flag=index.data(Qt.UserRole+1)
        if flag:
            p.setPen(QColor('#7af3db' if flag=='投放中' else '#ecd191'))
            p.drawText(left,r.top()+8,width,23,Qt.AlignRight|Qt.AlignVCenter,flag)
            width-=QFontMetrics(font).horizontalAdvance(flag)+10
        p.setPen(QColor('#abc0cf'))
        p.drawText(left,r.top()+33,r.right()-left-7,22,Qt.AlignLeft|Qt.AlignVCenter,index.data(Qt.UserRole+2))
        font.setPixelSize(15)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor('#ebf8fc'))
        name=QFontMetrics(font).elidedText(index.data(),Qt.ElideMiddle,max(1,width))
        p.drawText(left,r.top()+8,width,23,Qt.AlignLeft|Qt.AlignVCenter,name)
        p.restore()


class ShelfDialog(QDialog):
    sendRequested=Signal(object)
    exportRequested=Signal(object)
    mixRequested=Signal(object)

    def __init__(self,library,active_digest=None,parent=None):
        super().__init__(parent)
        self.library=library
        self.active=active_digest.hex() if isinstance(active_digest,bytes) else active_digest
        self.confirm_dialog=None
        self.mix_dialog=None
        self.last_mix=()
        self._shutdown=False
        self._clearing=False
        self._entries={}
        layout=_dialog(self,'我的收藏')
        head=QHBoxLayout()
        head.addWidget(_label('我的收藏','title'))
        head.addSpacing(8)
        self.total=_label('','muted',True)
        head.addWidget(self.total,1)
        self.mix_button=_button('製作輪播…',self.open_mix)
        self.mix_button.setToolTip('用已收藏的圖片和影片編排新輪播，免找原檔。')
        head.addWidget(self.mix_button)
        self.close_button=_button('關閉',self.reject,'text')
        head.addWidget(self.close_button)
        layout.addLayout(head)

        body=QHBoxLayout()
        body.setSpacing(18)
        layout.addLayout(body,1)
        left=QVBoxLayout()
        left.setSpacing(9)
        body.addLayout(left,1)
        filters=QHBoxLayout()
        self.search=QLineEdit()
        self.search.setPlaceholderText('搜尋收藏名稱')
        self.search.setAccessibleName('搜尋收藏名稱')
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search,1)
        self.pinned_only=_button('只看釘選',self.filter_items)
        self.pinned_only.setCheckable(True)
        filters.addWidget(self.pinned_only)
        left.addLayout(filters)
        self.stack=QStackedWidget()
        self.items=QListWidget()
        self.items.setAccessibleName('本機收藏')
        self.items.setItemDelegate(_Row(self.items))
        self.items.setUniformItemSizes(True)
        self.items.setMouseTracking(True)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.items.setMinimumWidth(318)
        self.stack.addWidget(self.items)
        empty=QFrame()
        empty.setObjectName('viewBox')
        box=QVBoxLayout(empty)
        box.addStretch()
        self.empty_title=_label('','head')
        self.empty_detail=_label()
        for line in (self.empty_title,self.empty_detail):
            line.setAlignment(Qt.AlignCenter)
            line.setWordWrap(True)
            box.addWidget(line)
        self.reset_filters=_button('清除篩選',self.clear_filters)
        box.addWidget(self.reset_filters,0,Qt.AlignCenter)
        self.retry=_button('重新讀取',self.reload)
        box.addWidget(self.retry,0,Qt.AlignCenter)
        box.addStretch()
        self.stack.addWidget(empty)
        left.addWidget(self.stack,1)
        management=QHBoxLayout()
        self.pin=_button('釘選',self.toggle_pin)
        self.pin.setToolTip('前 8 項釘選收藏會顯示在系統匣選單。')
        self.rename=_button('改名…',self.rename_entry)
        self.remove=_button('移除…',self.confirm_remove,'danger')
        management.addWidget(self.pin)
        management.addWidget(self.rename)
        management.addStretch()
        management.addWidget(self.remove)
        left.addLayout(management)

        right=QFrame()
        right.setObjectName('viewBox')
        right.setMinimumWidth(316)
        column=QVBoxLayout(right)
        column.setContentsMargins(12,12,12,12)
        column.setSpacing(8)
        self.name=_label('','head',True)
        self.name.setAlignment(Qt.AlignCenter)
        column.addWidget(self.name)
        self.preview=ShelfPreview(library,self)
        self.preview.setMinimumSize(288,290)
        column.addWidget(self.preview,1)
        actions=QHBoxLayout()
        self.export=_button('另存成品…',lambda:self.request(self.exportRequested))
        self.cast=_button('投放',lambda:self.request(self.sendRequested),'cast')
        for button in (self.export,self.cast):
            button.setMinimumHeight(42)
            actions.addWidget(button,1)
        column.addLayout(actions)
        body.addWidget(right,1)
        self.status=_label('','muted',True)
        layout.addWidget(self.status)
        self.items.currentRowChanged.connect(self.selection)
        self.search.textChanged.connect(self.filter_items)
        self.search.returnPressed.connect(self.items.setFocus)
        self.focus_search=QShortcut(QKeySequence.Find,self)
        self.focus_search.activated.connect(self.search.setFocus)
        self.preview.errorOccurred.connect(lambda msg:self.note(msg,True))
        self.resize(784,548)
        self.reload()

    def note(self,text,error=False):
        self.status.setStyleSheet('color:#ffbeaa;' if error else '')
        self.status.setText(self.status.fontMetrics().elidedText(text,Qt.ElideRight,max(420,self.width()-51)))
        self.status.setToolTip(escape(text))

    def current_entry(self):
        row=self.items.currentItem()
        return self._entries.get(row.data(Qt.UserRole)) if row is not None and not row.isHidden() else None

    def _row_labels(self,row,entry):
        active=entry.digest==self.active
        row.setToolTip(f'<b>{escape(entry.name)}</b><br>{_info(entry)}')
        row.setData(Qt.UserRole+1,'投放中' if active else '已釘選' if entry.pinned else '')
        row.setData(Qt.UserRole+2,_info(entry)+('　·　已釘選' if entry.pinned and active else ''))

    def set_active(self,digest):
        """Update device feedback without reloading media or changing the selection."""
        if isinstance(digest,bytes):digest=digest.hex()
        if digest==self.active:return
        previous,self.active=self.active,digest
        for i in range(self.items.count()):
            row=self.items.item(i)
            key=row.data(Qt.UserRole)
            if key in (previous,digest):self._row_labels(row,self._entries[key])
        if self.confirm_dialog:
            self.confirm_dialog.set_active(self.confirm_dialog.entry.digest==digest)
        entry=self.current_entry()
        if entry and entry.digest in (previous,digest):self._selection_note(entry)

    def reload(self):
        old=self.current_entry()
        preferred=old.digest if old else self.active
        error=None
        try:entries=self.library.entries()
        except (OSError,ValueError) as exc:
            error=str(exc) if isinstance(exc,ValueError) else '無法讀取收藏，請檢查資料夾權限。'
            entries=[]
        self._entries={entry.digest:entry for entry in entries}
        self._unreadable=not entries and bool(error or getattr(self.library,'skipped',0))
        self._size=capacity.size(sum(e.size for e in entries))
        with QSignalBlocker(self.items):
            self.items.clear()
            for e in entries:
                row=_Item(e)
                self._row_labels(row,e)
                self.items.addItem(row)
        self.search.setEnabled(bool(entries))
        self.pinned_only.setEnabled(bool(entries))
        self.mix_button.setEnabled(bool(entries))
        self._filter(preferred)
        if error:
            self.note(error,True)
            return False
        return True

    def filter_items(self):
        if self._clearing:return
        old=self.current_entry()
        self._filter(old.digest if old else None)

    def _filter(self,preferred):
        terms=self.search.text().casefold().split()
        pins=self.pinned_only.isChecked()
        visible=[]
        with QSignalBlocker(self.items):
            for i in range(self.items.count()):
                row=self.items.item(i)
                e=self._entries[row.data(Qt.UserRole)]
                show=(not pins or e.pinned) and all(t in e.name.casefold() for t in terms)
                row.setHidden(not show)
                if show:visible.append(i)
            chosen=next((i for i in visible if self.items.item(i).data(Qt.UserRole)==preferred),None)
            self.items.setCurrentRow(chosen if chosen is not None else visible[0] if visible else -1)
        self.stack.setCurrentIndex(0 if visible else 1)
        count=len(self._entries)
        tally=f'{len(visible)} / {count}' if count and (terms or pins) else str(count)
        self.total.setText('' if self._unreadable else f'{tally} 項　·　共 {self._size}')
        if visible:self.items.scrollToItem(self.items.currentItem())
        else:
            if self._unreadable:
                title,detail='無法讀取收藏','請確認收藏檔案完整且可供讀取。'
            elif not count:
                title,detail='還沒有收藏','將成品加入收藏，之後可直接投放。'
            elif pins and not terms:
                title,detail='還沒有釘選的收藏','清除篩選後，選取一份收藏並按「釘選」。'
            else:
                title,detail='沒有符合的收藏','換個名稱搜尋，或清除篩選條件。'
            self.empty_title.setText(title)
            self.empty_detail.setText(detail)
            self.reset_filters.setVisible(bool(count))
            self.retry.setVisible(self._unreadable)
        self.selection()

    def _clear(self):
        # QLineEdit uses its own textChanged notification to hide the clear button.
        self._clearing=True
        try:self.search.clear()
        finally:self._clearing=False
        self.pinned_only.setChecked(False)

    def clear_filters(self):
        self._clear()
        self.filter_items()

    def select_digest(self,digest):
        if isinstance(digest,bytes):digest=digest.hex()
        for i in range(self.items.count()):
            row=self.items.item(i)
            if row.data(Qt.UserRole)==digest:
                if row.isHidden():
                    self._clear()
                    self._filter(digest)
                self.items.setCurrentRow(i)
                self.items.scrollToItem(row)
                return True
        return False

    def selection(self):
        entry=self.current_entry()
        for button in (self.pin,self.rename,self.remove,self.export,self.cast):button.setEnabled(entry is not None)
        self.pin.setText('取消釘選' if entry and entry.pinned else '釘選')
        self.name.setText(self.name.fontMetrics().elidedText(entry.name,Qt.ElideMiddle,265) if entry else '收藏預覽')
        self.name.setToolTip(f'<span>{escape(entry.name)}</span>' if entry else '')
        self._selection_note(entry)
        if not self._shutdown:self.preview.set_entry(entry)

    def _selection_note(self,entry):
        skipped=getattr(self.library,'skipped',0)
        if skipped:self.note(f'有 {skipped} 項收藏無法讀取，已略過。',True)
        elif entry and entry.digest==self.active:self.note('面板正在播放這份收藏。瀏覽其他項目不會切換畫面。')
        else:self.note('只有按「投放」才會切換面板畫面。')

    def request(self,signal):
        entry=self.current_entry()
        if entry:signal.emit(entry)

    def open_mix(self):
        if not self._entries or self.mix_dialog or self.confirm_dialog:return
        from mix_ui import MixDialog
        entries=tuple(self._entries[self.items.item(i).data(Qt.UserRole)] for i in range(self.items.count()))
        try:dialog=MixDialog(self.library,entries,self.current_entry(),self,previous=self.last_mix)
        except (OSError,ValueError) as exc:
            self.note(str(exc) if isinstance(exc,ValueError) else '無法建立輪播暫存，請檢查磁碟空間。',True)
            return
        self.preview.suspend()
        self.mix_dialog=dialog
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.finished.connect(self.mix_finished)
        dialog.open()

    def mix_finished(self,result):
        dialog=self.mix_dialog
        if dialog is None or self.sender()!=dialog:return
        self.mix_dialog=None
        rows=dialog.editor.rows()
        if len(rows)>=2:
            self.last_mix=tuple((entry.digest,hold) for entry,hold in rows)
        if dialog.outgoing:
            self.mixRequested.emit(dialog.outgoing)
        elif dialog.saved:
            entry,created=dialog.saved
            self._clear()
            if self.reload() and self.select_digest(entry.digest):
                text='已收藏輪播。' if created else '相同輪播已收藏，已沿用原有副本。'
                self.note(text+'按「投放」才會切換面板。')

    def toggle_pin(self):
        entry=self.current_entry()
        if entry:self.change(self.library.pin,entry,not entry.pinned,
                             message='已取消釘選。' if entry.pinned else '已釘選。前 8 項釘選收藏會顯示在系統匣選單。')

    def rename_entry(self):
        entry=self.current_entry()
        if not entry:return
        value=ask_name(self,'重新命名',entry.name)
        if value and value!=entry.name:self.change(self.library.rename,entry,value,message='已更新收藏名稱。')

    def confirm_remove(self):
        entry=self.current_entry()
        if not entry or self.confirm_dialog is not None:return
        box=RemoveDialog(self,entry,entry.digest==self.active)
        self.confirm_dialog=box
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.finished.connect(self.finish_remove)
        box.open()

    def finish_remove(self,result):
        box,self.confirm_dialog=self.confirm_dialog,None
        if result==QDialog.Accepted:
            self.change(self.library.remove,box.entry,message='已移除這份收藏，原始素材和面板播放不變。')

    def change(self,operation,*args,message):
        try:updated=operation(*args)
        except (ValueError,OSError) as exc:
            self.reload()
            self.note(str(exc) if isinstance(exc,ValueError) else '無法更新收藏，請檢查存取權限。',True)
            return
        # Pinning and renaming change just one row. Keep its icon and the running preview.
        row=self.items.currentItem()
        if updated is None or row is None or row.data(Qt.UserRole)!=updated.digest:
            if self.reload():self.note(message)
            return
        before=self._entries[updated.digest]
        self._entries[updated.digest]=updated
        with QSignalBlocker(self.items):
            row.setText(updated.name)
            self._row_labels(row,updated)
            if before.order!=updated.order:
                index=sum(e.order>updated.order for e in self._entries.values())
                if index!=self.items.row(row):
                    self.items.takeItem(self.items.row(row))
                    self.items.insertItem(index,row)
        self._filter(updated.digest)
        self.note(message)

    def shutdown(self):
        if self._shutdown:return
        self._shutdown=True
        if self.confirm_dialog:self.confirm_dialog.reject()
        self.preview.shutdown()

    def done(self,result):
        if self.mix_dialog:
            self.mix_dialog.reject()
            if self.mix_dialog:return
        self.shutdown()
        super().done(result)

    def hideEvent(self,event):
        self.shutdown()
        super().hideEvent(event)

    def showEvent(self,event):
        super().showEvent(event)
        if self._shutdown:
            self._shutdown=False
            self.reload()
