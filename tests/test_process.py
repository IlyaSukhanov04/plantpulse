import random

import pytest

from plantpulse.sim.process import TANK_LITRES, Commands, Disturbances, Process


def run(process, seconds, cmd=None, dist=None, dt=0.1):
    for _ in range(round(seconds / dt)):
        process.step(dt, cmd or Commands(), dist or Disturbances())
    return process.state


@pytest.fixture
def process():
    return Process(random.Random(1))


def test_mass_balance_closes(process):
    """Level change equals the integral of inflow minus outflow."""
    start = process.state.level_pct
    litres = 0.0
    for _ in range(600):
        s = process.step(0.1, Commands(valve_pct=70), Disturbances(seal_leak=0.5))
        litres += (s.inlet_lpm - s.flow_lpm - s.leak_lpm) / 60 * 0.1
    assert process.state.level_pct - start == pytest.approx(litres / TANK_LITRES * 100)


def test_faster_pump_raises_flow_pressure_current_and_temperature():
    slow = run(Process(random.Random(1)), 300, Commands(pump_rpm=2600))
    fast = run(Process(random.Random(1)), 300, Commands(pump_rpm=3300, valve_pct=60))
    assert fast.flow_lpm > slow.flow_lpm
    assert fast.line_kpa > slow.line_kpa
    assert fast.motor_a > slow.motor_a
    assert fast.motor_c > slow.motor_c


def test_stopped_pump_draws_no_current_and_moves_no_product(process):
    s = run(process, 60, Commands(pump_rpm=0, valve_pct=0))
    assert s.motor_a == 0
    assert s.flow_lpm == pytest.approx(0, abs=1)


def test_empty_tank_starves_the_pump(process):
    healthy = run(process, 30).line_kpa
    s = run(process, 600, Commands(valve_pct=0))
    assert s.level_pct == pytest.approx(0, abs=0.5)
    assert s.flow_lpm < 100
    assert s.line_kpa < healthy / 2


def test_isolated_line_bleeds_down(process):
    s = run(process, 90, Commands(0, 0, 0, isolated=True))
    assert s.line_kpa < 1
    assert s.valve_pct == 0


def test_valve_has_a_finite_stroke_time(process):
    s = run(process, 2, Commands(valve_pct=100))
    assert 60 <= s.valve_pct <= 63


def test_fully_stuck_valve_ignores_even_a_close_command(process):
    s = run(process, 30, Commands(0, 0, 0, isolated=True), Disturbances(valve_stiction=1))
    assert s.valve_pct == 50


def test_compressor_draws_down_the_separator():
    low = run(Process(random.Random(1)), 120, Commands(comp_pct=30)).sep_kpa
    high = run(Process(random.Random(1)), 120, Commands(comp_pct=80)).sep_kpa
    assert high < 350 < low
