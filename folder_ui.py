"""Choose and append local files from a single directory, without decoding during discovery."""
import os
from pathlib import Path
import queue
import re
import stat
import threading

from PySide6.QtCore import Qt,QAbstractTableModel,QModelIndex,QTimer,Signal
from PySide6.QtGui import QColor,QKeySequence,QShortcut
from PySide6.QtWidgets import (QDialog,QFileDialog,QHeaderView,QHBoxLayout,QLabel,QLineEdit,
                               QPushButton,QTableView,QVBoxLayout)

import media
import sources
from folder_thumbs import FolderThumbs


MAX_ENTRIES=20000


def local_drive(path):
    """Reject UNC/device names and mapped drives before touching the supplied path."""
    path=Path(path)
    if os.name!='nt':return not str(path).startswith('//')
    drive=path.drive or Path.cwd().drive
    parts=path.parts[1:] if path.anchor else path.parts
    if (len(drive)!=2 or drive[1]!=':' or not drive[0].isalpha() or
            (path.drive and not path.root) or any(':' in p for p in parts)):
        return False
    anchor=drive.casefold()+'\\'
    try:
        for volume in os.listvolumes():
            try:
                if any(mount.casefold()==anchor for mount in os.listmounts(volume)):
                    return True
            except OSError:
                continue
    except OSError:
        pass
    return False


def _safe(info):
    # Don't follow shortcuts, junctions, symlinks, or hydrate cloud placeholders.
    return not (stat.S_ISLNK(info.st_mode) or
                getattr(info,'st_file_attributes',0) & (stat.FILE_ATTRIBUTE_REPARSE_POINT |
                                                       stat.FILE_ATTRIBUTE_OFFLINE))


def _check_folder(path):
    if not local_drive(path):raise ValueError('請選擇本機磁碟上的資料夾。')
    for part in [*reversed(path.parents),path]:
        info=part.lstat()
        if not _safe(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError('請直接選擇已存放在本機的資料夾，避開連結或線上位置。')


def _check_file(path):
    _check_folder(path.parent)
    info=path.lstat()
    if path.suffix.lower() not in media.ACCEPT or not _safe(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError('有素材已移動或變成連結。請重新選擇資料夾。')


def _sort_key(path):
    return tuple((1,int(chunk),len(chunk)) if chunk.isdecimal() else (0,chunk.casefold())
                 for chunk in re.split(r'(\d+)',path.name)),path.name


def scan_folder(path,cancelled):
    _check_folder(path)
    manifest=path/sources.LIST_NAME
    try:info=manifest.lstat()
    except FileNotFoundError:pass
    else:
        if not _safe(info):raise ValueError('素材包的清單是連結或線上檔案，請改用本機副本。')
        if stat.S_ISREG(info.st_mode):return [manifest],0
    paths=[]
    skipped=0
    with os.scandir(path) as entries:
        for n,entry in enumerate(entries,1):
            if cancelled.is_set():return [],0
            if n>MAX_ENTRIES:
                raise ValueError(f'這層有超過 {MAX_ENTRIES:,} 個檔案或資料夾。請改選較小的資料夾，或直接拖入需要的檔案。')
            if Path(entry.name).suffix.lower() not in media.ACCEPT:continue
            try:info=entry.stat(follow_symlinks=False)
            except OSError:
                skipped+=1
                continue
            if not _safe(info):
                skipped+=1
                continue
            if not stat.S_ISREG(info.st_mode):continue
            paths.append(path/entry.name)
    return sorted(paths,key=_sort_key),skipped


def _worker(path,selected,cancelled,results):
    """Keep workers independent of Qt so closing the dialog can cancel immediately."""
    try:
        if not selected:
            paths,skipped=scan_folder(path,cancelled)
        else:
            for file in selected:
                if cancelled.is_set():return
                _check_file(file)
            paths,skipped=selected,0
        results.put((paths,skipped,''))
    except ValueError as exc:
        results.put(([],0,str(exc)))
    except OSError:
        results.put(([],0,'無法讀取資料夾或素材。請確認檔案仍在本機且可讀取。'))


class MediaRows(QAbstractTableModel):
    """Materialize only visible cells. Selection and order span all searches."""
    changed=Signal()

    def __init__(self,parent,existing):
        super().__init__(parent)
        self.existing=existing
        self.paths=[]
        self.keys=[]
        self.visible=[]
        self.order={}
        self.thumbs=None

    def load(self,paths,room):
        self.paths=paths
        self.keys=[path.name.casefold() for path in paths]
        self.filter('')
        self.select(range(len(paths)) if len(paths)<=room else [])

    def filter(self,text):
        self.beginResetModel()
        target=text.strip().casefold()
        self.visible=[i for i,name in enumerate(self.keys) if target in name]
        self.endResetModel()
        self.changed.emit()

    def select(self,indices):
        self.order={i:self.existing+n for n,i in enumerate(sorted(indices),1)}
        if self.visible:
            self.dataChanged.emit(self.index(0,0),self.index(len(self.visible)-1,2))
        self.changed.emit()

    def rowCount(self,parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible)

    def columnCount(self,parent=QModelIndex()):
        return 0 if parent.isValid() else 3

    def headerData(self,section,orientation,role=Qt.DisplayRole):
        if orientation==Qt.Horizontal and role==Qt.DisplayRole:
            return ('加入順序','檔案名稱','格式')[section]

    def flags(self,index):
        flags=Qt.ItemIsEnabled|Qt.ItemIsSelectable
        return flags | Qt.ItemIsUserCheckable if index.column()==0 else flags

    def data(self,index,role=Qt.DisplayRole):
        if not index.isValid():return
        i=self.visible[index.row()]
        col=index.column()
        if role==Qt.DisplayRole:
            if col==0:return f'{self.order[i]:02}' if i in self.order else ''
            return self.paths[i].name if col==1 else self.paths[i].suffix[1:].upper()
        if role==Qt.CheckStateRole and col==0:return Qt.Checked if i in self.order else Qt.Unchecked
        if self.thumbs is not None and col==1:
            if role==Qt.DecorationRole:return self.thumbs.icon(i)
            if role==Qt.ToolTipRole and self.thumbs.cache.get(i,True) is None:
                return self.paths[i].name+'\n無法預覽縮圖，加入時會再核對原檔。'
        if role==Qt.ToolTipRole:return self.paths[i].name
        if role==Qt.ForegroundRole:
            if col==0:return QColor('#7fe4d1')
            if col==2:return QColor('#a8bfcf')

    def setData(self,index,value,role=Qt.EditRole):
        if not index.isValid() or role!=Qt.CheckStateRole:return False
        i=self.visible[index.row()]
        selected=set(self.order)
        if Qt.CheckState(value)==Qt.Checked:selected.add(i)
        else:selected.discard(i)
        self.select(selected)
        return True

    def click(self,index):
        if index.column()!=0:
            self.select(set(self.order) ^ {self.visible[index.row()]})


class FolderDialog(QDialog):
    def __init__(self,parent,path):
        super().__init__(parent)
        self.path=path
        self.existing=len(parent.items)
        self.room=sources.MAX_ITEMS-self.existing
        self.chosen=[]
        self.package=None
        self.paths=[]
        self.cancelled=threading.Event()
        self.results=queue.SimpleQueue()
        self.poll=QTimer(self)
        self.poll.setInterval(30)
        self.poll.timeout.connect(self.receive)
        self.finished.connect(self.stop_scan)
        self.setObjectName('folderPicker')
        self.setWindowTitle('加入資料夾')
        self.setMinimumSize(590,460)
        self.resize(700,548)
        self.setStyleSheet("""
        QDialog#folderPicker {background:#10161f;}
        QLineEdit {background:#18222e;border:1px solid #384b5f;border-radius:8px;padding:7px 10px;}
        QTableView {background:#18222e;border:1px solid #314054;border-radius:9px;outline:0;}
        QTableView::item {padding:0 6px;}
        QTableView::item:selected {background:#234451;color:#ddfff9;}
        QTableView::item:hover {background:#263949;}
        QTableView::indicator {width:16px;height:16px;}
        QTableView::indicator:unchecked {background:#202e40;border:1px solid #91a6b8;border-radius:4px;}
        QScrollBar:vertical {width:10px;background:#18222e;}
        QScrollBar::handle:vertical {background:#547185;border-radius:5px;min-height:28px;}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
        QHeaderView::section {background:#202d3d;color:#b6c8d6;border:0;padding:8px;font-size:13px;}
        QPushButton {padding:6px 12px;}
        """)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,20,22,20)
        layout.setSpacing(12)
        title=QLabel('選擇要加入的素材')
        title.setObjectName('head')
        layout.addWidget(title)
        folder=QLabel()
        folder.setTextFormat(Qt.PlainText)
        folder.setObjectName('muted')
        folder.setText(folder.fontMetrics().elidedText(str(path),Qt.ElideLeft,520))
        folder.setToolTip(str(path))
        layout.addWidget(folder)
        self.search=QLineEdit()
        self.search.setPlaceholderText('以檔名篩選，已勾選的項目會保留')
        self.search.setAccessibleName('依檔名篩選')
        self.search.setClearButtonEnabled(True)
        self.search.hide()
        layout.addWidget(self.search)
        actions=QHBoxLayout()
        self.info=QLabel('正在讀取本層檔名…')
        self.info.setObjectName('teal')
        actions.addWidget(self.info,1)
        self.first=QPushButton(f'選前 {self.room} 項')
        self.all=QPushButton('全選')
        self.clear=QPushButton('清空')
        self.all.setToolTip('勾選目前篩選結果，保留先前的選取。')
        self.clear.setToolTip('取消所有勾選，包含其他搜尋結果。')
        self.first.clicked.connect(lambda:self.rows.select(self.rows.visible[:self.room]))
        self.all.clicked.connect(lambda:self.rows.select(set(self.rows.order).union(self.rows.visible)))
        self.all.setToolTip('勾選目前所有符合的檔案，保留先前選取。')
        self.clear.clicked.connect(lambda:self.rows.select([]))
        self.clear.setToolTip('取消所有勾選，包含目前篩選結果以外的檔案。')
        for btn in (self.first,self.all,self.clear):
            btn.setAutoDefault(False)
            btn.setEnabled(False)
            actions.addWidget(btn)
        self.first.hide()
        layout.addLayout(actions)
        self.table=QTableView()
        self.rows=MediaRows(self,self.existing)
        self.table.setModel(self.rows)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setSelectionMode(QTableView.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionsClickable(False)
        self.table.setColumnWidth(0,105)
        self.table.setColumnWidth(2,80)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.setAccessibleName('依檔名中的數字排序，空白鍵可勾選')
        self.thumbs=FolderThumbs(self.table,_check_file)
        self.rows.thumbs=self.thumbs
        self.rows.changed.connect(self.refresh)
        self.search.textChanged.connect(self.rows.filter)
        self.table.clicked.connect(self.rows.click)
        self.space=QShortcut(QKeySequence(Qt.Key_Space),self.table)
        self.space.setContext(Qt.WidgetShortcut)
        self.space.activated.connect(self.toggle_current)
        layout.addWidget(self.table,1)
        self.summary=QLabel('只讀取本層支援的圖片、GIF 和影片，依檔名中的數字排序。')
        self.summary.setObjectName('muted')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        bottom=QHBoxLayout()
        self.count=QLabel()
        bottom.addWidget(self.count,1)
        self.cancel=QPushButton('取消')
        self.cancel.clicked.connect(self.reject)
        bottom.addWidget(self.cancel)
        self.confirm=QPushButton('加入清單')
        self.confirm.setObjectName('cast')
        self.confirm.setDefault(True)
        self.confirm.setMinimumSize(126,40)
        self.confirm.setEnabled(False)
        self.confirm.clicked.connect(self.confirm_selection)
        bottom.addWidget(self.confirm)
        layout.addLayout(bottom)

    def start_scan(self,selected=None):
        self.checking=bool(selected)
        self.poll.start()
        try:
            threading.Thread(target=_worker,args=(self.path,selected,self.cancelled,self.results),
                             name='LumaFolder',daemon=True).start()
        except RuntimeError:
            self.results.put(([],0,'暫時無法啟動掃描，請稍後重試。'))

    def stop_scan(self):
        self.cancelled.set()
        self.poll.stop()
        self.thumbs.stop()

    def receive(self):
        try:paths,skipped,error=self.results.get_nowait()
        except queue.Empty:return
        self.poll.stop()
        if self.cancelled.is_set():return
        if error or not paths or (not self.room and paths[0].suffix.lower()!='.luma'):
            self.info.setText('未加入素材')
            self.summary.setStyleSheet('color:#ffb699;')
            self.summary.setText(error or (f'清單已滿，最多 {sources.MAX_ITEMS} 項。請先移除素材。'
                                           if paths else '本層沒有可用的本機圖片、GIF 或影片。子資料夾和連結不會匯入。'))
            self.cancel.setText('關閉')
            return
        if paths[0].suffix.lower()=='.luma':
            self.package=paths[0]
            self.accept()
            return
        if self.checking:
            self.chosen=paths
            self.accept()
            return
        self.paths=paths
        self.search.setVisible(len(paths)>self.room or len(paths)>12)
        self.summary.setText(('會在原有 '+str(self.existing)+' 項後面追加。' if self.existing else '')+
                             '只列本層，依檔名中的數字排序。點選檔名即可勾選。'+
                             (f' 已略過 {skipped} 個連結或無法讀取的檔案。' if skipped else ''))
        self.rows.load(paths,self.room)
        self.table.setCurrentIndex(self.rows.index(0,0))
        self.table.setFocus()

    def toggle_current(self):
        index=self.table.currentIndex()
        if index.isValid():self.rows.click(index.siblingAtColumn(1))

    def refresh(self):
        self.chosen=[self.paths[i] for i in self.rows.order]
        visible=self.rows.visible
        n=len(self.chosen)
        excess=n-self.room
        self.info.setText(f'符合 {len(visible):,} / {len(self.paths):,} 項　可加入 {self.room} 項')
        self.first.setVisible(len(visible)>self.room and not self.search.text().strip())
        self.first.setEnabled(bool(visible))
        self.all.setEnabled(any(i not in self.rows.order for i in visible))
        self.clear.setEnabled(bool(n))
        self.count.setStyleSheet('color:#ffb699;' if excess>0 else 'color:#84e9d7;')
        self.count.setText(f'已選 {n} 項，請減少 {excess} 項' if excess>0 else f'已選 {n} 項')
        self.confirm.setEnabled(0<n<=self.room)
        self.confirm.setText('追加至清單' if self.existing else '加入清單')

    def confirm_selection(self):
        if self.poll.isActive() or not 0<len(self.chosen)<=self.room:return
        self.thumbs.stop()
        for control in (self.confirm,self.first,self.clear,self.all,self.table,self.search):
            control.setEnabled(False)
        self.info.setText('正在核對選取的檔案…')
        self.start_scan(list(self.chosen))


class FolderUI:
    def setup_folder(self,menu):
        self.folder_dialog=None
        self.folder_action=menu.addAction('加入資料夾…',self.pick_folder)

    def pick_folder(self):
        if self.busy or self.review or self.folder_dialog:return
        options=QFileDialog.ShowDirsOnly|QFileDialog.DontResolveSymlinks
        path=QFileDialog.getExistingDirectory(self,'加入資料夾','',options)
        if path:self.open_folder(path)

    def open_folder(self,path):
        if self.busy or self.review or self.folder_dialog:return
        if not local_drive(path):
            self.note('請選擇本機磁碟上的資料夾。',True)
            return
        dialog=FolderDialog(self,Path(os.path.abspath(path)))
        self.folder_dialog=dialog
        self.lock(True)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.finished.connect(self.finish_folder)
        dialog.open()
        dialog.start_scan()

    def finish_folder(self,result):
        dialog,self.folder_dialog=self.folder_dialog,None
        self.lock(False)
        if result!=QDialog.Accepted:
            self.note('未加入素材，原清單不變。')
        elif dialog.package:
            self.open_many([dialog.package],'new')
        elif dialog.chosen:
            self.open_many(dialog.chosen,'append')
