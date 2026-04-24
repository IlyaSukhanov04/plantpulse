"""Physics of the simulated station.

    feed --> [V-100 separator] --(FCV-101)--> [TANK-01] --(P-A pump)--> export line
                    |
                    +--> [K-1 gas compressor]

Pressures are kPa gauge, flows are L/min. The model is deliberately lumped:
one state per vessel, a quadratic pump curve against a quadratic system curve,
and a single thermal mass for the motor.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .dynamics import Wander, lag, slew

TANK_LITRES = 5000.0
VALVE_CV = 2400.0  # L/min through a fully open inlet valve at nominal separator pressure
SEP_NOMINAL_KPA = 350.0
SEP_GAIN = 0.6  # kPa/s per % of gas imbalance

PUMP_RATED_RPM = 2950.0
PUMP_SHUTOFF_KPA = 800.0  # shut-off head at rated speed
PUMP_DROOP = 1.25e-4  # kPa per (L/min)^2
LINE_CV = 58.6  # L/min per sqrt(kPa) towards the export header
EXPORT_BACK_KPA = 200.0
SURGE_BACK_KPA = 850.0  # extra back-pressure from a full-severity surge
TANK_HEAD_KPA = 25.0  # static head on the pump suction with a full tank
SEAL_LEAK_LPM = 260.0

AMBIENT_C = 22.0
MOTOR_NOMINAL_A = 32.0
MOTOR_TAU_S = 150.0


@dataclass
class Commands:
    """What the PLC asks the field devices to do."""

    valve_pct: float = 50.0
    pump_rpm: float = PUMP_RATED_RPM
    comp_pct: float = 50.0
    isolated: bool = False  # ESD: feed shut in, export block valve closed


@dataclass
class Disturbances:
    """Fault intensities, each 0..1."""

    seal_leak: float = 0.0
    cavitation: float = 0.0
    surge: float = 0.0
    valve_stiction: float = 0.0


@dataclass
class ProcessState:
    level_pct: float = 55.0
    valve_pct: float = 50.0
    pump_rpm: float = PUMP_RATED_RPM
    line_kpa: float = 620.0
    flow_lpm: float = 1200.0
    leak_lpm: float = 0.0
    motor_a: float = MOTOR_NOMINAL_A
    motor_c: float = 66.0
    sep_kpa: float = SEP_NOMINAL_KPA
    comp_pct: float = 50.0
    inlet_lpm: float = 1200.0


class Process:
    def __init__(self, rng: random.Random) -> None:
        self.state = ProcessState()
        self._gas_feed = Wander(sigma=2.0, tau=45, rng=rng)
        self._demand = Wander(sigma=0.02, tau=30, rng=rng)
        self._chatter = Wander(sigma=1.0, tau=0.3, rng=rng)

    def step(self, dt: float, cmd: Commands, dist: Disturbances) -> ProcessState:
        s = self.state
        self._step_separator(s, dt, cmd)
        self._step_valve(s, dt, cmd, dist)
        self._step_pump(s, dt, cmd, dist)
        net_lpm = s.inlet_lpm - s.flow_lpm - s.leak_lpm
        level = s.level_pct + net_lpm / 60 * dt / TANK_LITRES * 100
        s.level_pct = min(max(level, 0.0), 100.0)
        return s

    def _step_separator(self, s: ProcessState, dt: float, cmd: Commands) -> None:
        s.comp_pct = lag(s.comp_pct, cmd.comp_pct, 4.0, dt)
        gas_in = 0.0 if cmd.isolated else 50.0 + self._gas_feed.step(dt)
        gas_out = s.comp_pct * s.sep_kpa / SEP_NOMINAL_KPA
        s.sep_kpa = max(s.sep_kpa + SEP_GAIN * (gas_in - gas_out) * dt, 0.0)

    def _step_valve(self, s: ProcessState, dt: float, cmd: Commands, dist: Disturbances) -> None:
        # A sticking valve ignores any command inside its stiction band. At full
        # severity the band covers the whole stroke, so the valve never moves,
        # not even for an ESD.
        if abs(cmd.valve_pct - s.valve_pct) >= dist.valve_stiction * 100:
            s.valve_pct = slew(s.valve_pct, cmd.valve_pct, 20.0 if cmd.isolated else 6.0, dt)
        s.inlet_lpm = VALVE_CV * s.valve_pct / 100 * math.sqrt(s.sep_kpa / SEP_NOMINAL_KPA)

    def _step_pump(self, s: ProcessState, dt: float, cmd: Commands, dist: Disturbances) -> None:
        s.pump_rpm = lag(s.pump_rpm, cmd.pump_rpm, 2.0, dt)
        speed = s.pump_rpm / PUMP_RATED_RPM
        running = speed > 0.02

        # A nearly empty tank starves the suction and cavitates on its own.
        starvation = min(max((8.0 - s.level_pct) / 8.0, 0.0), 1.0)
        cavitation = max(dist.cavitation, starvation) if running else 0.0
        chatter = self._chatter.step(dt) * cavitation

        # The seal leaks from the pump casing, so an empty tank has nothing to lose.
        s.leak_lpm = dist.seal_leak * SEAL_LEAK_LPM * math.sqrt(max(s.line_kpa, 0.0) / 620)
        shutoff = (PUMP_SHUTOFF_KPA + TANK_HEAD_KPA * (s.level_pct - 55) / 100) * speed**2
        shutoff *= max(1 - 0.5 * cavitation + 0.12 * chatter, 0.0)
        if s.level_pct <= 0.0:
            shutoff = 0.0
            s.leak_lpm = 0.0
        # Flow lost through the seal still has to come up the pump curve.
        head = shutoff - PUMP_DROOP * (2 * s.flow_lpm + s.leak_lpm) * s.leak_lpm

        if cmd.isolated:
            # Block valve closed: the trapped line bleeds down through the relief.
            s.line_kpa = lag(s.line_kpa, 0.0, 9.0, dt)
            s.flow_lpm = lag(s.flow_lpm, 0.0, 0.8, dt)
        else:
            back = EXPORT_BACK_KPA + dist.surge * SURGE_BACK_KPA
            cv = LINE_CV * (1 + self._demand.step(dt))
            droop = PUMP_DROOP * cv**2
            # Intersection of the pump curve and the system curve. The header
            # pressure holds when the pump cannot overcome it.
            target = max((head + droop * back) / (1 + droop), back)
            s.line_kpa = lag(s.line_kpa, target, 1.5, dt)
            flow = cv * math.sqrt(max(s.line_kpa - back, 0.0)) if head > back else 0.0
            s.flow_lpm = lag(s.flow_lpm, flow, 0.8, dt)

        self._step_motor(s, dt, speed, cavitation, chatter, dist.seal_leak)

    def _step_motor(
        self,
        s: ProcessState,
        dt: float,
        speed: float,
        cavitation: float,
        chatter: float,
        seal_leak: float,
    ) -> None:
        if speed > 0.02:
            throughput = (s.flow_lpm + s.leak_lpm) / 60_000  # m3/s
            efficiency = 0.70 * (1 - 0.35 * cavitation)
            shaft_kw = throughput * s.line_kpa / efficiency + 2.0 * speed**3
            load_a = shaft_kw * 1000 / (math.sqrt(3) * 400 * 0.86)
            s.motor_a = max(math.hypot(9.0 * speed, load_a) + 2.5 * chatter, 0.0)
        else:
            s.motor_a = 0.0
        rise = 44.0 * (s.motor_a / MOTOR_NOMINAL_A) ** 2
        rise += (28.0 * seal_leak + 14.0 * cavitation) * min(speed, 1.0)
        s.motor_c = lag(s.motor_c, AMBIENT_C + rise, MOTOR_TAU_S, dt)
