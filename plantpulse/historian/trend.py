"""Downsampling of irregular samples into fixed trend buckets."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

WINDOWS: Dict[str, float] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "8h": 28800,
    "24h": 86400,
}

RESOLUTIONS: Dict[str, float] = {
    "1s": 1,
    "5s": 5,
    "15s": 15,
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
}

TARGET_POINTS = 300


@dataclass(frozen=True)
class TrendPoint:
    ts: float  # start of the bucket
    avg: float
    min: float
    max: float
    last: float


def auto_resolution(window_s: float) -> str:
    """Finest resolution that keeps a trend at or under TARGET_POINTS buckets."""
    for name, seconds in RESOLUTIONS.items():
        if window_s / seconds <= TARGET_POINTS:
            return name
    return "1h"


def mark_gaps(
    samples: Sequence[Tuple[float, float]], end: float, max_hold: float
) -> List[Tuple[float, Optional[float]]]:
    """Insert a ``None`` wherever a value has been held for longer than ``max_hold``.

    The historian writes a heartbeat even for a constant signal, so a longer
    silence means nothing was recording, not that nothing changed.
    """
    marked: List[Tuple[float, Optional[float]]] = []
    for index, (ts, value) in enumerate(samples):
        marked.append((ts, value))
        following = samples[index + 1][0] if index + 1 < len(samples) else end
        if following - ts > max_hold:
            marked.append((ts + max_hold, None))
    return marked


def downsample(
    samples: Sequence[Tuple[float, Optional[float]]],
    start: float,
    end: float,
    bucket_s: float,
) -> List[TrendPoint]:
    """Reduce ``(ts, value)`` samples to at most one point per bucket.

    Deadband compression leaves long gaps while a signal is steady and dense
    clusters while it moves, so a plain mean would be weighted towards the
    moving parts. Averages here are weighted by how long each value was held.

    Samples before ``start`` only establish the value in force at ``start``.
    Buckets where no value is known are omitted.
    """
    index = 0
    held: Optional[float] = None
    while index < len(samples) and samples[index][0] < start:
        held = samples[index][1]
        index += 1

    points: List[TrendPoint] = []
    number = math.floor(start / bucket_s)
    while number * bucket_s < end:
        left = number * bucket_s
        number += 1
        cursor, stop = max(left, start), min(left + bucket_s, end)
        area = duration = 0.0
        seen: List[float] = []
        while cursor < stop:
            in_bucket = index < len(samples) and samples[index][0] < stop
            until = samples[index][0] if in_bucket else stop
            if held is not None and until > cursor:
                area += held * (until - cursor)
                duration += until - cursor
                seen.append(held)
            cursor = until
            if in_bucket:
                held = samples[index][1]
                index += 1
        if seen:
            points.append(TrendPoint(left, area / duration, min(seen), max(seen), seen[-1]))
    return points
