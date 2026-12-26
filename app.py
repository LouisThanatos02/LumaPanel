import sys
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, QLockFile, QStandardPaths
from PySide6.QtGui import QPainter, QColor, QPen, QIcon, QPixmap, QImage, QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QWidget, QPushButton, QVBoxLayout, QHBoxLayout,
                               QLabel, QSlider, QFileDialog, QFrame, QSystemTrayIcon,
                               QMenu, QSizePolicy, QMessageBox, QDialog, QTextBrowser, QTabWidget)
import media
import editor
import reel
from playlist_ui import PlaylistUI
from history_ui import HistoryUI
from output_ui import OutputUI
from framing import Preview
from transport_ui import TransportUI
from review_ui import ReviewUI
from delivery_ui import DeliveryUI
from folder_ui import FolderUI
from batch_ui import BatchUI
from favorites_ui import FavoritesUI
from shelf_job import ShelfJob
from session import Playback, Job
from monitor import Monitor
from lighting_ui import LightingDialog
from light_engine import Controller

VERSION = '1.15'

MINT = '#62e3cb'

CSS = """
QWidget {color:#eef5f7; font: 15px "Microsoft JhengHei UI"; background:transparent;}
QWidget#main {background:#10161f;}
QFrame#side {background:#1b2430; border:1px solid #2d3948; border-radius:19px;}
QLabel#title {font-size:24px; font-weight:700;}
QLabel#sub {font:600 13px "Segoe UI"; color:#93a5b7;}
QLabel#muted {font-size:14px; color:#abbccc;}
QLabel#teal {color:#74e8d3; font-size:14px; font-weight:700;}
QLabel#error {color:#ffbea7; font-size:14px;}
QLabel#head {font-size:17px;font-weight:700;}
QPushButton {background:#273342; color:#eaf0f6; border:1px solid #374658;
 border-radius:10px; padding:9px 13px; font-weight:600;}
QPushButton:hover {background:#34455a; border-color:#516781;}
QPushButton:checked {background:#1b3f42; border-color:#50caba; color:#82f2dc;}
QPushButton#meterOn {background:#173d40; border-color:#46bca7; color:#8af4de;}
QPushButton:disabled {background:#222d39;color:#8191a3;border-color:#2a3746;}
QPushButton#text {background:transparent;border-color:transparent;color:#a4bccd;padding:5px;}
QPushButton#text:hover {color:#7af1dc; background:#253341;}
QPushButton#text:disabled {color:#6e8195;}
QPushButton#cast {background:#63e5cb;color:#092a2c;font-size:17px;font-weight:bold;border:none;border-radius:12px;}
QPushButton#cast:hover {background:#86f5dc;}
QPushButton#cast:disabled {background:#2f4e52;color:#95b9bb;}
QPushButton:focus {border:1px solid #9de8e1;}
QSlider::groove:horizontal {background:#415061; height:5px;border-radius:2px;}
QSlider::sub-page:horizontal {background:#64dac6; border-radius:2px;}
QSlider::handle:horizontal {width:17px;margin:-6px 0;background:#8df1de;border-radius:8px;}
QMenu {background:#1b2430;padding:5px;}
QMenu::item {padding:8px 18px;}
QMenu::item:selected {background:#315561;}
QToolTip {color:white; background:#253341; border:1px solid #3a4b5b;}
"""


def icon():
    pm=QPixmap(128,128)
    pm.fill(Qt.transparent)
    p=QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor('#193c42'))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(2,2,124,124,32,32)
    p.setPen(QPen(QColor(MINT),9))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(23,23,82,82)
    p.translate(64,64)
    p.rotate(-35)
    p.setPen(QPen(QColor('#e1fbff'),7))
    p.drawEllipse(QRectF(-57,-16,114,32))
    p.end()
    return QIcon(pm)


def label(text,kind=''):
    obj=QLabel(text)
    obj.setTextFormat(Qt.PlainText)
    obj.setObjectName(kind)
    return obj


def button(text,fn,kind=''):
    b=QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(fn)
    return b


def row(*items):
    box=QHBoxLayout()
    box.setSpacing(10)
    for w in items:
        if w is None:box.addStretch()
        else:box.addWidget(w)
    return box


class Window(HistoryUI,PlaylistUI,OutputUI,TransportUI,ReviewUI,DeliveryUI,FolderUI,BatchUI,FavoritesUI,QWidget):
    def __init__(self,testing=False):
        super().__init__()
        self.testing=testing
        self.setObjectName('main')
        self.setWindowTitle(f"圓映  ·  LumaPanel {VERSION}")
        self.setWindowIcon(icon())
        self.setStyleSheet(CSS)
        self.setAcceptDrops(True)
        self.resize(1040,780)
        self.setMinimumSize(840,605)
        self.preview=Preview()
        self.preview.browse.connect(self.pick)
        self.preview.adjust.connect(lambda delta:self.zoom.setValue(self.zoom.value()+delta))
        self.preview.moved.connect(lambda:self.dirty('move'))
        self.converting=False
        self.switching=False
        self.busy=False
        self.paused=False
        self.job=None
        self.scan=None
        self.link=Playback()
        self.link.startedPlaying.connect(self.playing)
        self.link.playFailed.connect(self.play_failed)
        self.link.stopped.connect(self.stopped)
        self.link.lost.connect(self.lost)
        self.link.notice.connect(self.note)
        self.link.reconnecting.connect(self.reconnecting)
        self.link.recovered.connect(self.recovered)
        self.link.start()
        self.active=''
        self.quitting=False
        self.tray=None
        self.setup_ui()
        self.setup_transport()
        self.controls()
        if not testing and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=QSystemTrayIcon(self.windowIcon(),self)
            self.tray.setToolTip('圓映')
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(lambda reason:self.restore() if reason==QSystemTrayIcon.Trigger else None)
        if not testing:
            QTimer.singleShot(0,self.probe)
        if not self.tray:self.minimize.setText('最小化')

    def setup_ui(self):
        top=QVBoxLayout(self)
        top.setContentsMargins(30,22,30,18)
        top.setSpacing(16)
        logo=label('')
        logo.setPixmap(self.windowIcon().pixmap(40))
        self.indicator=label('正在檢查連線','muted')
        self.refresh=button('重新偵測',self.probe,'text')
        self.build_list(button,label)
        self.setup_history(button)
        self.setup_favorites(button)
        self.monitor=Monitor(self,button)
        self.light_dialog=None
        self.light_settings={}
        self.lights=Controller(self)
        self.lights.changed.connect(self._lights_changed)
        self.lights.updated.connect(self._light_status)
        self.light_action=QAction('風扇 RGB…',self)
        self.light_action.setShortcut('Ctrl+Shift+L')
        self.light_action.triggered.connect(self.open_lights)
        self.addAction(self.light_action)
        self.files.menu().addAction(self.light_action)
        self.tray_menu.insertAction(self.tray_browse,self.light_action)
        self.tray_light_status=QAction('',self)
        self.tray_light_status.setEnabled(False)
        self.tray_light_status.setVisible(False)
        self.tray_menu.insertAction(self.tray_browse,self.tray_light_status)
        self.tray_brightness=QMenu('燈效亮度',self.tray_menu)
        for percent in (10,25,50,75,100):
            action=self.tray_brightness.addAction(f'{percent}%')
            action.setCheckable(True)
            action.setData(percent)
            action.triggered.connect(lambda checked=False,n=percent:self.lights.set_brightness(n))
        self.tray_menu.insertMenu(self.tray_browse,self.tray_brightness)
        self.tray_brightness.menuAction().setVisible(False)
        self.lights_stop=QAction('停止連動並釋放燈控',self)
        self.lights_stop.setEnabled(False)
        self.lights_stop.triggered.connect(lambda:self.lights.stop())
        self.tray_menu.insertAction(self.tray_browse,self.lights_stop)
        self.files.menu().addSeparator()
        self.notes_action=self.files.menu().addAction('更新日誌與元件資訊…',self.show_notes)
        self.brand=label('LumaPanel  '+VERSION,'sub')
        top.addLayout(row(logo,label('圓映','title'),self.brand,None,
                          self.indicator,self.refresh,self.monitor.button,self.shelf_button,self.files,self.add))
        top.addWidget(self.strip)
        body=QHBoxLayout()
        body.setSpacing(26)
        top.addLayout(body,1)
        left=QVBoxLayout()
        body.addLayout(left,1)
        left.addWidget(self.preview,1)
        left.addWidget(self.resume_button,0,Qt.AlignCenter)
        self.pause=button('暫停預覽',self.toggle,'text')
        self.pause.hide()
        self.hint=label('圓形預覽　·　480 × 480 px','muted')
        self.setup_output(button)
        self.setup_review(button,label)
        left.addLayout(row(None,self.hint,self.economy,self.single_watch,self.pause,None))
        left.addWidget(self.review_seeker)
        self.trim=editor.Trim()
        self.trim.changed.connect(self.select_range)
        left.addWidget(self.trim)
        left.addWidget(self.still_options)
        self.card=QFrame()
        self.card.setObjectName('side')
        self.card.setFixedWidth(336)
        body.addWidget(self.card)
        side=QVBoxLayout(self.card)
        self.side_layout=side
        side.setContentsMargins(22,18,22,18)
        side.setSpacing(9)
        self.choose=button('選擇檔案',lambda:self.pick())
        self.material_title=label('投放素材','head')
        side.addLayout(row(self.material_title,None,self.favorite_button,self.choose))
        self.file=label('尚未選擇檔案')
        self.info=label("PNG、JPG、GIF、MP4 等格式",'muted')
        side.addWidget(self.file)
        side.addWidget(self.info)
        self.edit_panel=QWidget()
        edit=QVBoxLayout(self.edit_panel)
        self.edit_layout=edit
        edit.setContentsMargins(0,0,0,0)
        edit.setSpacing(9)
        side.addWidget(self.edit_panel,1)
        side.addWidget(self.review_tools,1)
        edit.addLayout(row(self.undo,self.redo,None,self.draft_status))
        edit.addStretch(1)
        self.reset=button('重設',self.reset_view,'text')
        self.apply_many=button('批次調整…',self.batch_action.trigger,'text')
        self.apply_many.setToolTip('將構圖或旋轉套用到其他項目，也能統一圖片的停留秒數。')
        edit.addLayout(row(label('調整畫面','head'),None,self.apply_many,self.reset))
        self.fill=button('填滿圓面',lambda:self.mode(False))
        self.fit=button('完整顯示',lambda:self.mode(True))
        self.fill.setCheckable(True)
        self.fit.setCheckable(True)
        self.fill.setChecked(True)
        edit.addLayout(row(self.fill,self.fit))
        self.zoom=QSlider(Qt.Horizontal)
        self.zoom.setRange(media.ZOOM_MIN,media.ZOOM_MAX)
        self.zoom.setToolTip(f'縮放 {media.ZOOM_MIN}%～{media.ZOOM_MAX}%。縮小後的空白處會顯示黑色。\n按「填滿圓面」或「完整顯示」可回到 100%。')
        self.zoom.setSingleStep(5)
        self.zoom.setValue(100)
        self.zoom.valueChanged.connect(self.change_zoom)
        self.percent=label('100%','teal')
        edit.addLayout(row(label('縮放','muted'),None,self.percent))
        edit.addWidget(self.zoom)
        self.ccw=button('左轉 90°',lambda:self.rotate(-90))
        self.cw=button('右轉 90°',lambda:self.rotate(90))
        edit.addLayout(row(self.ccw,self.cw))
        edit.addStretch(1)
        self.cast=button('投放到水冷螢幕',self.send,'cast')
        self.cast.setFixedHeight(50)
        side.addWidget(self.cast)
        self.status=label("一次拖入多個檔案，或拖入資料夾挑選素材。",'muted')
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(42)
        self.status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.stop=button('停止並熄屏',self.stop_cast)
        self.cancel=button('取消轉檔',self.cancel_render)
        self.cancel.hide()
        self.minimize=button('縮到系統匣',self.background)
        self.light_button=button('風扇 RGB',self.open_lights)
        self.light_button.setToolTip('從素材取色，預覽及套用風扇燈效。  Ctrl+Shift+L')
        bottom=row(self.status,self.cancel,self.light_button,self.stop,self.minimize)
        bottom.setStretch(0,1)
        top.addLayout(bottom)
        action=QAction(self)
        action.setShortcut(QKeySequence.Open)
        action.triggered.connect(lambda:self.pick())
        self.addAction(action)

    def open_lights(self):
        if self.quitting:return
        if self.isHidden() or self.isMinimized():self.restore()
        if self.light_dialog is None:
            self.light_dialog=LightingDialog(self,self.preview,self.light_settings,self.lights)
            self.light_dialog.finished.connect(self._lights_closed)
            self.light_dialog.open()
        else:
            self.light_dialog.raise_()
            self.light_dialog.activateWindow()

    def _lights_closed(self):
        self.light_dialog=None

    def _lights_changed(self):
        active=self.lights.active
        running=active and not self.lights.worker.cancel.is_set()
        self.lights_stop.setEnabled(running)
        live=running and self.lights.worker.program.backend!='preview'
        self.tray_brightness.menuAction().setVisible(live and self.lights.worker.program.mode!='off')
        self.tray_light_status.setVisible(live)
        if live:
            for action in self.tray_brightness.actions():
                action.setChecked(action.data()==self.lights.worker.brightness)
        self.light_button.setText('RGB · 連動中' if active else '風扇 RGB')
        self._light_status()
        self.light_button.setToolTip(self.lights.message or '風扇 RGB  ·  Ctrl+Shift+L')
        if not active and not self.light_dialog and self.lights.message:
            self.note(self.lights.message,self.lights.error)
            self.tray_notice(self.lights.message)

    def _light_status(self):
        if self.lights.active:
            worker=self.lights.worker
            if worker.program.backend=='preview':return
            self.tray_light_status.setText(self.lights.message)
            self.tray_brightness.setTitle(f'燈效亮度 · {worker.brightness}%')
            self.light_button.setText('RGB · 等待中' if worker.waiting else 'RGB · 連動中')
        if self.tray:
            tip='圓映'
            if self.active:tip+=' · '+str(self.active)[:54]
            if self.lights.active:tip+='\n'+self.lights.message
            if tip!=getattr(self,'_last_tip',None):
                self._last_tip=tip
                self.tray.setToolTip(tip)

    def show_notes(self):
        dialog=QDialog(self)
        dialog.setWindowTitle('圓映  ·  LumaPanel '+VERSION)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.resize(655,470)
        layout=QVBoxLayout(dialog)
        tabs=QTabWidget()
        tabs.setStyleSheet('QTabWidget::pane{border:none;} QTabBar::tab{padding:9px 16px;background:#223042;color:#cdd9e4;}'
                           'QTabBar::tab:selected{color:#75f4d4;background:#192331;}'
                           'QTextBrowser{background:#192331;color:#e6f0fa;padding:10px;border:none;font-size:15px;}')
        root=Path(__file__).resolve().parent
        for title,name in (('更新日誌','CHANGELOG.md'),('元件資訊','THIRD_PARTY.md')):
            page=QTextBrowser()
            page.setOpenExternalLinks(True)
            try:page.setMarkdown((root/name).read_text('utf-8-sig'))
            except OSError:page.setPlainText('無法開啟說明文件。')
            tabs.addTab(page,title)
        layout.addWidget(tabs)
        layout.addWidget(button('關閉',dialog.accept),0,Qt.AlignRight)
        dialog.open()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'brand'):
            self.brand.setVisible(self.width()>=1010)
            self.refresh.setText('偵測' if self.width()<920 else '重新偵測')
            if self.indicator.text().startswith('●  '):self.show_space()
        if hasattr(self,'side_layout'):self.fit_sidebar()

    def fit_sidebar(self):
        compact=self.height() < (735 if len(self.items)>1 else 645)
        if getattr(self,'compact',None)==compact:return
        self.compact=compact
        margins=(19,10,19,10) if compact else (22,18,22,18)
        self.side_layout.setContentsMargins(*margins)
        self.side_layout.setSpacing(5 if compact else 9)
        self.edit_layout.setSpacing(5 if compact else 9)
        self.cast.setFixedHeight(40 if compact else 50)
        self.card.setStyleSheet("""
            QPushButton {padding:5px 9px;}
            QPushButton#text {padding:2px 5px;}
            QPushButton#cast {padding:4px;}
        """ if compact else "")

    def note(self,text,error=False):
        self.status.setObjectName('error' if error else 'muted')
        self.status.setText(text)
        self.status.setToolTip(text)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def controls(self):
        available=bool(self.preview.clip) and not self.busy
        self.update_history()
        for obj in [self.reset,self.fill,self.fit,self.zoom,self.ccw,self.cw,self.cast]:
            obj.setEnabled(available)
        self.card.setEnabled(not self.busy)
        self.list_controls()
        self.favorites_controls()
        self.monitor.controls()
        self.refresh_capacity()
        self.transport_controls()
        self.pause.setEnabled(not self.busy)
        self.refresh.setEnabled(not self.busy and not (self.scan and self.scan.isRunning()))
        self.stop.setEnabled(bool(self.active) and not self.busy)
        self.minimize.setEnabled(not self.busy)

    def lock(self,value):
        self.busy=value
        if (not value and self.draft_pending and self.auto_action.isChecked()
                and not self.saving_error and not self.draft_delay.isActive()):
            self.draft_delay.start()
        self.controls()

    def execute(self,kind,*args):
        if self.busy:return
        if self.job and self.job.isRunning():self.job.wait()
        self.lock(True)
        self.job=(ShelfJob if kind in ('favorite','shelf_send','shelf_export') else Job)(kind,*args)
        if kind=='review':self.remember_playhead()
        if kind in ('send','review','export','favorite'):
            self.job.rate=self.output_rate
            self.job.adapt=kind=='send' and not self.review and self.output_rate is not None
            if kind in ('send','export','favorite') and self.review:self.job.review_digest=self.review_digest
        if kind in ('send','review','export','favorite','shelf_send'):
            self.job.measured.connect(self.found)
        if kind in ('send','review','batch','save','pack','export','shelf_export','favorite','shelf_send'):
            self.cancel.setText({'batch':'取消載入','save':'取消儲存','pack':'取消打包',
                                 'favorite':'取消收藏','shelf_send':'取消投放','shelf_export':'取消另存',
                                 'export':'取消另存'}.get(kind,'取消轉檔'))
            self.cancel.setEnabled(True)
            self.cancel.show()
            self.job.transferring.connect(self.cancel.hide)
        self.job.progress.connect(self.note)
        self.job.error.connect(self.failure)
        self.job.missing.connect(self.handle_missing)
        self.job.result.connect(self.done)
        self.job.start()

    def probe(self):
        if self.busy or (self.scan and self.scan.isRunning()):return
        self.scan=Job('probe')
        self.refresh.setEnabled(False)
        self.scan.result.connect(self.found)
        self.scan.error.connect(self.unavailable)
        self.scan.finished.connect(self.controls)
        self.scan.start()

    def failure(self,message):
        if self.sender()!=self.job:return
        cancelled=self.job.cancelled.is_set()
        if self.job.task=='review':self._return_to=None
        if self.job.task in ('send','shelf_send') and self.job.device_error and not cancelled:
            self.unavailable(message)
        if self.job.no_space:
            if self._trial_upload:
                message+='請到收藏庫的「製作輪播」按「接續上次」，減少項目後再試。'
            else:message+=('請改投較小的收藏成品。' if self.job.task=='shelf_send' else self.space_advice())
        self.cancel.hide()
        if self.job.task in ('send','review','export','favorite','shelf_send','shelf_export'):self.finish_render()
        cancelled_msg={'batch':'已取消載入，原清單不變。','pack':'已取消打包，未建立素材包。',
                       'export':'已取消另存，原檔不變。','shelf_export':'已取消另存，原檔不變。',
                       'favorite':'已取消收藏。','shelf_send':'已取消投放，面板畫面不變。',
                       'save':'已取消儲存，原檔不變。'}.get(self.job.task,str(media.Cancelled()))
        self.note(cancelled_msg if cancelled else message,not cancelled)
        if self.job.task=='shelf_send':self.tray_notice(self.status.text())
        self.lock(False)

    def done(self,result):
        if self.sender()!=self.job:return
        self.cancel.hide()
        if self.job.task=='open':
            result,view,restored=editor.recall(result)
            self.items=[reel.Item(result,view)]
            self.activate_item(0)
            if restored:self.note("已套用這份素材上次投放的構圖與範圍。按投放才會切換畫面。")
        elif self.job.task=='batch':
            self.accept_batch(result)
        elif self.job.task in ('pack','save'):
            packed=self.job.task=='pack'
            path=result.parent if packed else result
            location=self.status.fontMetrics().elidedText(str(path),Qt.ElideMiddle,max(220,self.status.width()-105))
            self.note(('已打包到 ' if packed else '已儲存清單 ')+location)
            self.status.setToolTip(str(result))
        elif self.job.task=='favorite':
            self.favorite_saved(result)
        elif self.job.task in ('export','shelf_export'):
            self.saved_result(result)
        elif self.job.task=='review':
            self.converting=False
            self.output_rate=self.job.rate
            self.review_bytes=self.job.output_bytes
            self.review_digest=self.job.output_digest
            self.review=result
            self.show_review()
            multiple=len(self.items)>1
            stats=self.cache.stats
            if self.review_oversize():
                self.note('成品大於可用空間。'+self.space_advice(),True)
            elif multiple:
                self.note(f"試播中　沿用 {stats['reused']} 項，轉換 {stats['rendered']} 項。按「返回編輯」可修改。")
            else:self.note('正在試看成品。可另存檔案，按投放才會切換面板。')
        elif self.job.task in ('send','shelf_send'):
            self.note("正在切換面板畫面…")
            self.switching=True
            if self.job.task=='shelf_send':
                title=self.job.entry.name if self._trial_upload else '收藏 · '+self.job.entry.name
            else:
                title=(f'{len(self.items)} 項輪播' if len(self.items)>1 else
                       self.file.fontMetrics().elidedText(self.items[0].clip.path.name,Qt.ElideMiddle,284))
            self.link.commands.put(('play',(*result,title)))
            return
        self.lock(False)

    def display_clip(self,result,view):
        self.end_preview()
        self.preview.clip=result
        self.preview.frame=QImage.fromData(result.first)
        self.preview.setCursor(Qt.OpenHandCursor)
        self.preview.origin=None
        self.file.setText(self.file.fontMetrics().elidedText(result.path.name,Qt.ElideMiddle,284))
        self.file.setToolTip(str(result.path))
        duration=f'　·　{result.duration:.2f} 秒' if result.motion and result.duration else ''
        self.info.setText(result.path.suffix[1:].upper()+duration+('　·　靜音循環' if result.motion else '　·　靜態'))
        self.hint.setText("拖曳移動　·　滾輪縮放")
        self.pause.setVisible(result.motion)
        self.preview.view=view
        self.fill.setChecked(not view.fit)
        self.fit.setChecked(view.fit)
        self.zoom.blockSignals(True)
        self.zoom.setValue(view.zoom)
        self.zoom.blockSignals(False)
        self.percent.setText(f'{view.zoom}%')
        self.preview.update()
        self.trim.configure(result)
        self.begin_clip(result)

    def pick(self,append=False):
        if self.busy or self.review:return
        types=' '.join('*'+ext for ext in sorted(media.ACCEPT))
        if not append and len(self.items)>1:
            path,_=QFileDialog.getOpenFileName(self,'更換選取素材','',f'圖片與影片 ({types})')
            if path:self.open_many([path],'replace')
        else:
            paths,_=QFileDialog.getOpenFileNames(self,'選擇素材，可多選','',f'圖片與影片 ({types})')
            if paths:self.open_many(paths,'append' if append else 'new')

    def open_file(self,path):
        if self.busy:return
        self.note("正在讀取素材…")
        self.execute('open',path)

    def dragEnterEvent(self,e):
        urls=e.mimeData().urls()
        if not self.busy and not self.review and urls and all(u.isLocalFile() for u in urls):
            self.preview.hovering=True
            self.preview.update()
            e.acceptProposedAction()

    def dragLeaveEvent(self,e):
        self.preview.hovering=False
        self.preview.update()

    def dropEvent(self,e):
        self.dragLeaveEvent(e)
        if not self.busy and not self.review and e.mimeData().urls():
            paths=[u.toLocalFile() for u in e.mimeData().urls()]
            mode='append' if len(self.items)>1 and not paths[0].lower().endswith('.luma') else 'new'
            self.open_many(paths,mode)
            e.acceptProposedAction()

    def dirty(self,kind=None):
        self.checkpoint(kind)
        if len(self.items)>1 and not self.review:
            self.thumbnails.refresh(self.current)
            self.thumbnails.schedule()
        if kind in ('hold','trim'):self.refresh_capacity()
        if self.active:self.note(f'仍在投放「{self.active}」。再次投放才會切換畫面。')
        elif len(self.items)>1:self.note('清單已調整。按「試播全部」檢查，或直接投放。')
        else:self.note('圓圈內是面板可見範圍，點「投放到水冷螢幕」套用。')

    def reset_view(self):
        self.preview.view=media.View()
        self.mode(False)

    def mode(self,fit):
        v=self.preview.view
        v.fit=fit
        v.x=v.y=0
        self.fill.setChecked(not fit)
        self.fit.setChecked(fit)
        v.zoom=100
        self.zoom.blockSignals(True)
        self.zoom.setValue(100)
        self.zoom.blockSignals(False)
        self.percent.setText('100%')
        self.preview.update()
        self.dirty()

    def change_zoom(self,n):
        self.preview.zoom_to(n)
        self.percent.setText(f'{n}%')
        self.preview.update()
        self.dirty('zoom')

    def rotate(self,angle):
        v=self.preview.view
        v.angle=(v.angle+angle)%360
        v.x,v.y=(-v.y,v.x) if angle>0 else (v.y,-v.x)
        self.preview.update()
        self.dirty()

    def send(self):
        if not self.busy and self.preview.clip:
            self.link.preparing.set()
            self.converting=True
            self.end_preview()
            self.note('正在準備投放…')
            self.execute('send',self.snapshots(),self.cache)

    def cancel_render(self):
        if self.monitor.cancel_pending():return
        if self.job.cancel():
            self.cancel.setEnabled(False)
            self.note("正在取消，請稍候…")
        else:self.cancel.hide()

    def finish_render(self):
        self.cancel.hide()
        if self._trial_upload is not None:
            self._trial_upload.close()
            self._trial_upload=None
        self.link.preparing.clear()
        self.converting=False
        self.switching=False
        self.start_preview()

    def reconnecting(self,text):
        self.monitor.disconnected=True
        self.indicator.setText("正在重連")
        self.stop.setText("取消重連")
        self.tray_stop.setText("取消重連")
        if not self.busy:self.note(text)

    def recovered(self):
        self.monitor.recovered()
        self.lights.restart_clock()
        self.indicator.setText("●  QiaoSiBo 投放中")
        self.stop.setText("停止並熄屏")
        self.tray_stop.setText("停止並熄屏")
        if not self.busy:self.note("已重新連線，正在更新監看數值。" if self.monitor.token else "已重新連線，繼續播放原本的素材。")

    def play_failed(self,message):
        self.finish_render()
        self.note(message,True)
        self.tray_notice(message)
        self.lock(False)

    def playing(self,name):
        self.monitor.clear()
        self.active=name
        self.active_digest=self.job.output_digest
        temporary=self._trial_upload is not None
        if self.job.task=='shelf_send':
            track,self.job.light_track=self.job.light_track,None
            if track:
                self.lights.cast(track[0],self.active_digest,track[1])
            else:
                self.lights.cast()
        else:
            output=self.cache.single_out if len(self.items)==1 else self.cache.out
            self.lights.cast(output,self.active_digest)
        self.finish_render()
        self.stop.setText("停止並熄屏")
        self.tray_stop.setText("停止並熄屏")
        self.show_space()
        if self.job.task=='shelf_send':
            title=self.status.fontMetrics().elidedText(self.job.entry.name,Qt.ElideMiddle,248)
            self.note('已投放輪播。未新增收藏，目前編輯已保留。' if temporary else
                      f'已投放收藏「{title}」。目前編輯已保留。')
            self.tray_notice(self.status.text())
        else:
            self.note(f'已投放「{name}」。熄屏時約需 12 秒喚醒，可縮到系統匣。')
            try:
                editor.remember_all((item.clip,item.view) for item in self.snapshots())
            except OSError:self.note("投放成功，無法儲存本次構圖。",True)
        self._light_status()
        self.lock(False)

    def stop_cast(self):
        if self.busy or not self.active:return
        self.monitor.clear()
        self.lock(True)
        self.note('正在停止投放…')
        self.link.commands.put(('stop',None))

    def stopped(self,message):
        self.monitor.clear()
        self.lights.cast()
        self.active=''
        self.active_digest=None
        if self.shelf_dialog is not None:self.shelf_dialog.set_active(None)
        self.stop.setText('停止並熄屏')
        self.tray_stop.setText('停止並熄屏')
        self._light_status()
        self.indicator.setText("待投放")
        self.note(message)
        if (self.shelf_dialog is None and not self.monitor.dialog and not self.monitor.pending
                and not self.converting and (not self.job or not self.job.isRunning())):self.lock(False)

    def lost(self,message):
        if self.switching:self.finish_render()
        self.stopped(message)
        self.indicator.setText("連線待確認")
        self.note(message,True)
        if self.tray and not self.isVisible():self.tray.showMessage("圓映",message)

    def hideEvent(self,event):
        self.thumbnails.stop()
        self.end_preview()
        super().hideEvent(event)

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==event.Type.WindowStateChange:
            self.thumbnails.schedule()
            if self.isMinimized():self.end_preview()
            else:QTimer.singleShot(0,self.start_preview)

    def showEvent(self,event):
        super().showEvent(event)
        self.thumbnails.schedule()
        QTimer.singleShot(0,self.start_preview)

    def background(self):
        if self.tray:
            self._light_status()
            self.tray.show()
            self.hide()
        else:self.showMinimized()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if self.tray:self.tray.hide()

    def quit(self):
        self.quitting=True
        self.close()

    def closeEvent(self,event):
        if self.light_dialog:
            if self.light_dialog.worker is not None:
                self.quitting=False
                event.ignore()
                self.light_dialog.raise_()
                return
            self.light_dialog.reject()
        if self.monitor.dialog:self.monitor.dialog.reject()
        if self.shelf_dialog is not None:self.shelf_dialog.reject()
        if self.busy:
            self.quitting=False
            self.restore()
            self.note('請等目前操作完成後再關閉。')
            event.ignore()
            return
        linked=(self.lights.active and self.lights.worker.program.background
                and not self.lights.worker.cancel.is_set())
        if (self.active or linked) and self.tray and not self.quitting:
            event.ignore()
            self.background()
            info="燈效仍在背景連動" if linked else "仍在投放"
            self.tray.showMessage("圓映",info+"，按一下圖示可返回，右鍵可停止並離開。")
            return
        self.write_draft()
        if self.saving_error and not self.testing:
            if QMessageBox.question(self,'草稿尚未儲存','草稿儲存失敗，仍要離開嗎？',
                                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                self.quitting=False
                self.restore()
                event.ignore()
                return
        if self.lights.active:
            self.lights.stop()
            if not self.lights.worker.wait(1800):
                event.ignore()
                self.lights.changed.connect(self.quit,Qt.SingleShotConnection)
                return
        self.lights.cast()
        self.thumbnails.stop()
        self.end_preview()
        if self.tray:self.tray.hide()
        if self.job:self.job.wait()
        if self.scan:self.scan.wait()
        self.monitor.shutdown()
        self.link.commands.put(('exit',None))
        self.link.wait()
        self.cache.close()
        event.accept()
        QApplication.quit()


if __name__=='__main__':
    app=QApplication(sys.argv)
    # Import on the GUI thread (STA). Aura workers explicitly initialize their own MTA.
    try:
        import pythoncom
    except ImportError:
        pass
    app.setStyle('Fusion')
    app.setQuitOnLastWindowClosed(False)
    if len(sys.argv)>2 and sys.argv[1]=='--self-test':
        # Exercise the frozen projection tables and COM imports without device access.
        from windows_lights import _api
        from winrt.windows.foundation.collections import IVector
        import pythoncom, pywintypes
        import light_identity, light_profiles, light_styles
        assert light_styles.gradient(light_profiles.clean({})['colors'],0)=='#22CCFF'
        assert not light_identity.ambient_supported() or light_identity.package_root() is not None
        assert _api().color(255,1,2,3).r==1
        import tempfile
        import time
        import sources
        import delivery
        import telemetry
        win=Window(True)
        editor.PRESETS=win.cache.root/'self-test-preset.json'
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.show()
        def await_ui(test,seconds=12):
            until=time.monotonic()+seconds
            while not test() and time.monotonic()<until:
                app.processEvents()
                time.sleep(.005)
            assert test()
        def settle():
            await_ui(lambda:not win.busy or win.relink_dialog is not None,45)
            assert not win.busy and not win.active and win.relink_dialog is None
        def seek_and_wait(t):
            win.seek_to(t)
            await_ui(lambda:win.has_frame and win.player is None)
            assert win.paused and win.has_frame and abs(win.trim.position-t)<.015
        try:
            paths=sys.argv[sys.argv.index('--self-test')+1:]
            with tempfile.TemporaryDirectory() as tmp:
                win.notes_action.trigger()
                notes=win.findChild(QTabWidget)
                assert notes and '1.12' in notes.widget(0).toPlainText()
                assert 'FFmpeg' in notes.widget(1).toPlainText()
                notes.window().accept()
                win.open_many(paths)
                settle()
                assert len(win.items)==len(paths)
                # Isolate both hardware data and the receiver during packaged QA.
                class OfflineSource:
                    def read(self):
                        card=telemetry.Card('TEST GPU',52,4096,8192,49,63)
                        return telemetry.Sample(int(time.time()*1000),16,7500,16000,(card,),58,'TEST')
                    def close(self):pass
                win.monitor.reader.factory=OfflineSource
                win.monitor.button.click()
                await_ui(lambda:win.monitor.sample is not None)
                dashboard=win.monitor.dialog
                assert dashboard.once.isEnabled() and dashboard.preview.image.width()==480
                dashboard.modes.button(1).click()
                assert dashboard.mode==1 and dashboard.repeat.isEnabled()
                assert '58' in dashboard.cpu_temp.text()
                dashboard.modes.button(2).click()
                await_ui(lambda:dashboard.once.isEnabled() and win.monitor.prepared,45)
                assert dashboard.mode==2 and dashboard.layer.get('cpu_temp').enabled
                assert dashboard.editor.snap.isChecked() and dashboard.canvas.snapping
                dashboard.editor.snap.click()
                assert not dashboard.canvas.snapping
                dashboard.editor.scale.setValue(68)
                assert dashboard.layer.scale==68
                dashboard.editor.move_bg.click()
                assert dashboard.canvas.background_mode
                dashboard.editor.move_bg.click()
                dashboard.editor.templates.click()
                assert dashboard.editor.preset_dialog.list.count()>=3
                dashboard.editor.preset_dialog.reject()
                dashboard.editor.undo.click()
                assert dashboard.layer.scale==100
                dashboard.editor.redo.click()
                dashboard.editor.checks['ram'].click()
                assert dashboard.layer.get('ram').enabled and dashboard.layer.scale==68
                dashboard.reject()
                settle()
                assert win.monitor.layout_file.is_file()
                assert win.monitor.layout_file.is_relative_to(win.cache.root)
                win.preview.grid_button.click()
                assert win.preview.grid_button.isChecked()
                win.zoom.setValue(25)
                assert win.preview.view.zoom==25
                win.zoom.setValue(125)
                win.preview.center_button.click()
                if win.preview.clip.motion and win.preview.clip.duration>=.6:
                    length=win.preview.clip.duration
                    seek_and_wait(length)
                    seek_and_wait(.20)
                    win.trim.mark_start()
                    assert win.preview.clip.start==.2
                    seek_and_wait(.50)
                    win.trim.mark_end()
                    assert win.preview.clip.end==.5
                    win.trim.reset.click()
                if len(paths)<reel.MAX_ITEMS:
                    win.duplicate_action.trigger()
                    assert len(win.items)==len(paths)+1 and not win.track.item(1).icon().isNull()
                    win.track.moveRequested.emit(1,0)
                    win.remove.click()
                    assert len(win.items)==len(paths)
                if len(win.items)>1:
                    win.shift(1)
                    win.undo.click()
                    assert win.current==0 and win.redo.isEnabled()
                    unchanged=win.snapshots()
                    win.apply_many.click()
                    batch=win.batch_dialog
                    batch.full.click()
                    assert batch.changes
                    batch.confirm.click()
                    assert all(x.view.zoom==125 for x in win.items)
                    win.undo.click()
                    assert win.snapshots()==unchanged
                    win.auto_action.trigger()
                    assert win.draft_path.is_file()
                    if sum(i.clip.path.stat().st_size for i in win.items)<8*1024**2:
                        win.execute('pack',tmp,win.snapshots(),win.current)
                        settle()
                        dest=(Path(tmp)/'圓映輪播').rename(Path(tmp)/'moved')
                        assert (dest/sources.LIST_NAME).is_file()
                        win.open_many([dest])
                        settle()
                        assert len(win.items)==len(paths) and all(i.clip.path.is_relative_to(dest) for i in win.items)
                        if len(paths)<reel.MAX_ITEMS:
                            win.open_folder(dest/'素材')
                            await_ui(lambda:win.folder_dialog and not win.folder_dialog.poll.isActive())
                            folder=win.folder_dialog
                            assert folder.paths
                            await_ui(lambda:0 in folder.thumbs.cache)
                            assert folder.thumbs.cache[0] is not None
                            folder.reject()
                            settle()
                            assert len(win.items)==len(paths)
                if win.economy.isVisible():win.economy.click()
                (win.watch if len(win.items)>1 else win.single_watch).click()
                settle()
                verification=win.review
                assert win.preview.grid_button.isHidden() and not win.duplicate_action.isEnabled()
                assert win.review_bytes==verification.path.stat().st_size and win.review_digest==reel.digest(verification.path)
                if verification.motion:
                    assert win.review_seeker.isVisible() and len(win.review_bounds)==len(paths)+1
                    win.jump_review(len(paths)-1)
                    await_ui(lambda:win.has_frame and win.player is None)
                    assert win.review_index==len(paths)-1 and win.review_frame==win.review_bounds[-2]
                    win.seek_review_frame(win.review_bounds[-1]-1)
                    await_ui(lambda:win.has_frame and win.player is None)
                    assert win.review_frame==win.review_bounds[-1]-1
                saved=Path(tmp)/('成品'+verification.path.suffix)
                win.export_to(saved)
                settle()
                assert saved.is_file() and reel.digest(saved)==win.review_digest and win.cache.stats['full']
                # The test window owns a temporary library. Never touch the user's favorites.
                assert win.library.root.is_relative_to(win.cache.root)
                win.save_favorite('測試收藏',pinned=True)
                settle()
                win.save_favorite('同一份成品')
                settle()
                entry,=win.library.entries()
                assert bytes.fromhex(entry.digest)==win.review_digest and entry.name=='測試收藏'
                win.open_shelf()
                dialog=win.shelf_dialog
                assert dialog.current_entry()==entry and entry.pinned
                dialog.pin.click()
                assert not dialog.current_entry().pinned
                dialog.pin.click()
                assert dialog.current_entry().pinned
                if verification.motion:dialog.preview.play.click()
                await_ui(lambda:dialog.preview.canvas.image.width()==480)
                dialog.mix_button.click()
                mix=dialog.mix_dialog
                assert mix and not mix.watch.isEnabled() and mix.editor.add_entry(entry)
                mix.watch.click()
                await_ui(lambda:mix.job is None,45)
                assert mix.trial and mix.entry.frames==2*(entry.frames or 120)
                await_ui(lambda:mix.player.preview.canvas.image.width()==480)
                mix.player.jump(1)
                await_ui(lambda:mix.player.preview.paused and mix.player.preview.player is None
                         and mix.player.preview.position==(entry.frames or 120)/24)
                mix.reject()
                assert dialog.mix_dialog is None and len(win.library.entries())==1
                dialog.reject()
                settle()
                win.fill_quick_menu()
                assert win.tray_quick.actions()[0].data()==entry.digest
                entry,=win.library.entries()
                dest=delivery.target(Path(tmp)/'收藏副本',entry.suffix,win.items,win.cache.root,
                                     protected=(win.library.root,))
                win.use_favorite('shelf_export',entry,dest)
                settle()
                assert reel.digest(dest.path)==win.review_digest and win.review is verification
                success=(verification.width==verification.height==480 and
                         not QImage.fromData(verification.first).isNull() and not win.grab().isNull())
                win.end_preview()
        except Exception:
            if sys.stderr:
                import traceback
                traceback.print_exc()
            success=False
        finally:
            if win.shelf_dialog:
                active_mix=win.shelf_dialog.mix_dialog
                if active_mix and active_mix.job:
                    active_mix.cancel_work()
                    await_ui(lambda:active_mix.job is None,45)
                win.shelf_dialog.reject()
            if win.folder_dialog:win.folder_dialog.reject()
            if win.batch_dialog:win.batch_dialog.reject()
            if win.relink_dialog:win.relink_dialog.reject()
            win.quit()
        sys.exit(0 if success else 1)
    lock=QLockFile(QStandardPaths.writableLocation(QStandardPaths.TempLocation)+'/LumaPanel-qsb.lock')
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None,'圓映','圓映已在執行。若要換版，請先從系統匣退出舊版，再開啟新版。')
        sys.exit(0)
    win=Window()
    win.show()
    sys.exit(app.exec())
