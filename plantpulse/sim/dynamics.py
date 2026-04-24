"""Small building blocks shared by the process model: lags, actuators and noise."""

from __future__ import annotations

import math
import random
from typing import Optional


def lag(current: float, target: float, tau: float, dt: float) -> float:
    """First-order lag, exact for any step size."""
    if tau <= 0:
        return target
    return target + (current - target) * math.exp(-dt / tau)


def slew(current: float, target: float, rate: float, dt: float) -> float:
    """Move towards ``target`` at no more than ``rate`` units per second."""
    step = rate * dt
    return current + min(max(target - current, -step), step)


class Wander:
    """Mean-reverting random walk (Ornstein-Uhlenbeck).

    Used for slow disturbances such as feed composition and customer demand,
    where white noise would look nothing like a real plant.
    """

    def __init__(self, sigma: float, tau: float, rng: random.Random) -> None:
        self.sigma = sigma
        self.tau = tau
        self.value = 0.0
        self._rng = rng

    def step(self, dt: float) -> float:
        decay = math.exp(-dt / self.tau)
        kick = self.sigma * math.sqrt(1 - decay**2) * self._rng.gauss(0, 1)
        self.value = self.value * decay + kick
        return self.value


class Sensor:
    """Transmitter with a damping filter and Gaussian noise."""

    def __init__(self, noise: float, damping: float, rng: random.Random) -> None:
        self.noise = noise
        self.damping = damping
        self._rng = rng
        self._filtered: Optional[float] = None

    def read(self, true_value: float, dt: float) -> float:
        raw = true_value + self._rng.gauss(0, self.noise)
        if self._filtered is None:
            self._filtered = true_value
        self._filtered = lag(self._filtered, raw, self.damping, dt)
        return self._filtered
