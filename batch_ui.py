"""Batch editing for the current playlist. The dialog only works on snapshots."""
from dataclasses import replace
from PySide6.QtCore import Qt, QSignalBlocker, QSize
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSpinBox, QVBoxLayout)


def _framing(source,target):
    """Transfer pan as a fraction of the available travel on each rotated axis."""
    view=replace(source.view)
    _,_,sw,sh=view.rect(source.clip)
    _,_,tw,th=replace(view).rect(target.clip)
    def offset(value,old,new):
        if old==480 or new==480:return 0
        if old==new:return value
        return value*abs(new-480)/abs(old-480)
    view.x=offset(view.x,sw,tw)
    view.y=offset(view.y,sh,th)
    # A -> B -> A can differ by a floating-point residue after a change of reference.
    if abs(view.x-target.view.x)<1e-9:view.x=target.view.x
    if abs(view.y-target.view.y)<1e-9:view.y=target.view.y
    view.rect(target.clip)
    return view


def _rotation(source,target):
    """Match the editor's rotate button, retaining the target's own focal point."""
    view=replace(target.view)
    if view.angle==source.view.angle:return view
    for _ in range((source.view.angle-view.angle)%360//90):
        view.x,view.y=-view.y,view.x
    view.angle=source.view.angle
    view.rect(target.clip)
    return view


def _label(text='',style='muted'):
    result=QLabel(text)
    result.setTextFormat(Qt.PlainText)
    result.setObjectName(style)
    return result


class BatchDialog(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.items=window.snapshots()
        self.index=window.current
        self.filmstrip=window.thumbnails
        self.changes={}
        source=self.items[self.index]
        stills=[item for item in self.items if not item.clip.motion]
        self.setWindowTitle('批次調整')
        self.setObjectName('batch')
        self.setStyleSheet("""
        QDialog#batch {background:#10161f;}
        QFrame#reference {background:#192633;border:1px solid #304353;border-radius:12px;}
        QCheckBox {color:#dce9f3;spacing:9px;font-size:15px;}
        QCheckBox::indicator {width:16px;height:16px;}
        QCheckBox::indicator:unchecked {background:#202e40;border:1px solid #829aac;border-radius:4px;}
        QCheckBox::indicator:unchecked:hover {border-color:#62e3cb;}
        QCheckBox:checked {color:#80ebd5;}
        QCheckBox:disabled,QSpinBox:disabled {color:#748b9d;}
        QSpinBox {background:#1d2d3b;border:1px solid #3b5064;border-radius:8px;padding:5px 7px;}
        QLabel#scope {font-size:13px;color:#91a9bc;}
        QPushButton {padding:7px 14px;}
        QPushButton#step {font-size:17px;padding:0;border-radius:8px;}
        """)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(20,18,20,18)
        layout.setSpacing(13)
        box=QFrame()
        box.setObjectName('reference')
        line=QHBoxLayout(box)
        line.setContentsMargins(14,11,14,11)
        line.setSpacing(13)
        self.source_thumb=QLabel()
        self.source_thumb.setPixmap(self.filmstrip.icon(source).pixmap(QSize(52,52),self.devicePixelRatioF()))
        line.addWidget(self.source_thumb)
        block=QVBoxLayout()
        name=_label('','head')
        filename=name.fontMetrics().elidedText(source.clip.path.name,Qt.ElideMiddle,270)
        name.setText(f'第 {self.index+1} 項　{filename}')
        name.setToolTip(str(source.clip.path))
        block.addWidget(name)
        mode='完整顯示' if source.view.fit else '填滿圓面'
        block.addWidget(_label(f'{mode}　·　縮放 {source.view.zoom}%　·　旋轉 {source.view.angle}°'))
        line.addLayout(block,1)
        layout.addWidget(box)
        layout.addWidget(_label(f'將這一項的設定套用至其他 {len(self.items)-1} 項','teal'))
        self.full=QCheckBox('完整構圖')
        self.rotation=QCheckBox('只同步旋轉')
        for box,tip in ((self.full,'顯示方式、縮放、旋轉和相對位置'),
                        (self.rotation,'保留各自的縮放、顯示方式和取景中心')):
            box.setMinimumWidth(140)
            box.setCursor(Qt.PointingHandCursor)
            row=QHBoxLayout()
            row.addWidget(box)
            row.addWidget(_label(tip,'scope'),1)
            layout.addLayout(row)
        self.full.setToolTip('依每份素材可移動的範圍換算位置。某個方向沒有移動空間時，該方向置中。')
        self.full.toggled.connect(lambda on:self.choose(on,self.rotation))
        self.rotation.toggled.connect(lambda on:self.choose(on,self.full))
        divider=QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet('background:#2b3b4c;')
        layout.addWidget(divider)
        row=QHBoxLayout()
        self.hold_check=QCheckBox('統一圖片停留')
        self.hold_check.setMinimumWidth(140)
        self.hold_check.setEnabled(bool(stills))
        self.hold_check.setCursor(Qt.PointingHandCursor)
        row.addWidget(self.hold_check)
        scope=f'全部 {len(stills)} 張靜態圖片' if stills else '清單中沒有靜態圖片'
        if not source.clip.motion:scope+='，含本項'
        row.addWidget(_label(scope,'scope'),1)
        self.seconds=QSpinBox()
        self.seconds.setAccessibleName('統一靜態圖片停留時間')
        self.seconds.setRange(1,60)
        self.seconds.setSuffix(' 秒')
        self.seconds.setAlignment(Qt.AlignCenter)
        self.seconds.setButtonSymbols(QSpinBox.NoButtons)
        self.seconds.setValue((stills[0] if source.clip.motion and stills else source).hold)
        self.seconds.setEnabled(False)
        self.seconds.setFixedSize(68,34)
        self.minus=QPushButton('−')
        self.plus=QPushButton('＋')
        for step,tip,action in ((self.minus,'減少一秒',self.seconds.stepDown),
                                (self.plus,'增加一秒',self.seconds.stepUp)):
            step.setObjectName('step')
            step.setAccessibleName(tip)
            step.setToolTip(tip)
            step.setAutoDefault(False)
            step.setAutoRepeat(True)
            step.setCursor(Qt.PointingHandCursor)
            step.setFixedSize(32,34)
            step.clicked.connect(action)
        row.addWidget(self.minus)
        row.addWidget(self.seconds)
        row.addWidget(self.plus)
        layout.addLayout(row)
        self.hold_check.toggled.connect(self.seconds.setEnabled)
        self.hold_check.toggled.connect(self.refresh)
        self.seconds.valueChanged.connect(self.refresh)
        preview=QHBoxLayout()
        self.result=_label()
        self.result.setMinimumHeight(38)
        preview.addWidget(self.result,1)
        self.samples=[]
        for _ in range(5):
            thumb=QLabel()
            thumb.setFixedSize(38,38)
            self.samples.append(thumb)
            preview.addWidget(thumb)
        self.more=_label('','teal')
        preview.addWidget(self.more)
        layout.addLayout(preview)
        layout.addWidget(_label('不改剪輯範圍、原始檔或面板播放。套用後可按 Ctrl+Z 整批復原。','scope'))
        actions=QHBoxLayout()
        actions.addStretch()
        self.cancel=QPushButton('取消')
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        actions.addWidget(self.cancel)
        self.confirm=QPushButton()
        self.confirm.setObjectName('cast')
        self.confirm.setMinimumSize(137,40)
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(self.accept)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)
        self.refresh()
        self.resize(520,self.sizeHint().height())
        window.track.itemChanged.connect(self.frame_ready)

    def frame_ready(self,row):
        # In-point frames can finish loading while the dialog is open.
        if not self.isVisible():return
        i=self.parentWidget().track.row(row)
        if i==self.index:
            self.source_thumb.setPixmap(row.icon().pixmap(QSize(52,52),self.devicePixelRatioF()))
        if i in self.changes:self.refresh()

    def choose(self,on,other):
        if on:
            with QSignalBlocker(other):other.setChecked(False)
        self.refresh()

    def refresh(self):
        transform=_framing if self.full.isChecked() else _rotation if self.rotation.isChecked() else None
        sync_hold=self.hold_check.isChecked() and self.hold_check.isEnabled()
        self.minus.setEnabled(sync_hold and self.seconds.value()>self.seconds.minimum())
        self.plus.setEnabled(sync_hold and self.seconds.value()<self.seconds.maximum())
        source=self.items[self.index]
        changes={}
        for i,original in enumerate(self.items):
            item=original.snapshot()
            if i!=self.index and transform:item.view=transform(source,original)
            if sync_hold and not item.clip.motion:item.hold=self.seconds.value()
            if item!=original:changes[i]=item
        self.changes=changes
        count=len(changes)
        text='設定已相同，沒有需要變更的項目。' if transform or sync_hold else '請勾選要套用的設定。'
        self.result.setText('套用後預覽' if count else text)
        self.confirm.setEnabled(bool(count))
        self.confirm.setText(f'套用至 {count} 項' if count else '套用')
        targets=list(changes)
        for k,label in enumerate(self.samples):
            label.setVisible(k<count)
            if k>=count:continue
            i=targets[k]
            item=changes[i]
            label.setPixmap(self.filmstrip.icon(item).pixmap(QSize(38,38),self.devicePixelRatioF()))
            label.setToolTip(f'第 {i+1} 項　{item.clip.path.name}')
        self.more.setText(f'＋{count-len(self.samples)}' if count>len(self.samples) else '')


class BatchUI:
    def setup_batch(self,menu):
        self.batch_dialog=None
        self.batch_action=menu.addAction('批次調整…',self.open_batch)
        self.batch_action.setEnabled(False)

    def open_batch(self):
        if self.busy or self.review or len(self.items)<2 or self.batch_dialog is not None:return
        dialog=BatchDialog(self)
        self.batch_dialog=dialog
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.finished.connect(self._finish_batch)
        dialog.open()

    def _finish_batch(self,result):
        dialog,self.batch_dialog=self.batch_dialog,None
        if result!=QDialog.Accepted or not dialog.changes:return
        if self.busy or self.review or self.current!=dialog.index or self.snapshots()!=dialog.items:
            self.note('清單狀態已變更，請重新開啟批次調整。',True)
            return
        # The selected clip and its view never change. Keep its decoder and playhead running.
        changed_views=[]
        for i,update in dialog.changes.items():
            target=self.items[i]
            if target.view!=update.view:
                target.view=replace(update.view)
                changed_views.append(i)
            target.hold=update.hold
        with QSignalBlocker(self.hold):self.hold.setValue(self.items[self.current].hold)
        for i in changed_views:self.thumbnails.refresh(i)
        self.update_summary()
        self.refresh_capacity()
        self.dirty()
        self.note(f'已調整 {len(dialog.changes)} 項。按 Ctrl+Z 可整批復原，面板播放不變。')
