"""Discrete PID controller with anti-windup and bumpless transfer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class PID:
    """Positional PID in engineering units.

    ``direct=False`` is a reverse-acting controller: the output rises when the
    measurement is below setpoint (filling a tank). ``direct=True`` raises the
    output when the measurement is above setpoint (a gas compressor drawing
    down a separator).
    """

    kp: float
    ti: float  # integral time, seconds
    td: float = 0.0  # derivative time, seconds
    out_min: float = 0.0
    out_max: float = 100.0
    direct: bool = False

    def __post_init__(self) -> None:
        if self.ti <= 0:
            raise ValueError("ti must be positive")
        if self.out_min >= self.out_max:
            raise ValueError("out_min must be below out_max")
        self._integral = self.out_min
        self._last_pv: Optional[float] = None

    def _error(self, sp: float, pv: float) -> float:
        return pv - sp if self.direct else sp - pv

    def update(self, sp: float, pv: float, dt: float) -> float:
        error = self._error(sp, pv)

        # Derivative acts on the measurement so setpoint steps do not kick the output.
        derivative = 0.0
        if self.td and self._last_pv is not None and dt > 0:
            slope = (pv - self._last_pv) / dt
            derivative = self.kp * self.td * (slope if self.direct else -slope)
        self._last_pv = pv

        integral = self._integral + self.kp / self.ti * error * dt
        unclamped = self.kp * error + integral + derivative

        # Conditional integration: stop integrating while it would push the
        # output further into the limit it is already sitting on.
        pushing_high = unclamped > self.out_max and error > 0
        pushing_low = unclamped < self.out_min and error < 0
        if not (pushing_high or pushing_low):
            self._integral = integral
        return min(max(unclamped, self.out_min), self.out_max)

    def track(self, output: float, sp: float, pv: float) -> None:
        """Back-calculate the integral so the next AUTO output starts at ``output``."""
        self._integral = output - self.kp * self._error(sp, pv)
        self._last_pv = pv
