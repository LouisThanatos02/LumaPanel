"""Save the panel-ready file locally without opening a connection to the device."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog, QMessageBox
import capacity
import delivery


class DeliveryUI:
    def setup_delivery(self,menu):
        self.export_action=QAction('另存投放成品…',self)
        self.export_action.setShortcut('Ctrl+E')
        self.export_action.setAutoRepeat(False)
        self.export_action.triggered.connect(self.save_result)
        self.addAction(self.export_action)
        menu.addAction(self.export_action)

    def confirm_delivery(self,path):
        dialog=QMessageBox(self.shelf_dialog or self)
        dialog.setWindowTitle('取代現有成品？')
        dialog.setTextFormat(Qt.PlainText)
        dialog.setIcon(QMessageBox.Warning)
        dialog.setText('這個位置已經有檔案。確定要取代嗎？')
        dialog.setInformativeText(str(path))
        dialog.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
        dialog.setDefaultButton(QMessageBox.No)
        dialog.button(QMessageBox.Yes).setText('取代')
        dialog.button(QMessageBox.No).setText('取消')
        return dialog.exec()==QMessageBox.Yes

    def save_result(self):
        if self.busy or not self.items:return
        movie=len(self.items)>1 or self.items[0].clip.motion
        suffix='.mp4' if movie else '.png'
        base='圓映輪播' if len(self.items)>1 else self.items[0].clip.path.stem[:75]+'-圓映'
        file_filter='靜音 MP4 影片 (*.mp4)' if movie else 'PNG 圖片 (*.png)'
        name,_=QFileDialog.getSaveFileName(self,'另存 480 × 480 投放成品',base+suffix,
                                          file_filter,options=QFileDialog.DontConfirmOverwrite)
        if name:self.export_to(name)

    def export_to(self,name):
        if self.busy or not self.items:return
        suffix='.mp4' if len(self.items)>1 or self.items[0].clip.motion else '.png'
        items=self.snapshots()
        try:
            dest=delivery.target(Path(name),suffix,items,self.cache.root,protected=(self.library.root,))
        except (OSError,ValueError) as exc:
            self.note(str(exc) if isinstance(exc,ValueError) else '無法存取目的地，請另選位置。',True)
            return
        if dest.exists and not self.confirm_delivery(dest.path):return
        self.converting=True
        self.end_preview()
        self.note('正在準備本機成品…')
        self.execute('export',items,self.cache,dest)

    def saved_result(self,path):
        self.finish_render()
        full=str(path)
        size=capacity.size(self.job.output_bytes)
        location=self.status.fontMetrics().elidedText(full,Qt.ElideMiddle,max(180,self.status.width()-135))
        self.note(f'已另存 {size}　{location}')
        self.status.setToolTip(full)
