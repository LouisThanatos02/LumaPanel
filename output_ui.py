"""The capacity display is advisory. Keep the reviewed encoding fixed until editing resumes."""
import capacity
import panel


class OutputUI:
    def setup_output(self,button):
        self.available_bytes=None
        self.output_rate=None
        self.review_bytes=None
        self.review_digest=None
        self.active_digest=None
        self.economy=button('省空間',self.change_quality)
        self.economy.setCheckable(True)
        self.economy.setStyleSheet('QPushButton{padding:5px 10px;} QPushButton:checked:disabled{color:#82d3c4;background:#1b363a;border-color:#48877c;}')
        self.economy.setToolTip('降低影片位元率以配合可用空間，畫質可能降低。保留長度、構圖和 480 × 480 解析度。')
        self.single_watch=button('試看成品',self.toggle_review)
        self.single_watch.setStyleSheet('QPushButton{padding:5px 10px;}')
        self.single_watch.setToolTip('在電腦查看實際輸出畫面和檔案大小。面板不會切換。')
        self.preview.setToolTip('拖曳構圖，滾輪以游標為中心縮放。點一下畫面後用方向鍵移動 1 像素，按住 Shift 移動 10 像素。')

    def change_quality(self):
        self.refresh_capacity()
        if self.economy.isChecked():
            self.note('已開啟省空間。將降低影片位元率，畫質可能下降。原檔和長度不變。')
        else:self.note('已恢復標準畫質。按投放才會切換面板。')

    def space_advice(self):
        if len(self.items)==1 and not self.items[0].clip.motion:
            return '靜態圖片無法套用「省空間」。請重新偵測面板可用空間。'
        if self.economy.isChecked():return '請縮短片段或減少輪播項目。'
        return '請試用「省空間」或縮短片段。'

    def review_oversize(self):
        return (self.review is not None and self.available_bytes is not None
                and self.review_bytes>self.available_bytes and self.review_digest!=self.active_digest)

    def refresh_capacity(self):
        one=len(self.items)==1
        self.single_watch.setVisible(one)
        self.single_watch.setEnabled(not self.busy)
        self.single_watch.setText('返回編輯' if self.review else '試看成品')
        plan=capacity.plan(self.items,self.available_bytes,self.economy.isChecked())
        self.economy.setVisible(plan.video and not self.review)
        self.economy.setEnabled(not self.busy and self.review is None)
        if self.review is None:self.output_rate=plan.rate
        limit='尚未偵測面板' if self.available_bytes is None else '面板可用 '+capacity.size(self.available_bytes)
        if self.review:
            value=self.review_bytes
            caption='成品 '+capacity.size(value)
            tip='投放時沿用本次試看的檔案。'
        elif plan.video:
            value=plan.estimate
            caption='預估上限 '+capacity.size(value) if value else '大小待確認'
            tip='依時間和位元率估算，實際大小通常更小。試播可確認檔案大小。'
        else:
            value=None
            caption='拖曳移動　·　滾輪縮放' if one else '圓形預覽　·　480 × 480 px'
            tip='拖曳移動，滾輪縮放。'
        warn=self.review_oversize() if self.review else value is not None and value>plan.budget
        if warn:
            caption=('成品 ' if self.review else '估計 ')+capacity.size(value)+(' 過大' if self.review else ' 偏大')
            tip+=' '+self.space_advice()
        if self.output_rate:
            tip+=f' 省空間模式上限 {self.output_rate} kb/s。'
        self.hint.setText(caption)
        self.hint.setToolTip(f'{limit}。每份輸出限制 100 MiB。\n{tip}')
        style='color:#ffbe91;' if warn else 'color:#76e2ce;' if self.review else ''
        if self.hint.styleSheet()!=style:self.hint.setStyleSheet(style)

    def show_space(self):
        label='●  '+('QiaoSiBo ' if self.width()>=920 else '')
        label+='投放中' if self.active else '已連線'
        if self.available_bytes is not None:
            label+='　·　可上傳 '+capacity.size(self.available_bytes)
        self.indicator.setText(label)
        self.indicator.setToolTip(f'最近偵測值，已扣除 {panel.RESERVE//capacity.MIB} MiB 保留空間。按「重新偵測」可更新。')

    def found(self,free):
        self.available_bytes=max(0,free-panel.RESERVE)
        self.refresh_capacity()
        if self.stop.text()!='取消重連':self.show_space()
        if not self.active and not self.preview.clip and not self.busy:
            self.note('面板已連線。拖入多個檔案或資料夾即可建立輪播。')

    def unavailable(self,message):
        self.available_bytes=None
        self.refresh_capacity()
        if not self.active:
            self.indicator.setText('連線待確認')
            self.indicator.setToolTip('')
        elif self.stop.text()!='取消重連':self.show_space()
        if not self.busy:self.note(message,True)
