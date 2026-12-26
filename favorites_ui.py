"""Local, opt-in favorites. A saved render is independent of the editor's timeline."""
from pathlib import Path
import re
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QFileDialog, QMenu, QMessageBox
import capacity
import delivery
import shelf
from shelf_ui import ShelfDialog, ask_favorite


class FavoritesUI:
    def setup_favorites(self,button):
        # The test window uses a private cache. Simply opening the app does not create a library.
        self.library=shelf.Library(self.draft_path.parent/'favorites')
        self.shelf_dialog=None
        self._after_shelf=None
        self._trial_upload=None
        self._selected_favorite=None
        self._last_mix=()
        self.shelf_button=button('收藏庫',self.open_shelf)
        self.shelf_button.setToolTip('已收藏的成品可直接投放，保留目前的編輯。  Ctrl+L')
        self.favorite_button=button('加入收藏',self.add_favorite,'text')
        self.favorite_button.setToolTip('將投放成品收藏在這部電腦，下次免重新轉檔。  Ctrl+K')
        self.shelf_action=QAction('我的收藏…',self)
        self.favorite_action=QAction('將成品加入收藏…',self)
        for action,key,fn in ((self.shelf_action,'Ctrl+L',self.open_shelf),
                              (self.favorite_action,'Ctrl+K',self.add_favorite)):
            action.setShortcut(key)
            action.setAutoRepeat(False)
            action.triggered.connect(fn)
            self.addAction(action)
        menu=self.files.menu()
        menu.insertAction(self.export_action,self.favorite_action)
        menu.addSeparator()
        menu.addAction(self.shelf_action)
        self.setup_tray_menu()

    def favorites_controls(self):
        can_open=not self.busy and self.shelf_dialog is None
        content=bool(self.items)
        for obj in (self.shelf_action,self.shelf_button):obj.setEnabled(can_open)
        for obj in (self.favorite_action,self.favorite_button):obj.setEnabled(can_open and content)
        self.favorite_button.setVisible(content)
        self.tray_stop.setEnabled(bool(self.active) and not self.busy)
        self.tray_quick.setEnabled(can_open)
        self.tray_browse.setEnabled(can_open)

    def suggested_name(self):
        if len(self.items)>1:
            return f'{self.items[0].clip.path.stem[:24]}（輪播 {len(self.items)} 項）'
        return self.items[0].clip.path.stem.strip()[:35] or '我的成品'

    def add_favorite(self):
        if self.busy or not self.items:return
        self.end_preview()
        choice=ask_favorite(self,self.suggested_name())
        if not choice:
            self.start_preview()
            return
        self.save_favorite(*choice)

    def save_favorite(self,name,pinned=False):
        if self.busy or not self.items:return
        try:name=shelf.clean_name(name)
        except ValueError as exc:
            self.note(str(exc),True)
            self.start_preview()
            return
        self.converting=True
        self.end_preview()
        self.note('正在準備收藏成品…')
        self.execute('favorite',self.snapshots(),self.cache,self.library,name,pinned)

    def favorite_saved(self,result):
        entry,created=result
        self.finish_render()
        self._selected_favorite=entry.digest
        title=self.status.fontMetrics().elidedText(entry.name,Qt.ElideMiddle,206)
        if created:
            action='已收藏並釘選' if entry.pinned else '已收藏'
            msg=f'{action}「{title}」　{capacity.size(entry.size)}。開啟收藏庫即可投放。'
        else:
            action='已沿用並釘選' if entry.pinned else '已沿用'
            msg=f'相同成品已收藏為「{title}」，{action}原有副本。'
        self.note(msg)

    def open_shelf(self):
        if self.busy or self.shelf_dialog is not None:return
        self.end_preview()
        self.lock(True)
        self._after_shelf=None
        try:
            dialog=ShelfDialog(self.library,active_digest=self.active_digest,parent=self)
        except (OSError,ValueError,RuntimeError):
            self.lock(False)
            self.note('無法讀取收藏庫，請檢查本機資料夾的權限。',True)
            self.start_preview()
            return
        self.shelf_dialog=dialog
        dialog.last_mix=self._last_mix
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.sendRequested.connect(self._cast_selection)
        dialog.mixRequested.connect(self._cast_mix)
        dialog.exportRequested.connect(self._export_selection)
        dialog.finished.connect(self._shelf_closed)
        if self._selected_favorite:
            dialog.select_digest(self._selected_favorite)
        dialog.open()

    def _cast_selection(self,entry):
        if self.shelf_dialog is None or self.sender()!=self.shelf_dialog:return
        self._after_shelf=('shelf_send',entry)
        self.shelf_dialog.accept()

    def _cast_mix(self,outgoing):
        trial,entry=outgoing
        if self.shelf_dialog is None or self.sender()!=self.shelf_dialog:
            trial.close()
            return
        self._after_shelf=('shelf_send',entry,trial)
        self.shelf_dialog.accept()

    def _export_selection(self,entry):
        dialog=self.shelf_dialog
        if dialog is None or self.sender()!=dialog:return
        base=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',entry.name).strip(' .') or '圓映成品'
        if Path(base).is_reserved():base='圓映-'+base
        kind='PNG 圖片 (*.png)' if entry.suffix=='.png' else '靜音 MP4 影片 (*.mp4)'
        name,_=QFileDialog.getSaveFileName(dialog,'另存收藏成品',base+entry.suffix,kind,
                                          options=QFileDialog.DontConfirmOverwrite)
        if not name:return
        try:
            dest=delivery.target(Path(name),entry.suffix,self.items,self.cache.root,
                                 protected=(self.library.root,))
        except (ValueError,OSError) as exc:
            QMessageBox.warning(dialog,'無法另存',str(exc) if isinstance(exc,ValueError) else '請檢查另存位置。')
            return
        if dest.exists and not self.confirm_delivery(dest.path):return
        self._after_shelf=('shelf_export',entry,dest)
        dialog.accept()

    def _shelf_closed(self,result):
        if self.shelf_dialog is None or self.sender()!=self.shelf_dialog:return
        selected=self.shelf_dialog.current_entry()
        self._last_mix=self.shelf_dialog.last_mix
        self._selected_favorite=selected.digest if selected else None
        pending,self._after_shelf=self._after_shelf,None
        self.shelf_dialog=None
        self.lock(False)
        if result==QDialog.Accepted and pending:
            self.use_favorite(*pending)
        else:self.start_preview()

    def use_favorite(self,kind,entry,*args):
        if self.busy or self.shelf_dialog is not None or kind not in ('shelf_send','shelf_export'):return
        source=self.library
        if kind=='shelf_send' and args:
            self._trial_upload=source=args[0]
            args=()
        else:self._selected_favorite=entry.digest
        self.converting=True
        self.end_preview()
        if kind=='shelf_send':self.link.preparing.set()
        self.note('正在核對收藏成品…')
        self.execute(kind,source,entry,*args)

    def setup_tray_menu(self):
        self.tray_menu=QMenu(self)
        self.tray_menu.addAction('開啟圓映',self.restore)
        self.tray_browse=self.tray_menu.addAction('我的收藏…',self.restore_shelf)
        self.tray_quick=self.tray_menu.addMenu('投放釘選收藏')
        self.tray_quick.aboutToShow.connect(self.fill_quick_menu)
        self.tray_menu.addSeparator()
        self.tray_stop=self.tray_menu.addAction('停止並熄屏',self.stop_cast)
        self.tray_menu.addAction('停止投放並離開',self.quit)

    def restore_shelf(self):
        if self.busy:return
        self.restore()
        self.open_shelf()

    def fill_quick_menu(self):
        menu=self.tray_quick
        menu.clear()
        if self.busy:return
        try:
            pins=[entry for entry in self.library.entries() if entry.pinned]
        except (OSError,ValueError,RuntimeError):
            menu.addAction('讀取收藏庫失敗').setEnabled(False)
            return
        if not pins:
            menu.addAction('先在收藏庫釘選常用成品').setEnabled(False)
        for entry in pins[:8]:
            title=menu.fontMetrics().elidedText(entry.name,Qt.ElideMiddle,200)
            title=title.replace('&','&&')
            if self.active_digest==bytes.fromhex(entry.digest):title+='　（投放中）'
            icon=QPixmap()
            icon.loadFromData(entry.cover,'PNG')
            action=menu.addAction(QIcon(icon),title)
            action.setData(entry.digest)
            action.triggered.connect(lambda checked=False,e=entry:self.use_favorite('shelf_send',e))
        menu.addSeparator()
        menu.addAction('開啟完整收藏庫…',self.restore_shelf)

    def tray_notice(self,message):
        if self.tray and not self.isVisible() and not self.quitting:
            self.tray.showMessage('圓映',message)
