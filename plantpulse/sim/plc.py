"""The PLC scan: read sensors, run interlocks, execute loops, drive outputs."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..tags import TagDatabase
from .dynamics import Sensor
from .faults import FaultManager
from .pid import PID
from .process import PUMP_RATED_RPM, Commands, Process

AUTO, MANUAL = 1, 0


class WriteRejected(ValueError):
    """The PLC refused an operator command. The message says why."""


@dataclass
class Loop:
    name: str
    description: str
    pv_tag: str
    sp_tag: str
    op_tag: str
    mode_tag: str
    pid: PID
    setpoint: float
    output: float
    mode: int = AUTO


@dataclass(frozen=True)
class Trip:
    """An ESD cause. ``delay`` filters transients; ``reset`` is the restart permissive."""

    tag: str
    high: bool
    limit: float
    reset: float
    delay: float

    def exceeded(self, value: float) -> bool:
        return value >= self.limit if self.high else value <= self.limit

    def healthy(self, value: float) -> bool:
        return value <= self.reset if self.high else value >= self.reset

    def describe(self) -> str:
        return f"{self.tag} {'>=' if self.high else '<='} {self.limit:g}"


TRIPS: List[Trip] = [
    Trip("LINE_PRESSURE_KPA", True, 950, 750, 0.5),
    Trip("TANK_01_LEVEL", True, 97, 92, 2.0),
    Trip("TANK_01_LEVEL", False, 5, 8, 2.0),
    Trip("MOTOR_TEMP_C", True, 105, 90, 2.0),
]


@dataclass
class Interlock:
    tripped: bool = False
    cause: Optional[str] = None
    since: Optional[float] = None
    timers: Dict[int, float] = field(default_factory=dict)


def _build_loops() -> List[Loop]:
    return [
        Loop(
            name="LIC-101",
            description="Tank level",
            pv_tag="TANK_01_LEVEL",
            sp_tag="TANK_01_LEVEL_SP",
            op_tag="VALVE_INLET_CMD",
            mode_tag="LIC_101_MODE",
            pid=PID(kp=2.5, ti=200),
            setpoint=55.0,
            output=50.0,
        ),
        Loop(
            name="PIC-201",
            description="Line pressure",
            pv_tag="LINE_PRESSURE_KPA",
            sp_tag="LINE_PRESSURE_SP",
            op_tag="PUMP_A_RPM_CMD",
            mode_tag="PIC_201_MODE",
            pid=PID(kp=0.9, ti=4, out_min=800, out_max=3600),
            setpoint=620.0,
            output=PUMP_RATED_RPM,
        ),
        Loop(
            name="PIC-301",
            description="Separator pressure",
            pv_tag="SEP_PRESSURE_KPA",
            sp_tag="SEP_PRESSURE_SP",
            op_tag="COMP_K1_CMD",
            mode_tag="PIC_301_MODE",
            pid=PID(kp=0.4, ti=40, direct=True),
            setpoint=350.0,
            output=50.0,
        ),
    ]


class PLC:
    def __init__(self, tags: TagDatabase, faults: FaultManager, seed: Optional[int] = None) -> None:
        rng = random.Random(seed)
        self.tags = tags
        self.faults = faults
        self.process = Process(rng)
        self.loops = _build_loops()
        self.interlock = Interlock()
        self._sensors: Dict[str, Sensor] = {
            "TANK_01_LEVEL": Sensor(0.12, 0.8, rng),
            "PUMP_A_RPM": Sensor(4.0, 0.2, rng),
            "PUMP_A_CURRENT": Sensor(0.25, 0.3, rng),
            "LINE_PRESSURE_KPA": Sensor(3.0, 0.3, rng),
            "FLOW_RATE_LPM": Sensor(7.0, 0.5, rng),
            "VALVE_INLET_POS": Sensor(0.08, 0.2, rng),
            "MOTOR_TEMP_C": Sensor(0.15, 2.0, rng),
            "INLET_FLOW_LPM": Sensor(9.0, 0.5, rng),
            "SEP_PRESSURE_KPA": Sensor(1.0, 0.5, rng),
            "COMP_K1_SPEED": Sensor(0.1, 0.2, rng),
        }
        for loop in self.loops:
            loop.pid.track(loop.output, loop.setpoint, loop.setpoint)

    # -- scan -----------------------------------------------------------------

    def scan(self, dt: float, now: float) -> None:
        self.faults.step(dt, now)
        self._read_sensors(dt, now)
        self._run_interlocks(now)
        self._run_loops(dt)
        self._publish(now)
        valve, pump, comp = (loop.output for loop in self.loops)
        commands = Commands(valve, pump, comp, isolated=self.interlock.tripped)
        self.process.step(dt, commands, self.faults.disturbances())

    def _read_sensors(self, dt: float, now: float) -> None:
        s = self.process.state
        truth = {
            "TANK_01_LEVEL": s.level_pct,
            "PUMP_A_RPM": s.pump_rpm,
            "PUMP_A_CURRENT": s.motor_a,
            "LINE_PRESSURE_KPA": s.line_kpa,
            "FLOW_RATE_LPM": s.flow_lpm,
            "VALVE_INLET_POS": s.valve_pct,
            "MOTOR_TEMP_C": s.motor_c,
            "INLET_FLOW_LPM": s.inlet_lpm,
            "SEP_PRESSURE_KPA": s.sep_kpa,
            "COMP_K1_SPEED": s.comp_pct,
        }
        for name, value in truth.items():
            definition = self.tags.definition(name)
            reading = self._sensors[name].read(value, dt)
            if value <= definition.lo + 0.002 * definition.span:
                reading = definition.lo  # low cut-off: no noise around a true zero
            elif value <= definition.hi:
                reading = min(max(reading, definition.lo), definition.hi)
            drift = self.faults.drift_fraction(name) * definition.span
            self.tags.update(name, reading + drift, now)

    def _run_interlocks(self, now: float) -> None:
        for index, trip in enumerate(TRIPS):
            if not trip.exceeded(self.tags.value(trip.tag)):
                self.interlock.timers.pop(index, None)
                continue
            started = self.interlock.timers.setdefault(index, now)
            if now - started >= trip.delay:
                self.trip(trip.describe(), now)

    def _run_loops(self, dt: float) -> None:
        for loop in self.loops:
            pv = self.tags.value(loop.pv_tag)
            if self.interlock.tripped:
                loop.output = 0.0
                loop.pid.track(loop.pid.out_min, loop.setpoint, pv)
            elif loop.mode == AUTO:
                loop.output = loop.pid.update(loop.setpoint, pv, dt)
            else:
                loop.pid.track(loop.output, loop.setpoint, pv)

    def _publish(self, now: float) -> None:
        for loop in self.loops:
            self.tags.update(loop.sp_tag, loop.setpoint, now)
            self.tags.update(loop.op_tag, loop.output, now)
            self.tags.update(loop.mode_tag, loop.mode, now)
        self.tags.update("ESD_INTERLOCK", float(self.interlock.tripped), now)

    # -- operator commands ----------------------------------------------------

    def write(self, name: str, value: float) -> float:
        """Apply an operator write and return the previous value."""
        definition = self.tags.definition(name)
        if not definition.writable:
            raise WriteRejected(f"{name} is read-only")
        if not math.isfinite(value) or not definition.lo <= value <= definition.hi:
            limits = f"{definition.lo:g} to {definition.hi:g} {definition.unit}".rstrip()
            raise WriteRejected(f"{value:g} is outside the range of {name} ({limits})")

        for loop in self.loops:
            if name == loop.sp_tag:
                previous, loop.setpoint = loop.setpoint, float(value)
                break
            if name == loop.mode_tag:
                if value not in (AUTO, MANUAL):
                    raise WriteRejected(f"{name} must be 0 (MANUAL) or 1 (AUTO)")
                previous, loop.mode = loop.mode, int(value)
                break
            if name == loop.op_tag:
                if loop.mode == AUTO:
                    raise WriteRejected(f"{loop.name} is in AUTO; switch it to MANUAL first")
                if self.interlock.tripped:
                    raise WriteRejected("ESD is tripped; reset it before driving outputs")
                previous, loop.output = loop.output, float(value)
                break
        else:
            raise WriteRejected(f"{name} is not wired to a control loop")
        # Reflect the write immediately instead of waiting for the next scan.
        self.tags.update(name, value, self.tags.read(name).ts)
        return float(previous)

    def trip(self, cause: str, now: float) -> bool:
        """Latch the ESD. Returns False if it was already tripped."""
        if self.interlock.tripped:
            return False
        self.interlock.tripped = True
        self.interlock.cause = cause
        self.interlock.since = now
        return True

    def reset_blockers(self) -> List[str]:
        """Permissives that still prevent an ESD reset."""
        return [
            f"{t.tag} must be {'below' if t.high else 'above'} {t.reset:g}"
            for t in TRIPS
            if not t.healthy(self.tags.value(t.tag))
        ]

    def reset(self) -> None:
        if not self.interlock.tripped:
            raise WriteRejected("ESD is not tripped")
        blockers = self.reset_blockers()
        if blockers:
            raise WriteRejected("ESD reset blocked: " + "; ".join(blockers))
        self.interlock = Interlock()
