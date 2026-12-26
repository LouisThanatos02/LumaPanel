"""Temperature color input. Each background session owns only its own reader."""
from dataclasses import dataclass, field
import re
from time import monotonic, sleep

import standalone
import telemetry


_WARMUP = 4.0
_MISSING_CPU = '未取得 CPU 溫度，請確認 MSI Afterburner 已開啟 CPU 溫度監測。'
_MISSING_GPU = '未取得顯卡溫度，請確認驅動程式與溫度來源。'
_CHANGED = '溫度來源或顯卡順序已變更，請重新讀取並選擇。'
_EXPIRED = '溫度資料已過期或時間異常，請重新讀取。'
_FAILED = '無法讀取溫度，請檢查監測來源。'


def _number(value):
    return type(value) in (int, float) and 0 <= value <= 150


def color_for(temp, low=40, high=80):
    """Interpolate between cyan, amber and red, clamped at the two thresholds."""
    if not (_number(low) and _number(high) and low < high):
        raise ValueError('溫度範圍須在 0 至 150°C 之間，且高溫須大於低溫。')
    if not _number(temp):
        raise ValueError('溫度讀值無效。')
    position = 2 * (min(high, max(low, temp)) - low) / (high - low)
    cold, middle, hot = (34, 204, 255), (255, 206, 50), (255, 64, 56)
    first, second = (cold, middle) if position <= 1 else (middle, hot)
    mix = position if position <= 1 else position - 1
    return '#' + ''.join(f'{round(a + (b-a)*mix):02X}' for a, b in zip(first, second))


@dataclass(frozen=True)
class Target:
    title: str
    reason: str
    index: int  # -1 for CPU, zero-based GPU index otherwise
    provider: str = field(repr=False)
    name: str = field(repr=False)


def _name(card):
    # The provider reports model names only. Reject malformed names rather than
    # presenting a path, device identifier or untrusted control text as a label.
    name = card.name
    if (not isinstance(name, str) or not name.strip() or not name.isprintable()
            or len(name) > 160 or re.search(r'[/\\<>]|[a-f0-9]{16}|(?:serial|s/n)\s*[:=]', name, re.I)):
        return ''
    return name.strip()


def _targets(sample):
    cpu = '' if _number(sample.cpu_temp) and sample.cpu_temp > 0 else _MISSING_CPU
    options = [Target('CPU', cpu, -1, sample.provider, sample.cpu_source)]
    names = [_name(card).casefold() for card in sample.gpus]
    for index, card in enumerate(sample.gpus):
        name = _name(card)
        reason = ''
        if not name:
            reason = '無法辨識顯卡名稱。'
        elif names.count(name.casefold()) != 1:
            reason = '同名顯卡無法可靠區分，請改用其他溫度來源。'
        elif not _number(card.temperature):
            reason = _MISSING_GPU
        title = f'GPU {index} · {name}' if name else f'GPU {index}'
        options.append(Target(title, reason, index, sample.provider, name))
    return options


def _source():
    try:
        return standalone.source()
    except Exception:
        raise RuntimeError(_FAILED) from None


def list_targets() -> list[Target]:
    """Wait briefly for asynchronous GPU data, without borrowing the monitor reader."""
    until = monotonic() + _WARMUP
    source = _source()
    try:
        while True:
            try:
                sample = source.read()
            except ValueError:
                sample = None  # Both providers may still be starting.
            except Exception:
                raise RuntimeError(_FAILED) from None
            remaining = until - monotonic()
            if telemetry.fresh(sample):
                try:
                    rows = _targets(sample)
                except (AttributeError, TypeError, ValueError):
                    raise RuntimeError(_FAILED) from None
                # Windows can return CPU data before the first GPU lookup finishes.
                if remaining <= 0 or (sample.gpus and not any(
                        row.reason == _MISSING_GPU for row in rows)):
                    return rows
            elif remaining <= 0:
                raise RuntimeError(_FAILED if sample is None else _EXPIRED)
            sleep(min(.25, remaining))
    finally:
        source.close()


class Sampler:
    """Single-threaded. Any loss after the first good value ends the session."""
    def __init__(self, target, low=40, high=80):
        if not isinstance(target, Target):
            raise RuntimeError('請先選擇溫度來源。')
        if target.reason:
            raise RuntimeError(target.reason)
        try:
            color_for(low, low, high)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from None
        self.target = target
        self.low, self.high = low, high
        self.temperature = None
        self._stamp = None
        self._until = monotonic() + _WARMUP
        self._source = _source()

    def _wait(self, reason):
        if self._stamp is None and monotonic() < self._until:
            return None
        raise RuntimeError(reason)

    def _read(self):
        try:
            sample = self._source.read()
        except ValueError:
            return self._wait(_FAILED)
        except Exception:
            raise RuntimeError(_FAILED) from None
        if not telemetry.fresh(sample) or (self._stamp is not None and sample.stamp < self._stamp):
            raise RuntimeError(_EXPIRED)
        target = self.target
        if sample.provider != target.provider:
            raise RuntimeError(_CHANGED)
        if target.index == -1:
            value = sample.cpu_temp
            if not _number(value) or value <= 0:
                return self._wait(_MISSING_CPU)
            if sample.cpu_source != target.name:
                raise RuntimeError(_CHANGED)
        else:
            if not sample.gpus:
                return self._wait(_MISSING_GPU)
            if not 0 <= target.index < len(sample.gpus):
                raise RuntimeError(_CHANGED)
            actual = _targets(sample)[target.index + 1]
            if actual.reason == _MISSING_GPU and target.name == actual.name:
                return self._wait(_MISSING_GPU)
            if actual != target:
                raise RuntimeError(_CHANGED)
            value = sample.gpus[target.index].temperature
        self._stamp = sample.stamp
        self.temperature = float(value)
        return color_for(self.temperature, self.low, self.high)

    def read(self):
        if self._source is None:
            raise RuntimeError('溫度連動已停止。')
        try:
            return self._read()
        except RuntimeError:
            self.close()
            raise
        except Exception:
            self.close()
            raise RuntimeError(_FAILED) from None

    def close(self):
        self.temperature = None
        source, self._source = self._source, None
        if source is not None:
            source.close()
