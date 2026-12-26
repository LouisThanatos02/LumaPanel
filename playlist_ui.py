"""Playlist strip and interaction with the existing single-item editor."""
from pathlib import Path
from PySide6.QtCore import Qt,QSize,QSignalBlocker
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QWidget,QFrame,QHBoxLayout,QMenu,QFileDialog,
                               QListWidgetItem,QListView,QSpinBox)
from cliptrack import ClipTrack
from thumbs import Filmstrip
import reel
import sources
from relink_ui import RelinkDialog
from folder_ui import local_drive


class PlaylistUI:
    def build_list(self,button,label):
        self.items=[]
        self.current=0
        self.review=None
        self.relink_dialog=None
        self.cache=reel.Cache()
        self.files=button('清單',lambda:None)
        menu=QMenu(self.files)
        self.setup_folder(menu)
        menu.addAction('開啟輪播清單…',self.open_list)
        self.setup_delivery(menu)
        menu.addSeparator()
        self.save_action=menu.addAction('另存輪播清單…',self.save_list)
        self.pack_action=menu.addAction('打包清單與完整原檔…',self.pack_list)
        self.repair_action=menu.addAction('修復素材連結…',self.repair_list)
        menu.addSeparator()
        self.duplicate_action=QAction('複製目前素材',self)
        self.duplicate_action.setShortcut('Ctrl+D')
        self.duplicate_action.setAutoRepeat(False)
        self.duplicate_action.triggered.connect(self.duplicate_item)
        self.addAction(self.duplicate_action)
        menu.addAction(self.duplicate_action)
        self.setup_batch(menu)
        self.files.setToolTip('加入資料夾、批次調整、另存投放成品，以及清單與草稿管理')
        self.files.setMenu(menu)
        self.add=button('＋ 加入素材',lambda:self.pick(True))
        self.strip=QFrame()
        self.strip.setObjectName('strip')
        self.strip.setStyleSheet("""
        QFrame#strip {background:#151f2a;border:1px solid #2b3948;border-radius:14px;}
        QListWidget {border:0;outline:none;background:transparent;font-size:13px;}
        QListWidget::item {border:1px solid #314154;background:#1d2a38;padding:4px;border-radius:9px;}
        QListWidget::item:selected {background:#193e41;border-color:#62e3cb;color:#9ef8e7;}
        QListWidget::item:hover {border-color:#72bfb7;}
        QScrollBar:horizontal {height:5px;background:#243444;}
        QScrollBar::handle:horizontal {background:#58798b;border-radius:2px;min-width:22px;}
        QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
        """)
        strip=QHBoxLayout(self.strip)
        strip.setContentsMargins(12,5,12,5)
        self.summary=label('','teal')
        self.track=ClipTrack()
        self.thumbnails=Filmstrip(self)
        self.track.setFlow(QListView.LeftToRight)
        self.track.setWrapping(False)
        self.track.setHorizontalScrollMode(QListView.ScrollPerPixel)
        self.track.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.track.setSpacing(3)
        self.track.setIconSize(QSize(38,38))
        self.track.setFixedHeight(66)
        self.track.currentRowChanged.connect(self.switch_item)
        self.track.moveRequested.connect(self.move_item)
        self.track.reviewRequested.connect(self.jump_review)
        self.track.setContextMenuPolicy(Qt.CustomContextMenu)
        self.track.customContextMenuRequested.connect(self.item_menu)
        self.track.setToolTip('拖曳縮圖調整順序，按右鍵複製或移除。')
        self.prev=button('前移',lambda:self.shift(-1),'text')
        self.next=button('後移',lambda:self.shift(1),'text')
        self.remove=button('移除',self.remove_item,'text')
        self.watch=button('試播全部',self.toggle_review)
        for widget in (self.summary,self.track,self.prev,self.next,self.remove,self.watch):
            strip.addWidget(widget,1 if widget is self.track else 0)
        self.strip.hide()
        self.still_options=QWidget()
        self.hold=QSpinBox()
        self.hold.setRange(1,60)
        self.hold.setSuffix(' 秒')
        self.hold.setValue(5)
        self.hold.setAccessibleName("圖片停留秒數")
        self.hold.setStyleSheet('QSpinBox{background:#213447;border:1px solid #3c5065;padding:5px 8px;border-radius:8px;}')
        self.hold.valueChanged.connect(self.set_hold)
        options=QHBoxLayout(self.still_options)
        options.setContentsMargins(0,0,0,0)
        options.addStretch()
        options.addWidget(label('圖片停留','muted'))
        options.addWidget(self.hold)
        options.addStretch()
        self.still_options.hide()

    def list_controls(self):
        edit=not self.busy and self.review is None
        self.add.setEnabled(edit and len(self.items)<reel.MAX_ITEMS)
        self.folder_action.setEnabled(edit and len(self.items)<reel.MAX_ITEMS)
        self.batch_action.setEnabled(edit and len(self.items)>1)
        self.apply_many.setVisible(len(self.items)>1)
        self.apply_many.setEnabled(self.batch_action.isEnabled())
        self.export_action.setEnabled(not self.busy and bool(self.items))
        self.duplicate_action.setEnabled(edit and 0<len(self.items)<reel.MAX_ITEMS)
        self.files.setEnabled(edit)
        self.choose.setEnabled(edit)
        for action in (self.save_action,self.pack_action,self.repair_action):
            action.setEnabled(edit and bool(self.items))
        self.track.set_review(self.review is not None)
        self.track.setEnabled(not self.busy)
        self.review_seeker.setEnabled(not self.busy)
        for obj in (self.prev,self.next,self.remove,self.add,self.files):
            obj.setVisible(self.review is None)
        self.prev.setEnabled(edit and self.current>0)
        self.next.setEnabled(edit and self.current+1<len(self.items))
        self.remove.setEnabled(edit and len(self.items)>1)
        self.watch.setEnabled(not self.busy)
        for obj in [self.preview,self.trim,self.still_options]:obj.setEnabled(edit)
        self.thumbnails.schedule()
        if self.review:
            for obj in [self.reset,self.fill,self.fit,self.zoom,self.ccw,self.cw]:obj.setEnabled(False)

    def sync_item(self):
        if self.review is None and self.items and self.preview.clip:
            item=self.items[self.current]
            item.clip=self.preview.clip
            item.view=self.preview.view

    def snapshots(self):
        self.sync_item()
        return [it.snapshot() for it in self.items]

    def update_summary(self):
        if len(self.items)<2 or self.review:return
        self.sync_item()
        seconds=sum(item.seconds for item in self.items)
        total=f'{seconds:.2f}'.rstrip('0').rstrip('.')+' 秒' if all(it.seconds>0 for it in self.items) else '長度待確認'
        self.summary.setText(f'輪播 {len(self.items)} 項\n{total}')
        self.cast.setText(f'投放全部 {len(self.items)} 項')
        for index,item in enumerate(self.items):
            row=self.track.item(index)
            if row:
                file=self.track.fontMetrics().elidedText(item.clip.path.name,Qt.ElideMiddle,80)
                length=f'{item.seconds:.2f}'.rstrip('0').rstrip('.')+'s' if item.seconds else '自動'
                row.setText(f'{file}\n{index+1:02}   {length}')

    def set_hold(self,seconds):
        if self.items and not self.busy and not self.review:
            self.items[self.current].hold=seconds
            self.update_summary()
            self.dirty('hold')

    def activate_item(self,index,rebuild=True):
        self.current=index
        item=self.items[index]
        multiple=len(self.items)>1
        self.fit_sidebar()
        self.display_clip(item.clip,item.view)
        self.strip.setVisible(multiple)
        self.choose.setText('更換此項' if multiple else '選擇檔案')
        self.still_options.setVisible(multiple and not item.clip.motion)
        with QSignalBlocker(self.hold):self.hold.setValue(item.hold)
        with QSignalBlocker(self.track):
            if rebuild:
                self.track.clear()
                self.thumbnails.failed.clear()
                if multiple:
                    for it in self.items:
                        row=QListWidgetItem(self.thumbnails.icon(it),'')
                        row.setSizeHint(QSize(136,48))
                        row.setToolTip(str(it.clip.path)+'\n拖曳排序　·　右鍵複製或移除')
                        self.track.addItem(row)
            if multiple:
                self.track.setCurrentRow(index)
                self.update_summary()
                self.track.scrollToItem(self.track.item(index))
            else:self.cast.setText('投放到水冷螢幕')
        self.controls()
        self.dirty()
        if multiple and not self.active:
            self.note('拖曳縮圖排序，按右鍵複製或移除。試播不會改動面板。')

    def switch_item(self,index):
        if self.busy or not 0<=index<len(self.items):return
        if self.review:
            self.jump_review(index)
            return
        if index==self.current:return
        self.sync_item()
        self.activate_item(index,False)

    def shift(self,direction):
        self.move_item(self.current,self.current+direction)

    def move_item(self,source,target):
        if self.busy or self.review or source==target:return
        if not (0<=source<len(self.items) and 0<=target<len(self.items)):return
        self.sync_item()
        if self.current==source:self.remember_playhead()
        self.items.insert(target,self.items.pop(source))
        self.activate_item(target)

    def duplicate_item(self):
        if self.busy or self.review or not self.items:return
        if len(self.items)>=reel.MAX_ITEMS:
            self.note(f'每份清單最多 {reel.MAX_ITEMS} 項。請先移除素材。',True)
            return
        self.sync_item()
        target=self.current+1
        self.remember_playhead()
        self.items.insert(target,self.items[self.current].snapshot())
        self.activate_item(target)
        self.note(f'已複製到第 {target+1} 項。可單獨調整，面板播放不變。')

    def item_menu(self,pos):
        if self.busy or self.review or len(self.items)<2:return
        index=self.track.indexAt(pos)
        if not index.isValid():return
        self.track.setCurrentRow(index.row())
        menu=QMenu(self.track)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.addAction(self.duplicate_action)
        menu.addAction('從清單移除',self.remove_item)
        menu.addSeparator()
        menu.addAction(self.batch_action)
        menu.popup(self.track.viewport().mapToGlobal(pos))

    def remove_item(self):
        if self.busy or self.review or len(self.items)<2:return
        self.items.pop(self.current)
        self.activate_item(min(self.current,len(self.items)-1))

    def open_many(self,paths,mode='new'):
        if self.busy or self.review or not paths:return
        if len(paths)>reel.MAX_ITEMS:
            self.note(f'每份清單最多 {reel.MAX_ITEMS} 項。也可拖入資料夾挑選素材。',True)
            return
        if not all(local_drive(path) for path in paths):
            self.note('請選擇本機檔案或資料夾。',True)
            return
        if len(paths)==1:
            path=Path(paths[0])
            if path.is_dir():
                self.open_folder(path)
                return
            if Path(paths[0]).suffix.lower()=='.luma' and mode!='resume':mode='new'
        if len(paths)+(len(self.items) if mode=='append' else 0)>reel.MAX_ITEMS:
            self.note(f'每份清單最多 {reel.MAX_ITEMS} 項。請減少素材。',True)
            return
        if len(paths)==1 and mode=='new' and Path(paths[0]).suffix.lower()!='.luma':
            self.open_file(paths[0])
            return
        self.batch_mode=mode
        self.sync_item()
        self.execute('batch',paths)

    def accept_batch(self,items):
        if self.batch_mode=='replace':
            index=self.current
            items[0].hold=self.items[index].hold
            self.items[index]=items[0]
        else:
            if self.batch_mode in ('resume','new','repair'):
                self.items=[]
                index=getattr(items,'selected',0)
            else:index=len(self.items)
            self.items.extend(items)
        self.activate_item(index)
        if getattr(items,'moved',0):
            self.note(f'已重新連結 {items.moved} 項。請另存清單，保留新的素材位置。')
        elif self.batch_mode=='repair':
            self.note('素材位置與內容核對完成。')

    def open_list(self):
        path,_=QFileDialog.getOpenFileName(self,'開啟輪播清單','','圓映清單 (*.luma)')
        if path:self.open_many([path])

    def save_list(self):
        if self.busy or self.review or not self.items:return
        path,_=QFileDialog.getSaveFileName(self,'另存輪播清單','輪播.luma','圓映清單 (*.luma)')
        if path:self.execute('save',path,self.snapshots(),self.current)

    def pack_list(self):
        if self.busy or self.review or not self.items:return
        path=QFileDialog.getExistingDirectory(self,'選擇打包位置（將複製完整原檔，含未裁切片段及原音）')
        if path:self.execute('pack',path,self.snapshots(),self.current)

    def repair_list(self):
        if self.busy or self.review or not self.items:return
        self.batch_mode='repair'
        self.execute('batch',sources.Request(sources.document(self.snapshots(),self.current)))

    def handle_missing(self,problem):
        if self.sender()!=self.job:return
        self.cancel.hide()
        if self.job.cancelled.is_set():
            self.note('已取消載入，原清單不變。')
            self.lock(False)
            return
        self.note(str(problem),True)
        dialog=RelinkDialog(self,problem)
        self.relink_dialog=dialog
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.finished.connect(self.finish_relink)
        dialog.open()

    def finish_relink(self,result):
        dialog,self.relink_dialog=self.relink_dialog,None
        self.lock(False)
        if result==RelinkDialog.Accepted:
            self.execute('batch',dialog.selection())
        else:self.note('已取消重新連結，原清單不變。')

    def toggle_review(self):
        if self.busy:return
        if self.review:
            self.leave_review()
        elif self.items:
            self.end_preview()
            self.converting=True
            self.note('正在準備整份輪播預覽…' if len(self.items)>1 else '正在準備成品預覽…')
            self.execute('review',self.snapshots(),self.cache)
