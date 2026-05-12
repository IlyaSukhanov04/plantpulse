from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from plantpulse.api import create_app
from plantpulse.config import Settings
from plantpulse.sim.faults import FaultManager
from plantpulse.sim.plc import PLC
from plantpulse.station import Station
from plantpulse.tags import TagDatabase


class Clock:
    """Manual clock, so tests run hours of plant time in milliseconds."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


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


def advance(station: Station, seconds: float) -> None:
    for _ in range(round(seconds / station.dt)):
        station.clock.now += station.dt
        station.step(station.clock.now)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(db_path=str(tmp_path / "historian.db"), seed=1, backfill_s=0)


@pytest.fixture
def station(settings):
    station = Station(settings, clock=Clock())
    advance(station, 1)
    yield station
    station.close()


@pytest.fixture
def client(settings):
    app = create_app(settings, run_loop=False)
    station = app.state.station
    station.clock = Clock()
    with TestClient(app) as client:
        advance(station, 1)
        client.station = station
        yield client
