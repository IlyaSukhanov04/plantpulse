"""Fault injection.

Faults ramp in and out instead of switching, so the alarm engine sees the same
sort of approach to a limit that a real failure would produce.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional

from .process import Disturbances


class FaultType(str, Enum):
    SEAL_LEAK = "seal_leak"
    PUMP_CAVITATION = "pump_cavitation"
    SENSOR_DRIFT = "sensor_drift"
    VALVE_STUCK = "valve_stuck"
    PRESSURE_SURGE = "pressure_surge"


@dataclass(frozen=True)
class FaultSpec:
    label: str
    description: str
    ramp_s: float  # seconds from 0 to full intensity


SPECS: Dict[FaultType, FaultSpec] = {
    FaultType.SEAL_LEAK: FaultSpec(
        "Seal leak",
        "The mechanical seal on P-A passes product. Export flow drops while the pump "
        "speeds up and runs hot.",
        15.0,
    ),
    FaultType.PUMP_CAVITATION: FaultSpec(
        "Pump cavitation",
        "Vapour at the impeller eye. Head collapses and motor current chatters.",
        6.0,
    ),
    FaultType.SENSOR_DRIFT: FaultSpec(
        "Sensor drift",
        "One transmitter slowly reads high, so its loop controls to the wrong value.",
        90.0,
    ),
    FaultType.VALVE_STUCK: FaultSpec(
        "Inlet valve stuck",
        "FCV-101 ignores small commands. At 100 % it does not move at all.",
        0.0,
    ),
    FaultType.PRESSURE_SURGE: FaultSpec(
        "High-pressure surge",
        "The export header packs downstream. Above about 90 % this ends in an ESD trip.",
        5.0,
    ),
}

DRIFT_TARGETS = ("TANK_01_LEVEL", "LINE_PRESSURE_KPA", "MOTOR_TEMP_C", "FLOW_RATE_LPM")
DRIFT_SPAN_FRACTION = 0.25  # full-severity drift, as a fraction of instrument span


@dataclass
class ActiveFault:
    type: FaultType
    severity: float
    injected_at: float
    target: Optional[str] = None
    expires_at: Optional[float] = None


class FaultManager:
    def __init__(self) -> None:
        self._active: Dict[FaultType, ActiveFault] = {}
        self._intensity: Dict[FaultType, float] = {fault: 0.0 for fault in FaultType}
        self._drift_target: str = DRIFT_TARGETS[0]

    def inject(
        self,
        fault: FaultType,
        severity: float,
        now: float,
        target: Optional[str] = None,
        duration_s: Optional[float] = None,
    ) -> ActiveFault:
        if not 0 < severity <= 1:
            raise ValueError("severity must be above 0 and at most 1")
        if duration_s is not None and duration_s <= 0:
            raise ValueError("duration_s must be positive")
        if fault is FaultType.SENSOR_DRIFT:
            target = target or DRIFT_TARGETS[0]
            if target not in DRIFT_TARGETS:
                raise ValueError(f"drift target must be one of {', '.join(DRIFT_TARGETS)}")
            if target != self._drift_target:
                self._intensity[fault] = 0.0
            self._drift_target = target
        elif target is not None:
            raise ValueError(f"{fault.value} does not take a target")
        expires_at = now + duration_s if duration_s is not None else None
        active = ActiveFault(fault, severity, now, target, expires_at)
        self._active[fault] = active
        return active

    def clear(self, fault: FaultType) -> bool:
        removed = self._active.pop(fault, None) is not None
        if removed and fault is FaultType.SENSOR_DRIFT:
            self._intensity[fault] = 0.0  # a transmitter is recalibrated, it does not heal
        return removed

    def clear_all(self) -> List[FaultType]:
        return [fault for fault in list(self._active) if self.clear(fault)]

    def get(self, fault: FaultType) -> Optional[ActiveFault]:
        return self._active.get(fault)

    def intensity(self, fault: FaultType) -> float:
        return self._intensity[fault]

    def step(self, dt: float, now: float) -> None:
        for fault, active in list(self._active.items()):
            if active.expires_at is not None and now >= active.expires_at:
                self.clear(fault)
        for fault, current in self._intensity.items():
            injected = self._active.get(fault)
            goal = injected.severity if injected else 0.0
            ramp = SPECS[fault].ramp_s
            step = dt / ramp if ramp else 1.0
            self._intensity[fault] = current + min(max(goal - current, -step), step)

    def disturbances(self) -> Disturbances:
        return Disturbances(
            seal_leak=self._intensity[FaultType.SEAL_LEAK],
            cavitation=self._intensity[FaultType.PUMP_CAVITATION],
            surge=self._intensity[FaultType.PRESSURE_SURGE],
            valve_stiction=self._intensity[FaultType.VALVE_STUCK],
        )

    def drift_fraction(self, tag: str) -> float:
        """Sensor offset for ``tag`` as a fraction of its span."""
        if tag != self._drift_target:
            return 0.0
        return self._intensity[FaultType.SENSOR_DRIFT] * DRIFT_SPAN_FRACTION
