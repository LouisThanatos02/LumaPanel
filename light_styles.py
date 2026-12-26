"""Color transforms shared by lighting output and offline previews."""
from math import cos, isfinite, tau
import re


DEFAULT_COLORS = ('#22CCFF', '#FFCE32', '#FF4038')


def _rgb(color):
    if not isinstance(color, str) or not re.fullmatch('#[a-fA-F0-9]{6}', color):
        raise ValueError('請輸入六位色碼，例如 #62E3CB。')
    return bytes.fromhex(color[1:])


def _palette(colors):
    if not isinstance(colors, (tuple, list)) or len(colors) != 3:
        raise ValueError('請設定三個燈色。')
    return tuple(_rgb(color) for color in colors)


def _mix(first, second, ratio):
    return '#' + ''.join(f'{round(a + (b-a)*ratio):02X}' for a, b in zip(first, second))


def _cycle(phase):
    if type(phase) is not int and not (type(phase) is float and isfinite(phase)):
        raise ValueError('燈效播放進度無效。')
    return phase % 1


def gradient(colors, phase):
    """Visit all three colors per cycle, easing at each one and across the seam."""
    palette = _palette(colors)
    position = 3 * _cycle(phase)
    index = int(position)
    t = position - index
    return _mix(palette[index % 3], palette[(index + 1) % 3], t*t*(3 - 2*t))


def temperature(colors, value, low, high):
    """Clamp the reading and use the middle color halfway between thresholds."""
    if not all(type(n) in (int, float) and 0 <= n <= 150 for n in (value, low, high)) or low >= high:
        raise ValueError('溫度須在 0 至 150°C 之間，且高溫須大於低溫。')
    cold, middle, hot = _palette(colors)
    position = 2 * (min(high, max(low, value)) - low) / (high - low)
    if position <= 1:
        return _mix(cold, middle, position)
    return _mix(middle, hot, position - 1)


def breath(color, phase, floor):
    """Brightness starts at full and reaches floor percent half a cycle later."""
    if type(floor) is not int or not 0 <= floor <= 100:
        raise ValueError('呼吸最低亮度須在 0 到 100% 之間。')
    level = round((100 + floor + (100 - floor)*cos(tau*_cycle(phase))) / 2)
    return '#' + ''.join(f'{(n*level + 50)//100:02X}' for n in _rgb(color))


def media(color, saturation):
    """Scale HSV saturation, keeping the brightest channel and hue unchanged."""
    if type(saturation) is not int or not 0 <= saturation <= 200:
        raise ValueError('素材飽和度須在 0 到 200% 之間。')
    rgb = _rgb(color)
    peak = max(rgb)
    spread = peak - min(rgb)
    if saturation == 100 or not spread:
        return color.upper()
    scale = min(saturation / 100, peak / spread)
    return '#' + ''.join(f'{round(peak - (peak-n)*scale):02X}' for n in rgb)
