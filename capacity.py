"""Estimates for silent H.264 output. Only the device's exact upload check is binding."""
from dataclasses import dataclass
import math

MIB = 1024 * 1024
LIMIT = 100 * MIB
NORMAL = 3000
ECONOMY = 1800
MINIMUM = 180
BUFFER_SECONDS = 2


@dataclass(frozen=True)
class Plan:
    video: bool
    budget: int
    rate: int | None
    estimate: int | None


def plan(items, available, economical):
    budget = LIMIT if available is None else max(0, min(LIMIT, available))
    if not items or len(items) == 1 and not items[0].clip.motion:
        return Plan(False, budget, None, None)
    if any(item.seconds <= 0 for item in items):
        return Plan(True, budget, ECONOMY if economical else None, None)
    # Reserve one VBV buffer per separately encoded segment, and room for MP4 tables.
    seconds = sum(math.ceil(item.seconds * 24) / 24 + BUFFER_SECONDS for item in items)
    overhead = 16384 + len(items) * 4096
    bytes_per_kbps = seconds * 1000 / 8 * 1.04
    rate = None
    if economical:
        target = math.floor((budget - overhead) / bytes_per_kbps)
        rate = min(ECONOMY, max(MINIMUM, target))
    estimate = math.ceil((rate or NORMAL) * bytes_per_kbps) + overhead
    return Plan(True, budget, rate, estimate)


def size(value):
    if 0 < value < MIB:
        return f'{math.ceil(value/1024)} KiB'
    if 0 < value < 10*MIB:
        return f'{value/MIB:.2f} MiB'
    return f'{value/MIB:.1f} MiB'
