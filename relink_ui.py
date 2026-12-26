"""Review file replacements without touching the active composition."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,QFileDialog,
                               QCheckBox,QScrollArea,QWidget,QGridLayout,QSizePolicy)
import media
import sources


class RelinkDialog(QDialog):
    def __init__(self,parent,problem):
        super().__init__(parent)
        self.setWindowTitle('重新連結素材')
        self.setObjectName('repair')
        self.setStyleSheet("""
        QDialog#repair {background:#10161f;}
        QScrollArea {border:1px solid #374658;background:#1b2430;border-radius:10px;}
        QCheckBox {color:#d0dfe9;font-size:14px;spacing:9px;}
        QCheckBox::indicator {width:16px;height:16px;}
        QCheckBox::indicator:unchecked {background:#202e40;border:1px solid #91a6b8;border-radius:4px;}
        QCheckBox::indicator:unchecked:hover {border:1px solid #62e3cb;}
        QCheckBox:checked {color:#82f2dc;}
        QPushButton {padding:7px 12px;}
        """)
        self.setMinimumSize(630,340)
        self.resize(730,min(620,315+len(problem.issues)*58))
        self.problem=problem
        self.choices=dict(problem.request.choices)
        self.names={}
        self.reasons={}
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,22,22,22)
        layout.setSpacing(15)
        title=QLabel(f'有 {len(problem.issues)} 項素材需要重新連結')
        title.setObjectName('head')
        layout.addWidget(title)
        text=QLabel('選取搬移後的資料夾可配對同名檔。改過檔名時，請逐項指定。完成核對後才會載入清單。')
        text.setWordWrap(True)
        text.setObjectName('muted')
        layout.addWidget(text)
        match=QPushButton('選取資料夾配對')
        match.clicked.connect(self.pick_folder)
        self.info=QLabel()
        self.info.setObjectName('teal')
        row=QHBoxLayout()
        row.addWidget(match)
        row.addWidget(self.info,1)
        layout.addLayout(row)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        self.content=QWidget()
        grid=QGridLayout(self.content)
        grid.setSpacing(12)
        grid.setColumnStretch(1,1)
        for pos,(i,reason) in enumerate(problem.issues.items()):
            grid.addWidget(QLabel(f'{i+1:02}'),pos,0)
            name=QLabel()
            name.setTextFormat(Qt.PlainText)
            name.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
            self.names[i]=name
            grid.addWidget(name,pos,1)
            why=QLabel(reason)
            why.setObjectName('error')
            self.reasons[i]=why
            grid.addWidget(why,pos,2)
            pick=QPushButton('指定檔案')
            pick.setAccessibleName(f'為第 {i+1} 項指定檔案')
            pick.clicked.connect(lambda checked=False,k=i:self.pick_one(k))
            grid.addWidget(pick,pos,3)
        grid.setRowStretch(len(problem.issues),1)
        scroll.setWidget(self.content)
        layout.addWidget(scroll,1)
        self.allow=QCheckBox('允許使用內容或日期不同的檔案，保留原本的構圖和片段範圍')
        self.allow.setToolTip('只會套用於你在此處指定的替代檔案。新素材必須涵蓋原本的時間範圍。')
        layout.addWidget(self.allow)
        if any('sha256' not in problem.request.rows[i] for i in problem.issues):
            warning=QLabel('舊清單或草稿只記錄大小與日期。請核對檔名和位置後再載入。')
            warning.setObjectName('muted')
            warning.setWordWrap(True)
            layout.addWidget(warning)
        actions=QHBoxLayout()
        actions.addStretch()
        cancel=QPushButton('取消')
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.confirm=QPushButton('核對並載入')
        self.confirm.setObjectName('cast')
        self.confirm.setMinimumHeight(40)
        self.confirm.setMinimumWidth(134)
        self.confirm.clicked.connect(self.accept)
        self.confirm.setDefault(True)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)
        self.refresh()

    def refresh(self):
        total=len(self.names)
        matched=0
        for i,label in self.names.items():
            old=Path(self.problem.request.rows[i]['path'])
            source=self.choices.get(i)
            label.setText(label.fontMetrics().elidedText(old.name,Qt.ElideMiddle,285))
            why=self.reasons[i]
            checking=source is not None and self.problem.request.choices.get(i)!=source
            why.setText('待核對' if checking else self.problem.issues[i])
            why.setStyleSheet('color:#74e8d3;' if checking else '')
            if source is not None:
                matched+=1
                label.setText(label.text()+'\n→ '+label.fontMetrics().elidedText(str(source),Qt.ElideLeft,295))
            label.setToolTip(str(old)+(('\n→ '+str(source)) if source else ''))
        self.info.setText(f'已指定 {matched} / {total} 項')
        self.confirm.setEnabled(matched==total)

    def pick_folder(self):
        folder=QFileDialog.getExistingDirectory(self,'選取搬移後的素材資料夾')
        if folder:self.match_folder(Path(folder))

    def match_folder(self,folder):
        self.allow.setChecked(False)
        for i in self.names:
            src=Path(self.problem.request.rows[i]['path'])
            candidate=folder/src.name
            if candidate.is_file():self.choices[i]=candidate
        self.refresh()

    def pick_one(self,i):
        types=' '.join('*'+ext for ext in sorted(media.ACCEPT))
        path,_=QFileDialog.getOpenFileName(self,'選取替代素材','',f'圖片與影片 ({types})')
        if path:
            self.allow.setChecked(False)
            for j in self.names:
                if self.problem.request.rows[i]['path']==self.problem.request.rows[j]['path']:
                    self.choices[j]=Path(path)
            self.refresh()

    def selection(self):
        return sources.Request(self.problem.request.rows,self.choices.copy(),self.allow.isChecked())
