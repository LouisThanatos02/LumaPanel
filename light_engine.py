"""Opt-in lighting sessions. All device operations stay on one worker thread."""
from dataclasses import dataclass
from math import ceil
from threading import Event
from time import monotonic

from PySide6.QtCore import QObject, QThread, Signal, Qt, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

import ambient_media
import aura_lights
import light_identity
import light_styles
import lighting
import temperature_light
import windows_lights


BACKENDS = {'windows': windows_lights, 'aura': aura_lights}
NAMES = {'windows': 'Windows', 'aura': 'ASUS Aura', 'preview': '僅預覽'}
MODES = {'solid': '恆亮', 'breathe': '呼吸', 'rainbow': '彩虹', 'gradient': '三色漸變',
         'off': '熄燈', 'media': '素材追色', 'temperature': '溫度連動'}


@dataclass(frozen=True)
class Program:
    backend: str
    target: object
    mode: str
    color: str = '#62E3CB'
    brightness: int = 100
    speed: int = 50
    sensor: object = None
    low: int = 40
    high: int = 80
    follow_cast: bool = False
    colors: tuple = light_styles.DEFAULT_COLORS
    floor: int = 6
    saturation: int = 100
    timer: int = 0
    background: bool = False


@dataclass(frozen=True)
class Picture:
    source: object
    start: float
    hold: object = None  # Retain a private overlay background for this cast only.


def effect(program, elapsed):
    if program.mode == 'off':
        return '#000000'
    phase = elapsed * (.08 + program.speed * .005)
    if program.mode == 'rainbow':
        return QColor.fromHsvF(phase % 1, .83, 1).name()
    if program.mode == 'breathe':
        return light_styles.breath(program.color, phase, program.floor)
    if program.mode == 'gradient':
        return light_styles.gradient(program.colors, phase)
    return program.color


class Discover(QThread):
    def __init__(self, kind, parent):
        super().__init__(parent)
        self.kind = kind
        self.targets = []
        self.error = ''

    def run(self):
        try:
            module = temperature_light if self.kind == 'sensor' else BACKENDS[self.kind]
            self.targets = module.list_targets()
        except RuntimeError as exc:
            self.error = str(exc) or '無法取得清單。'
        except Exception:
            self.error = '無法讀取裝置清單，請確認軟體及驅動程式。'


class Engine(QThread):
    sample = Signal(str, str)

    def __init__(self, program, picture, parent):
        super().__init__(parent)
        self.program = program
        self.picture = picture
        self.cancel = Event()
        self.error = ''
        self.reason = ''
        self.brightness = program.brightness
        self.waiting = False
        self.deadline = monotonic() + program.timer * 60 if program.timer else None

    def expired(self):
        if self.deadline is not None and monotonic() >= self.deadline:
            self.reason = '定時結束，已停止燈效。'
            return True
        return False

    def remaining(self):
        return max(0, ceil((self.deadline - monotonic())/60)) if self.deadline else 0

    def run(self):
        job = self.program
        session = sampler = frame = None
        started = monotonic()
        sent = None
        refreshed = 0
        try:
            if self.cancel.is_set():
                return
            if job.mode == 'temperature':
                sampler = temperature_light.Sampler(job.sensor, job.low, job.high)
            delay = {'temperature': 1., 'media': .2, 'solid': .6, 'off': .6}.get(job.mode, .1)
            while not self.cancel.is_set() and not self.expired():
                now = monotonic()
                detail = ''
                if job.mode == 'media':
                    current = self.picture
                    if current is None:
                        raise RuntimeError('追色來源已結束。請重新選擇素材。')
                    if frame is not current:
                        if sampler is not None:
                            sampler.close()
                        frame = current
                        sampler = ambient_media.Sampler(frame.source, max(0., now-frame.start))
                        sent = None
                    color = sampler.read()
                    if color is not None and job.saturation != 100:
                        color = light_styles.media(color, job.saturation)
                elif job.mode == 'temperature':
                    color = sampler.read()
                    if color is not None:
                        if job.colors != light_styles.DEFAULT_COLORS:
                            color = light_styles.temperature(job.colors, sampler.temperature, job.low, job.high)
                        detail = f'{sampler.temperature:.1f} °C'
                else:
                    color = effect(job, now-started)
                if self.cancel.is_set() or self.expired():
                    break
                if color is not None:
                    rgb = lighting.scaled_color(color, self.brightness)
                    # Do not acquire any lighting control until a valid value exists.
                    if session is None and job.backend != 'preview':
                        session = BACKENDS[job.backend].open_session(job.target)
                        if job.backend == 'windows':
                            delay = max(delay, getattr(session,'interval',0.))
                    if self.cancel.is_set() or self.expired():
                        break
                    if job.mode == 'media' and self.picture is not frame:
                        continue
                    if job.backend == 'windows' and job.background:
                        if not session.available():
                            # Never compete for a lamp or reopen it on a different port.
                            if not self.waiting or now >= refreshed:
                                self.waiting = True
                                self.sample.emit('', '')
                                refreshed = now + 5
                            sent = None
                            self.cancel.wait(min(.5, delay))
                            continue
                        if self.waiting:
                            refreshed = 0
                        self.waiting = False
                    if self.cancel.is_set() or self.expired():
                        break
                    if session is not None and sent != rgb:
                        session.write(rgb)
                        sent = rgb
                    elif hasattr(session, 'check'):
                        session.check()
                    # UI refresh is bounded independently from the LED update rate.
                    if now >= refreshed:
                        self.sample.emit(rgb, detail)
                        refreshed = now + .18
                remaining = max(0., self.deadline-monotonic()) if self.deadline else delay
                self.cancel.wait(min(delay, remaining))
        except RuntimeError as exc:
            self.error = str(exc) or '燈控已中斷，請重新讀取裝置。'
        except Exception:
            self.error = '無法維持燈效，請確認設備與資料來源。'
        finally:
            for resource in (session, sampler):
                if resource is not None:
                    try:
                        resource.close()
                    except Exception:
                        self.error = '無法確認燈效已釋放，請檢查原燈控程式。'


class Controller(QObject):
    changed = Signal()
    updated = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.worker = None
        self.picture = None
        self.message = ''
        self.error = False
        self.color = ''
        self.detail = ''
        QApplication.instance().applicationStateChanged.connect(self._foreground)

    @property
    def active(self):
        return self.worker is not None

    def _foreground(self, state):
        if (state != Qt.ApplicationActive and self.active
                and self.worker.program.backend != 'preview' and not self.worker.program.background):
            self.stop('圓映已離開前景，燈控已停止。請回到視窗重新啟用。')

    def set_brightness(self, percent):
        if (self.active and not self.worker.cancel.is_set() and
                type(percent) is int and 0 <= percent <= 100):
            self.worker.brightness = percent
            self.changed.emit()

    def cast(self, path=None, digest=None, hold=None):
        self.picture = (Picture(ambient_media.Source.from_render(path, digest), monotonic(), hold)
                        if path and digest else None)
        self._switch()

    def restart_clock(self):
        if self.picture:
            old = self.picture
            self.picture = Picture(old.source, monotonic(), old.hold)
            self._switch()

    def _switch(self):
        if self.active and self.worker.program.follow_cast:
            if self.picture is None:
                self.stop('投放追色已停止。')
            else:
                self.worker.picture = self.picture

    def start(self, program, picture=None):
        if self.active:
            raise RuntimeError('請先停止目前的連動。')
        if program.backend == 'windows' and program.background and not light_identity.ambient_supported():
            raise RuntimeError('目前的圓映沒有 Windows 背景燈控身分。')
        if type(program.timer) is not int or not 0 <= program.timer <= 480:
            raise RuntimeError('定時停止須設定在 0 到 480 分鐘之間。')
        if program.mode not in MODES or (program.backend != 'preview' and
                (program.backend not in BACKENDS or program.target is None or program.target.reason)):
            raise RuntimeError('請先確認燈控裝置。')
        if program.mode == 'media':
            picture = self.picture if program.follow_cast else picture
            if picture is None:
                raise RuntimeError('目前沒有可用的投放成品或素材。')
        if program.mode == 'temperature' and (program.sensor is None or
                program.sensor.reason or not 0 <= program.low < program.high <= 150):
            raise RuntimeError('請確認溫度來源與色彩範圍。')
        self.error = False
        self.color = self.detail = ''
        self.message = '正在核對裝置與來源…'
        w = Engine(program, picture, self)
        self.worker = w
        w.sample.connect(self._display)
        w.finished.connect(self._done)
        w.start()
        self.changed.emit()

    @Slot(str, str)
    def _display(self, rgb, detail):
        if self.sender() != self.worker or not self.active or self.worker.cancel.is_set():
            return
        job = self.worker.program
        self.color, self.detail = rgb, detail
        self.message = f'{NAMES[job.backend]} · {MODES[job.mode]}　{detail}  {rgb}'
        if self.worker.waiting:
            self.message = '等待 Windows 交還燈控權，暫停送色。'
        if self.worker.deadline:
            self.message += f' · 剩 {self.worker.remaining()} 分'
        self.updated.emit()

    @Slot()
    def _done(self):
        worker = self.sender()
        if worker is self.worker:
            self.message = worker.error or worker.reason or '已停止燈控並釋放裝置。'
            self.error = bool(worker.error)
            self.color = self.detail = ''
            self.worker = None
            self.changed.emit()
        worker.deleteLater()

    def stop(self, reason=''):
        if self.active and not self.worker.cancel.is_set():
            self.worker.reason = reason
            self.worker.cancel.set()
            self.message = '正在停止燈效並釋放裝置…'
            self.changed.emit()
