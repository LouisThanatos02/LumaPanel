"""User-initiated SignalRGB app links and local color sampling. No hardware I/O."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
import re

from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPainterPath

from framing import paint_frame


def signal_ready():
    """Require SignalRGB's registered handler. Never start an arbitrary command."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r'signalrgb\shell\open\command') as key:
            raw = winreg.QueryValueEx(key, '')[0]
        command = re.match(r'^\s*"([^"]+)"\s+', raw)
        if not command or '%1' not in raw:
            return False
        launcher = Path(command.group(1))
        return (launcher.is_absolute() and launcher.name.lower() in
                ('signalrgblauncher.exe', 'signalrgb.exe') and launcher.is_file())
    except (ImportError, OSError, TypeError, ValueError):
        return False


def scaled_color(color, brightness):
    if not isinstance(color, str) or not re.fullmatch('#[a-fA-F0-9]{6}', color):
        raise ValueError('請輸入六位色碼，例如 #62E3CB。')
    if type(brightness) is not int or not 0 <= brightness <= 100:
        raise ValueError('亮度須在 0 到 100 之間。')
    return '#' + ''.join(f'{(int(color[i:i+2], 16)*brightness+50)//100:02X}' for i in (1, 3, 5))


def signal_url(mode, color='#62E3CB', speed=50):
    # SignalRGB application URLs. Never accept an arbitrary scheme or effect name.
    if mode == 'devices':
        return 'signalrgb://view/devices'
    if mode == 'rainbow':
        return 'signalrgb://effect/apply/Rainbow?vertical=false'
    if mode not in ('solid', 'breathe', 'off') or type(speed) is not int or not 1 <= speed <= 100:
        raise ValueError('請重新選擇燈效與速度。')
    rgb = '000000' if mode == 'off' else scaled_color(color, 100)[1:]
    breathe = 'true' if mode == 'breathe' else 'false'
    return f'signalrgb://effect/apply/Solid%20Color?breathe={breathe}&color=%23{rgb}&speed={speed}'


def send_signal(mode, color='#62E3CB', speed=50):
    url = signal_url(mode, color, speed)
    if not signal_ready():
        raise RuntimeError('未偵測到 SignalRGB。請確認已安裝並能開啟，再按「重新偵測」。')
    if not QDesktopServices.openUrl(QUrl.fromEncoded(url.encode('ascii'), QUrl.StrictMode)):
        raise RuntimeError('Windows 無法開啟 SignalRGB。請檢查安裝與通訊協定設定。')


def snapshot(preview, size=220):
    """Render the visible crop once from memory without touching the user's view."""
    image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    if preview is not None and preview.clip is not None and not preview.frame.isNull():
        p = QPainter(image)
        try:
            p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
            r = size/2
            p.translate(r, r)
            mask = QPainterPath()
            mask.addEllipse(QPointF(), r, r)
            paint_frame(p, preview.clip, replace(preview.view), preview.frame, r, mask)
        finally:
            p.end()
    return image


def palette(image, count=5):
    """Pick representative colors from the round crop without black padding."""
    thumb = image.scaled(40, 40, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    bins = Counter()
    sums = {}
    for y in range(thumb.height()):
        for x in range(thumb.width()):
            c = thumb.pixelColor(x, y)
            if c.alpha() < 128 or c.value() < 18:
                continue
            rgb = c.getRgb()[:3]
            key = tuple(v//32 for v in rgb)
            bins[key] += 1
            total = sums.setdefault(key, [0, 0, 0])
            for i, value in enumerate(rgb):
                total[i] += value
    choices = []
    for key, n in bins.most_common():
        rgb = tuple(round(v/n) for v in sums[key])
        if all(sum((a-b)**2 for a, b in zip(rgb, old)) >= 50**2 for old in choices):
            choices.append(rgb)
            if len(choices) >= count:
                break
    return [QColor(*rgb).name().upper() for rgb in choices]
