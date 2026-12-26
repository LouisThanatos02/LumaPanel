"""Session-local history and opt-in draft recovery. Never initiates playback."""
from dataclasses import dataclass
from pathlib import Path
import time
from PySide6.QtCore import QTimer, QStandardPaths
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMessageBox
import reel


@dataclass
class State:
    items: list
    index: int


class HistoryUI:
    def setup_history(self,button):
        self.past=[]
        self.future=[]
        self.baseline=None
        self.restoring=False
        self.merge=None
        self.last_change=0
        self.undo=button('復原',lambda:self.step(False),'text')
        self.redo=button('重做',lambda:self.step(True),'text')
        self.undo.setToolTip("復原上一步  Ctrl+Z")
        self.redo.setToolTip("重做  Ctrl+Y / Ctrl+Shift+Z")
        self.keys=[]
        for keys,fn in [(['Ctrl+Z'],self.undo.click),(['Ctrl+Y','Ctrl+Shift+Z'],self.redo.click),
                        (['Ctrl+Shift+S'],self.save_list)]:
            action=QAction(self)
            action.setShortcuts(keys)
            action.triggered.connect(fn)
            self.addAction(action)
            self.keys.append(action)
        root=(self.cache.root if self.testing else
              Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))/'LumaPanel')
        self.draft_path=root/'draft.luma'
        self.enabled_path=root/'autosave.enabled'
        self.draft_delay=QTimer(self)
        self.draft_delay.setSingleShot(True)
        self.draft_delay.setInterval(800)
        self.draft_delay.timeout.connect(self.write_draft)
        self.draft_pending=False
        self.saving_error=False
        menu=self.files.menu()
        menu.addSeparator()
        self.resume_action=menu.addAction('繼續上次草稿',self.resume_draft)
        self.auto_action=menu.addAction('自動儲存本機草稿')
        self.auto_action.setCheckable(True)
        self.auto_action.setChecked(self.enabled_path.is_file())
        self.auto_action.triggered.connect(self.set_auto)
        self.clear_action=menu.addAction('清除本機草稿…',self.clear_draft)
        self.resume_button=button('繼續上次草稿',self.resume_draft)
        self.draft_status=button('',self.draft_clicked,'text')
        self.show_draft()

    def update_history(self):
        edit=not self.busy and self.review is None
        self.undo.setEnabled(edit and bool(self.past))
        self.redo.setEnabled(edit and bool(self.future))
        self.keys[0].setEnabled(self.undo.isEnabled())
        self.keys[1].setEnabled(self.redo.isEnabled())
        self.keys[2].setEnabled(edit and bool(self.items))
        self.resume_button.setEnabled(edit)
        self.draft_status.setEnabled(edit)

    def checkpoint(self,kind=None):
        if self.restoring or self.review or not self.items:return
        state=State(self.snapshots(),self.current)
        before=self.baseline
        if before and state.items==before.items:
            if state.index!=before.index:
                self.merge=None
                self.queue_draft()
            before.index=state.index
            return
        now=time.monotonic()
        group=(kind,self.current) if kind else None
        if before and not (group and self.merge==group and now-self.last_change<.55):
            self.past.append(before)
            self.past=self.past[-40:]
            # Snapshots share immutable first frames. Bound retained thumbnails after replacements.
            seen={id(i.clip.first) for i in state.items}
            extra=0
            for i in range(len(self.past)-1,-1,-1):
                for item in self.past[i].items:
                    first=item.clip.first
                    if id(first) not in seen:
                        extra+=len(first)
                        seen.add(id(first))
                if extra>48*1024**2:
                    del self.past[:i+1]
                    break
        self.baseline=state
        self.last_change=now
        self.merge=group
        self.future.clear()
        self.update_history()
        self.queue_draft()

    def step(self,forward):
        stack,dest=(self.future,self.past) if forward else (self.past,self.future)
        if self.busy or self.review or not stack:return
        dest.append(self.baseline)
        self.baseline=stack.pop()
        self.merge=None
        self.restoring=True
        try:
            target=self.baseline.items[self.baseline.index].clip
            if self.preview.clip==target:self.remember_playhead()
            self.items=[item.snapshot() for item in self.baseline.items]
            self.activate_item(self.baseline.index)
        finally:self.restoring=False
        self.update_history()
        self.queue_draft()
        self.note(('已重做' if forward else '已復原')+'。按投放才會切換面板。')

    def show_draft(self):
        exists=self.draft_path.is_file()
        self.resume_action.setEnabled(exists)
        self.clear_action.setEnabled(exists)
        self.resume_button.setVisible(exists and not self.items)
        enabled=self.auto_action.isChecked()
        self.draft_status.setText('重試儲存草稿' if self.saving_error else
            ('草稿待儲存' if self.draft_pending else '草稿已儲存' if enabled and exists
             else '自動儲存開啟' if enabled else '開啟自動儲存'))
        self.draft_status.setToolTip('上次寫入失敗，點一下重試。' if self.saving_error else
            '只保留最新一份草稿，包含本機素材路徑和設定。點一下切換自動儲存，清單選單可清除草稿。')

    def draft_clicked(self):
        if self.saving_error:self.write_draft()
        else:self.auto_action.trigger()

    def set_auto(self,enabled):
        self.draft_delay.stop()
        try:
            if enabled:
                self.enabled_path.parent.mkdir(parents=True,exist_ok=True)
                self.enabled_path.write_text('1',encoding='ascii')
            else:self.enabled_path.unlink(missing_ok=True)
        except OSError:
            self.auto_action.setChecked(not enabled)
            self.note('無法儲存草稿偏好，請檢查資料夾權限。',True)
            self.show_draft()
            return
        self.draft_pending=False
        self.saving_error=False
        if enabled and self.items:
            self.draft_pending=True
            self.write_draft()
        else:
            self.show_draft()
            self.note('將自動儲存素材路徑與編輯設定。' if enabled else '已關閉自動儲存。既有草稿可在清單選單中清除。')

    def queue_draft(self):
        if self.auto_action.isChecked() and self.items:
            self.draft_pending=True
            self.draft_delay.start()
        self.show_draft()

    def write_draft(self):
        self.draft_delay.stop()
        if not self.draft_pending or not self.items or not self.auto_action.isChecked():return
        try:
            self.draft_path.parent.mkdir(parents=True,exist_ok=True)
            reel.save(self.draft_path,self.snapshots(),current=self.current)
            self.draft_pending=False
            self.saving_error=False
        except (ValueError,OSError):
            self.saving_error=True
            self.note('草稿無法儲存。請用清單選單另存新檔。',True)
        self.show_draft()

    def resume_draft(self):
        if self.busy or self.review:return
        # Don't let a pending write replace the draft while the user is repairing its paths.
        self.draft_delay.stop()
        self.open_many([self.draft_path],'resume')

    def clear_draft(self):
        if QMessageBox.question(self,'清除本機草稿','關閉自動儲存並刪除這份草稿？原始素材和另存的清單都會保留。',
                                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.auto_action.setChecked(False)
        self.set_auto(False)
        if self.auto_action.isChecked():return
        try:self.draft_path.unlink(missing_ok=True)
        except OSError:
            self.note('草稿檔案無法刪除。',True)
            return
        self.show_draft()
        self.note('已清除本機草稿並關閉自動儲存。')
