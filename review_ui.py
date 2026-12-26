"""Frame-based navigation of the exact local file that will be sent to the panel."""
from bisect import bisect_right
from itertools import accumulate
from PySide6.QtCore import Qt, Signal, QSignalBlocker, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QSizePolicy
import media

FPS=24


def clock(frame):
    seconds,hundredths=divmod(round(frame*100/FPS),100)
    minutes,seconds=divmod(seconds,60)
    return f'{minutes:02}:{seconds:02}.{hundredths:02}'


class ReviewBar(QWidget):
    """Display absolute time with real cut points. There are no trim handles in review."""
    sought=Signal(int)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(28)
        self.setMinimumWidth(210)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName('成品時間軸')
        self.setToolTip('點選或拖曳定位。左右鍵逐幀查看，Home 和 End 跳到首尾。')
        self.bounds=(0,1)
        self.frame=0
        self.dragging=False

    def place(self,frame):
        self.frame=frame
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        span=(self.width()-24)/self.bounds[-1]
        p.setPen(Qt.NoPen)
        for i,(a,b) in enumerate(zip(self.bounds,self.bounds[1:])):
            left=12+a*span
            width=(b-a)*span
            gap=1.5 if width>6 and b<self.bounds[-1] else 0
            p.setBrush(QColor('#59d6c2' if a<=self.frame<b else ('#43596d','#35485c')[i%2]))
            p.drawRoundedRect(QRectF(left,10,max(.5,width-gap),8),min(3,width/4),3)
        x=round(12+self.frame*(self.width()-24)/max(1,self.bounds[-1]-1))
        p.setBrush(QColor('#ebfffc'))
        p.setPen(QPen(QColor('#132737'),1.5))
        p.drawRoundedRect(QRectF(x-4,3,8,22),3,3)
        if self.hasFocus():
            p.setPen(QPen(QColor('#74c9c2'),1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(1,1,-2,-2),8,8)
        p.end()

    def seek(self,x):
        n=self.bounds[-1]-1
        target=max(0,min(n,round((x-12)*n/(self.width()-24))))
        if target!=self.frame or not self.dragging:self.sought.emit(target)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.seek(event.position().x())
            self.dragging=True
            event.accept()

    def mouseMoveEvent(self,event):
        if self.dragging and event.buttons() & Qt.LeftButton:self.seek(event.position().x())

    def mouseReleaseEvent(self,event):
        if self.dragging and event.button()==Qt.LeftButton:
            self.seek(event.position().x())
            self.dragging=False

    def changeEvent(self,event):
        if event.type()==event.Type.EnabledChange:self.dragging=False
        super().changeEvent(event)

    def hideEvent(self,event):
        self.dragging=False
        super().hideEvent(event)

    def keyPressEvent(self,event):
        target={Qt.Key_Left:self.frame-1,Qt.Key_Right:self.frame+1,
                Qt.Key_Home:0,Qt.Key_End:self.bounds[-1]-1}
        if event.key() in target:
            self.sought.emit(target[event.key()])
            event.accept()
        else:super().keyPressEvent(event)


class ReviewUI:
    def setup_review(self,button,label):
        self.review_index=0
        self.review_frame=0
        self.review_bounds=(0,1)
        self.review_tools=QWidget()
        details=QVBoxLayout(self.review_tools)
        details.setContentsMargins(0,0,0,0)
        details.setSpacing(9)
        self.review_profile=label('','teal')
        self.review_meta=label('','muted')
        self.review_explain=label('','muted')
        self.review_explain.setWordWrap(True)
        self.review_explain.setMinimumHeight(42)
        self.review_explain.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.edit_here=button('編輯這一項',self.edit_review_item)
        self.edit_here.setToolTip('回到畫面中的素材。影片會定位到對應的原片時間。')
        self.export_review=button('另存投放成品',self.save_result)
        self.export_review.setToolTip('另存目前試看的完整成品，原檔和面板不會變更。  Ctrl+E')
        details.addStretch(1)
        details.addWidget(self.review_profile)
        details.addWidget(self.review_meta)
        details.addSpacing(3)
        details.addWidget(self.review_explain)
        details.addStretch(1)
        details.addWidget(self.edit_here)
        details.addWidget(self.export_review)
        self.review_tools.hide()
        self.review_seeker=QWidget()
        layout=QVBoxLayout(self.review_seeker)
        layout.setSpacing(2)
        layout.setContentsMargins(12,0,12,0)
        self.review_bar=ReviewBar()
        self.review_bar.sought.connect(self.seek_review_frame)
        layout.addWidget(self.review_bar)
        row=QHBoxLayout()
        self.review_back=button('前一幀',lambda:self.step_review(-1))
        self.review_next=button('後一幀',lambda:self.step_review(1))
        self.review_time=label('','teal')
        self.review_time.setAlignment(Qt.AlignCenter)
        for btn,tip in ((self.review_back,'前一幀（,）'),(self.review_next,'後一幀（.）')):
            btn.setStyleSheet('QPushButton{padding:4px 9px;font-size:13px;border-radius:8px;}')
            btn.setToolTip(tip)
        row.addWidget(self.review_back)
        row.addWidget(self.review_time,1)
        row.addWidget(self.review_next)
        layout.addLayout(row)
        self.review_seeker.hide()

    def show_review(self):
        clip=self.review
        multiple=len(self.items)>1
        self.review_index=-1
        self.review_bounds=(0,*accumulate(self.job.frame_counts)) if clip.motion else (0,1)
        self.review_bar.bounds=self.review_bounds
        self.display_clip(clip,media.View())
        self.trim.hide()
        self.still_options.hide()
        self.review_seeker.setVisible(clip.motion)
        self.watch.setText('返回編輯')
        self.material_title.setText('輪播試看' if multiple else '成品試看')
        self.choose.hide()
        self.edit_panel.hide()
        self.review_tools.show()
        self.edit_here.setVisible(clip.motion)
        self.edit_here.setText('編輯這一項' if multiple else '回到原片這一幀')
        self.file.setToolTip('試看不會改動面板。')
        self.review_bar.place(0)
        if clip.motion:
            self.info.setText(f'MP4　·　480 × 480　·　{FPS} fps　·　靜音')
            kind='省空間' if self.output_rate else '標準畫質'
            length=self.review_bounds[-1]/FPS
            self.review_profile.setText(f'{kind}　·　共 {length:.2f} 秒')
            self.review_explain.setText('點縮圖可跳到段首。\n按「編輯這一項」可回到對應畫面。' if multiple else
                                        '拖曳時間軸定位，按空白鍵續播。\n按逗號或句點可逐幀檢查。')
            if multiple:
                self.summary.setText(f'輪播 {len(self.items)} 項\n{length:.2f} 秒')
                for i,it in enumerate(self.items):
                    row=self.track.item(i)
                    length=(self.review_bounds[i+1]-self.review_bounds[i])/FPS
                    row.setText(row.text().partition('\n')[0]+f'\n{i+1:02}   {length:.2f}s')
                    row.setToolTip(f'點選第 {i+1} 項，跳至 {clock(self.review_bounds[i])}\n{it.clip.path}')
        else:
            self.info.setText('PNG　·　480 × 480　·　靜態')
            self.review_profile.setText('已套用構圖和旋轉')
            self.review_meta.setText('面板原生解析度')
            self.review_explain.setText('圓圈內是面板可見範圍。\n另存的 PNG 會保留完整方形畫面。')
        self.highlight_review(0)

    def highlight_review(self,seconds):
        frame=max(0,min(round(seconds*FPS),self.review_bounds[-1]-1))
        self.review_frame=frame
        if self.review.motion:
            self.review_time.setText(f'{clock(frame)}  /  {clock(self.review_bounds[-1])}')
            self.review_meta.setText(f'第 {frame+1} / {self.review_bounds[-1]} 幀')
            self.review_bar.place(frame)
        index=bisect_right(self.review_bounds,frame)-1
        if self.review_index==index:return
        self.review_index=index
        item=self.items[index]
        title=item.clip.path.name
        if len(self.items)>1:
            with QSignalBlocker(self.track):
                self.track.setCurrentRow(index)
                self.track.scrollToItem(self.track.item(index))
            title=f'第 {index+1} / {len(self.items)} 項　{title}'
        self.file.setText(self.file.fontMetrics().elidedText(title,Qt.ElideMiddle,280))
        self.file.setToolTip(str(item.clip.path))

    def seek_review_frame(self,frame):
        if self.busy or not self.review or not self.review.motion:return
        frame=max(0,min(frame,self.review_bounds[-1]-1))
        self._show_at(frame/FPS,frame/FPS)
        self.note('已暫停試看。空白鍵續播，投放和另存仍會使用完整成品。')

    def jump_review(self,index):
        if self.review and 0<=index<len(self.items):
            self.seek_review_frame(self.review_bounds[index])

    def step_review(self,delta):
        self.seek_review_frame(self.review_frame+delta)

    def edit_review_item(self):
        if self.busy or not self.review:return
        self.leave_review(self.review_index)

    def leave_review(self,index=None):
        # Plain Return restores the edit cursor saved before review. Editing a shot
        # instead maps the currently selected output frame back into that source.
        if index is None:
            index=self.current
        else:
            c=self.items[index].clip
            offset=(self.review_frame-self.review_bounds[index])/FPS
            t=min(c.start+offset,c.end or c.duration)
            self._return_to=(c.key,True,t,t) if c.motion and c.duration else None
        self.review=None
        self.review_bytes=None
        self.review_digest=None
        self.watch.setText('試播全部')
        self.material_title.setText('投放素材')
        self.review_tools.hide()
        self.review_seeker.hide()
        self.choose.show()
        self.edit_panel.show()
        for i,it in enumerate(self.items):
            row=self.track.item(i)
            if row:row.setToolTip(str(it.clip.path)+'\n拖曳排序　·　右鍵複製或移除')
        self.activate_item(index,False)

    def review_input(self,clip):
        # This file was encoded by our own 24 fps pipeline. Seek just inside the
        # gap before the requested PTS, so decimal rounding can never skip a frame.
        frame=round(self._origin*FPS)
        at=max(0,(frame-.1)/FPS)
        pace=['-frames:v','1'] if self.still else ['-vf','setpts=PTS-STARTPTS,realtime']
        return [*media.BASE,'-loglevel','error',*media.source(clip.path,at),*pace,
                '-threads:v','1','-fps_mode','passthrough','-pix_fmt','rgba','-f','rawvideo','pipe:1']
