import random

import pytest

from plantpulse.sim.dynamics import Sensor, Wander, lag, slew
from plantpulse.sim.pid import PID


def drive(pid: PID, sp: float, pv: float, seconds: float, dt: float = 0.1) -> float:
    """Closed loop around a first-order process with unity gain."""
    for _ in range(round(seconds / dt)):
        pv = lag(pv, pid.update(sp, pv, dt), 5.0, dt)
    return pv


def test_removes_steady_state_error():
    assert drive(PID(kp=1, ti=5), sp=40, pv=0, seconds=120) == pytest.approx(40, abs=0.1)


def test_direct_action_raises_output_above_setpoint():
    reverse, direct = PID(kp=1, ti=1e9), PID(kp=1, ti=1e9, direct=True)
    assert reverse.update(50, 60, 0.1) == 0
    assert direct.update(50, 60, 0.1) == pytest.approx(10)


def test_output_is_limited():
    pid = PID(kp=10, ti=1, out_min=20, out_max=80)
    assert pid.update(100, 0, 0.1) == 80
    assert pid.update(0, 100, 0.1) == 20


def test_integral_does_not_wind_up():
    pid = PID(kp=1, ti=1)
    for _ in range(10_000):
        pid.update(200, 0, 0.1)  # unreachable setpoint, output pinned at 100
    # Once the measurement passes setpoint the output must leave the limit at once.
    assert pid.update(200, 220, 0.1) < 100


def test_transfer_to_auto_is_bumpless():
    pid = PID(kp=2, ti=10)
    pid.track(output=63, sp=50, pv=45)
    assert pid.update(50, 45, 0.1) == pytest.approx(63, abs=0.2)


def test_derivative_ignores_setpoint_steps():
    pid = PID(kp=1, ti=1e9, td=10)
    pid.update(50, 50, 0.1)
    assert pid.update(60, 50, 0.1) == pytest.approx(10)


@pytest.mark.parametrize("kwargs", [{"ti": 0}, {"ti": 1, "out_min": 5, "out_max": 5}])
def test_invalid_tuning(kwargs):
    with pytest.raises(ValueError):
        PID(kp=1, **kwargs)


def test_lag_is_independent_of_step_size():
    fine = 0.0
    for _ in range(100):
        fine = lag(fine, 10, 3, 0.1)
    assert fine == pytest.approx(lag(0, 10, 3, 10))


def test_slew_limits_rate_and_does_not_overshoot():
    assert slew(0, 100, rate=5, dt=1) == 5
    assert slew(98, 100, rate=5, dt=1) == 100


def test_wander_is_centred_with_the_requested_spread():
    wander = Wander(sigma=2, tau=1, rng=random.Random(3))
    values = [wander.step(0.5) for _ in range(20_000)]
    mean = sum(values) / len(values)
    spread = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
    assert mean == pytest.approx(0, abs=0.1)
    assert spread == pytest.approx(2, rel=0.05)


def test_sensor_is_noisy_but_unbiased():
    sensor = Sensor(noise=1, damping=0.5, rng=random.Random(3))
    values = [sensor.read(50, 0.1) for _ in range(5_000)]
    assert len(set(values)) > 1000
    assert sum(values) / len(values) == pytest.approx(50, abs=0.1)
