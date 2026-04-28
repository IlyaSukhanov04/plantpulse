from __future__ import annotations

import pytest

from plantpulse.sim.faults import FaultManager
from plantpulse.sim.plc import PLC
from plantpulse.tags import TagDatabase


class Rig:
    """A PLC with its own clock and no alarms or historian."""

    def __init__(self, seed: int = 1) -> None:
        self.tags = TagDatabase()
        self.faults = FaultManager()
        self.plc = PLC(self.tags, self.faults, seed)
        self.now = 0.0

    def run(self, seconds: float, dt: float = 0.1) -> None:
        for _ in range(round(seconds / dt)):
            self.now += dt
            self.plc.scan(dt, self.now)

    def __getitem__(self, tag: str) -> float:
        return self.tags.value(tag)


@pytest.fixture
def rig() -> Rig:
    return Rig()
