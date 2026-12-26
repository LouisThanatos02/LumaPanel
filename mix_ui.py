"""Compose a loop in isolation. Only a named save writes to the personal library."""
from pathlib import Path
import random
import tempfile
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QStackedWidget

import capacity
import media
import shelf
from mix_engine import MixCache
from mix_editor import MixEditor
from mix_player import MixPlayer
from session import Job, explain
from shelf_ui import _dialog, _label, _button, ask_favorite


class Trial(shelf.Library):
    """An owned, verified copy. Its lifetime can extend through a direct upload."""
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix='LumaMix-', ignore_cleanup_errors=True)
        super().__init__(Path(self.temp.name) / 'preview')

    def close(self):
        self.temp.cleanup()


class MixJob(Job):
    def __init__(self, cache, library, rows, choice=None, prepared=None):
        super().__init__('mix')
        self.cache = cache
        self.library = library
        self.rows = rows
        self.choice = choice
        self.prepared = prepared
        self.trial = self.entry = None
        self.created = False
        self.message = ''

    def run(self):
        cancelled = self.cancelled.is_set
        try:
            if cancelled():
                raise media.Cancelled()
            if self.prepared is None:
                self.prepared = self.cache.prepare(self.library, self.rows, self.progress.emit, cancelled)
            result = self.prepared
            counts = tuple(e.frames or hold * 24 for e, hold in self.rows)
            if tuple(result.counts) != counts:
                raise ValueError('合成後的片段長度不符，請重新試看。')
            if cancelled():
                raise media.Cancelled()
            if self.choice:
                destination = self.library
                name, pin = self.choice
            else:
                self.trial = destination = Trial()
                name, pin = f'收藏輪播（{len(self.rows)} 項）', False
            self.entry, self.created = destination.add(
                result.path, result.digest, name, sum(counts), self.progress.emit,
                cancelled, self.commit, pinned=pin)
        except media.Cancelled:
            self.message = '已取消，編排仍保留。'
        except OSError:
            self.message = '無法讀寫輪播檔案，請檢查磁碟空間及存取權限。'
        except Exception as exc:
            self.message = explain(exc)
        finally:
            if self.entry is None and self.trial:
                self.trial.close()
                self.trial = None


class MixDialog(QDialog):
    def __init__(self, library, entries, initial, parent=None, *, previous=()):
        super().__init__(parent)
        self.library = library
        self.cache = MixCache()
        self.job = self.trial = self.prepared = self.entry = None
        self.saved = self.outgoing = None
        self.closing = self.closed = False
        sources = {entry.digest:entry for entry in entries}
        self.previous = previous
        self.recovered = tuple((sources[key], hold) for key, hold in previous if key in sources)
        layout = _dialog(self, '收藏輪播')
        head = QHBoxLayout()
        self.title = _label('收藏輪播', 'title')
        self.detail = _label('', 'muted', True)
        head.addWidget(self.title)
        head.addSpacing(9)
        head.addWidget(self.detail, 1)
        self.undo = _button('復原', lambda: self.restore_order(False), 'text')
        self.redo = _button('重做', lambda: self.restore_order(True), 'text')
        self.resume = _button('接續上次', self.resume_order)
        self.resume.setToolTip('載入本次開啟圓映期間，上一次編排的順序與秒數。可用 Ctrl+Z 復原。')
        self.shuffle = _button('隨機排序', self.shuffle_rows)
        self.shuffle.setToolTip('打亂整份輪播的先後次序，圖片秒數會跟著移動。可用 Ctrl+Z 復原。')
        for b in (self.resume, self.undo, self.redo, self.shuffle):
            head.addWidget(b)
        for key, target in (('Ctrl+Z', self.undo), ('Ctrl+Y', self.redo), ('Ctrl+Shift+Z', self.redo)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(target.click)
        self.undo.setToolTip('復原編排　Ctrl+Z')
        self.redo.setToolTip('重做編排　Ctrl+Y')
        self.close_button = _button('關閉', self.reject, 'text')
        head.addWidget(self.close_button)
        layout.addLayout(head)
        self.stack = QStackedWidget()
        self.editor = MixEditor(entries, initial, self)
        self.player = MixPlayer(self)
        self.stack.addWidget(self.editor)
        self.stack.addWidget(self.player)
        layout.addWidget(self.stack, 1)
        bar = QHBoxLayout()
        self.status = _label('', 'muted', True)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(44)
        bar.addWidget(self.status, 1)
        self.cancel = _button('取消處理', self.cancel_work)
        self.back = _button('返回編排', self.edit)
        self.save = _button('加入收藏…', self.save_mix)
        self.watch = _button('試看輪播', self.review, 'cast')
        self.cast = _button('投放輪播', self.send, 'cast')
        self.cast.setToolTip('直接投放已試看的成品，不會加入收藏或改動目前編輯。')
        self.save.setToolTip('另存整份輪播為一個本機收藏，原有作品會保留。')
        for b in (self.cancel, self.back, self.save, self.watch, self.cast):
            b.setMinimumHeight(42)
            bar.addWidget(b)
        for b in (self.watch, self.cast):
            b.setMinimumWidth(128)
        layout.addLayout(bar)
        self.setMinimumSize(780, 526)
        self.resize(836, 564)
        self.past, self.future = [], []
        self.current = self.editor.rows(), self.editor.queue.currentRow()
        self._last_hold = None
        self.editor.queue.currentRowChanged.connect(self.selected)
        self.editor.changed.connect(self.changed)
        self.player.errorOccurred.connect(self.failed_preview)
        self.changed()

    def note(self, text, error=False):
        self.status.setStyleSheet('color:#ffbeaa;' if error else '')
        self.status.setToolTip(text)
        self.status.setText(text)

    def refresh(self):
        watching = self.trial is not None
        busy = self.job is not None
        enough = len(self.editor.rows()) >= 2
        self.stack.setEnabled(not busy)
        self.cancel.setVisible(busy)
        self.cancel.setEnabled(busy and not self.job.cancelled.is_set() and not self.job.sealed)
        self.watch.setVisible(not watching and not busy)
        self.resume.setVisible(not watching and bool(self.previous))
        self.resume.setEnabled(not watching and not busy and bool(self.previous))
        for b in (self.undo, self.redo, self.shuffle):
            b.setVisible(not watching)
        self.undo.setEnabled(not watching and not busy and bool(self.past))
        self.redo.setEnabled(not watching and not busy and bool(self.future))
        rows = self.current[0]
        self.shuffle.setEnabled(not watching and not busy and enough and any(
            row != rows[0] for row in rows[1:]))
        self.watch.setEnabled(enough)
        self.save.setVisible(not busy)
        self.save.setEnabled(enough)
        self.back.setVisible(watching and not busy)
        self.cast.setVisible(watching and not busy)
        self.title.setText('試看輪播' if watching else '收藏輪播')
        if watching:
            self.detail.setText(f'{len(self.editor.rows())} 項　·　{self.entry.frames/24:.2f} 秒　·　{capacity.size(self.entry.size)}')
        else:
            self.detail.setText('選 2 至 24 項，可重複。' if self.previous else '從收藏加入 2 至 24 項，可重複使用。')

    def selected(self, index):
        if self.editor.rows() == self.current[0]:
            self.current = self.current[0], index
            self._last_hold = None

    def resume_order(self):
        if len(self.recovered) != len(self.previous):
            self.note('上次使用的收藏已移除或無法讀取，已保留目前編排。', True)
            return
        self.editor.replace_rows(self.recovered)
        self.note('已接續上次編排。按 Ctrl+Z 可返回。')

    def shuffle_rows(self):
        if not self.shuffle.isEnabled():
            return
        rows, selected = self.current
        order = list(range(len(rows)))
        random.shuffle(order)
        if tuple(rows[i] for i in order) == rows:
            order = order[1:] + order[:1]
        self.editor.replace_rows(tuple(rows[i] for i in order), order.index(max(0, selected)))
        self.note('已隨機排序。可再打亂一次，或按 Ctrl+Z 復原。')

    def restore_order(self, redo):
        source, target = (self.future, self.past) if redo else (self.past, self.future)
        if not source or self.job or self.trial:
            return
        target.append(self.current)
        self.current = source.pop()
        self._last_hold = None
        self.editor.replace_rows(*self.current)

    def changed(self):
        if self.job or self.trial:
            return
        rows, index = self.editor.rows(), self.editor.queue.currentRow()
        old, position = self.current
        if rows != old:
            # A burst of spin-box edits on one picture should undo in one step.
            hold = (len(rows) == len(old) and index == position and index >= 0
                    and rows[index][0] == old[index][0] and rows[index][1] != old[index][1]
                    and rows[:index] == old[:index] and rows[index+1:] == old[index+1:])
            now = time.monotonic()
            if not (hold and self._last_hold and now - self._last_hold < .6):
                self.past.append(self.current)
                del self.past[:-40]
            self._last_hold = now if hold else None
            self.future.clear()
        self.current = rows, index
        self.refresh()
        if len(self.editor.rows()) < 2:
            self.note('再加入一項就能試看。' if self.editor.rows() else '從左側挑選收藏，加入右側清單。')
        else:
            self.note('可先試看再投放，加入收藏才會存到這部電腦。')

    def failed_preview(self, text):
        if self.trial and not self.job:
            self.note(text, True)

    def review(self):
        if not self.trial:
            self.begin()

    def save_mix(self):
        if self.job or len(self.editor.rows()) < 2:
            return
        if self.trial:
            self.player.preview.suspend()
        choice = ask_favorite(self, f'收藏輪播（{len(self.editor.rows())} 項）')
        if choice and not self.closed:
            self.begin(choice)

    def begin(self, choice=None):
        rows = tuple(self.editor.rows())
        if self.closed or self.job or not 2 <= len(rows) <= 24:
            return
        self._last_hold = None
        self.job = MixJob(self.cache, self.library, rows, choice, self.prepared)
        self.job.progress.connect(self.progress)
        self.job.transferring.connect(self.committing)
        self.job.finished.connect(self.completed)
        self.refresh()
        self.note('正在核對輪播內容…')
        self.job.start()

    def progress(self, text):
        if self.sender() == self.job and not self.job.cancelled.is_set():
            self.note(text)

    def committing(self):
        if self.sender() == self.job:
            self.cancel.setEnabled(False)
            self.note('正在完成收藏…' if self.job.choice else '正在核對試看成品…')

    def cancel_work(self):
        if self.job and self.job.cancel():
            self.cancel.setEnabled(False)
            self.note('正在取消，請稍候…')

    def completed(self):
        if self.sender() != self.job:
            return
        job, self.job = self.job, None
        job.wait()
        job.deleteLater()
        if job.choice and job.entry is not None:
            self.saved = job.entry, job.created
            self.accept()
        elif self.closing:
            if job.trial:
                job.trial.close()
            self.reject()
        elif job.entry is None:
            self.refresh()
            self.note(job.message or '無法完成輪播，請重試。', not job.cancelled.is_set())
        else:
            self.trial, self.prepared, self.entry = job.trial, job.prepared, job.entry
            self.stack.setCurrentWidget(self.player)
            self.refresh()
            self.note('按「投放輪播」會直接切換面板，不會新增收藏。')
            self.player.show_mix(self.trial, self.entry, job.rows, self.prepared.counts)

    def discard_preview(self):
        self.player.shutdown()
        if self.trial:
            self.trial.close()
        self.trial = self.prepared = self.entry = None

    def edit(self):
        if self.job:
            return
        self.discard_preview()
        self.stack.setCurrentWidget(self.editor)
        self.changed()

    def send(self):
        if self.closed or self.job or not self.trial:
            return
        self.outgoing, self.trial = (self.trial, self.entry), None
        self.accept()

    def done(self, result):
        if self.closed:
            return
        if self.job:
            self.closing = True
            self.cancel_work()
            return
        self.closed = True
        self.discard_preview()
        self.cache.close()
        super().done(result)
