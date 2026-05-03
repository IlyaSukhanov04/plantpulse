"""Deadband (boxcar) compression for historian samples."""

from __future__ import annotations

from typing import List, Optional

from ..tags import TagValue


class DeadbandFilter:
    """Decides which samples of one tag are worth storing.

    A sample is stored when it leaves the deadband around the last stored
    value, when quality changes, or when ``heartbeat`` seconds pass without a
    write. When the deadband is broken after a quiet period, the sample just
    before the break is stored too. Without it, a step change would be drawn
    as a slow ramp from the last stored point.
    """

    def __init__(self, deadband: float, heartbeat: float = 60.0) -> None:
        self.deadband = deadband
        self.heartbeat = heartbeat
        self._stored: Optional[TagValue] = None
        self._held: Optional[TagValue] = None  # newest sample that was not stored

    def offer(self, sample: TagValue) -> List[TagValue]:
        """Return the samples to write, oldest first."""
        last = self._stored
        if last is None:
            return self._store([sample])
        if sample.quality is not last.quality or (
            abs(sample.value - last.value) >= self.deadband and sample.value != last.value
        ):
            return self._store([self._held, sample] if self._held else [sample])
        if sample.ts - last.ts >= self.heartbeat:
            return self._store([sample])
        self._held = sample
        return []

    def _store(self, samples: List[TagValue]) -> List[TagValue]:
        self._stored = samples[-1]
        self._held = None
        return samples
