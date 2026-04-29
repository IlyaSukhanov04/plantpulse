"""Each fault has to show up in the tags an operator would look at."""

import pytest

from plantpulse.sim.faults import FaultManager, FaultType


@pytest.fixture
def settled(rig):
    rig.run(60)
    return rig


def test_seal_leak_heats_the_motor_until_it_trips(settled):
    before = {tag: settled[tag] for tag in ("PUMP_A_RPM", "PUMP_A_CURRENT", "MOTOR_TEMP_C")}
    settled.faults.inject(FaultType.SEAL_LEAK, 1.0, settled.now)
    settled.run(60)
    for tag, value in before.items():
        assert settled[tag] > value, tag
    settled.run(240)
    assert settled.plc.interlock.cause == "MOTOR_TEMP_C >= 105"


def test_cavitation_collapses_head_with_the_pump_flat_out(settled):
    settled.faults.inject(FaultType.PUMP_CAVITATION, 1.0, settled.now)
    settled.run(60)
    assert settled["PUMP_A_RPM"] > 3500
    pressures = []
    for _ in range(300):
        settled.run(0.1)
        pressures.append(settled["LINE_PRESSURE_KPA"])
    assert sum(pressures) / len(pressures) < 540


def test_level_drift_fools_the_controller(settled):
    settled.faults.inject(FaultType.SENSOR_DRIFT, 1.0, settled.now, target="TANK_01_LEVEL")
    settled.run(500)
    # The display looks fine while the tank itself has drained by the drift.
    assert settled["TANK_01_LEVEL"] == pytest.approx(55, abs=3)
    assert settled.plc.process.state.level_pct < 33


def test_stuck_valve_stops_following_its_command(settled):
    settled.faults.inject(FaultType.VALVE_STUCK, 1.0, settled.now)
    settled.run(1)
    held = settled["VALVE_INLET_POS"]
    settled.plc.write("LIC_101_MODE", 0)
    settled.plc.write("VALVE_INLET_CMD", 90)
    settled.run(30)
    assert settled["VALVE_INLET_POS"] == pytest.approx(held, abs=0.5)
    settled.faults.clear(FaultType.VALVE_STUCK)
    settled.run(30)
    assert settled["VALVE_INLET_POS"] == pytest.approx(90, abs=0.5)


@pytest.mark.parametrize("severity, trips", [(0.85, False), (1.0, True)])
def test_surge_reaches_hihi_and_trips_only_at_full_severity(settled, severity, trips):
    settled.faults.inject(FaultType.PRESSURE_SURGE, severity, settled.now)
    peak = 0.0
    for _ in range(200):
        settled.run(0.1)
        peak = max(peak, settled["LINE_PRESSURE_KPA"])
    assert peak > 850
    assert settled.plc.interlock.tripped is trips


def test_faults_ramp_in_and_out():
    faults = FaultManager()
    faults.inject(FaultType.PRESSURE_SURGE, 0.5, now=0)
    faults.step(1.0, now=1)
    assert faults.intensity(FaultType.PRESSURE_SURGE) == pytest.approx(0.2)
    for second in range(2, 10):
        faults.step(1.0, second)
    assert faults.intensity(FaultType.PRESSURE_SURGE) == 0.5
    assert faults.clear(FaultType.PRESSURE_SURGE)
    faults.step(1.0, now=10)
    assert faults.intensity(FaultType.PRESSURE_SURGE) == pytest.approx(0.3)


def test_timed_fault_clears_itself():
    faults = FaultManager()
    faults.inject(FaultType.SEAL_LEAK, 1.0, now=0, duration_s=10)
    faults.step(1, now=9)
    assert faults.get(FaultType.SEAL_LEAK)
    faults.step(1, now=10)
    assert faults.get(FaultType.SEAL_LEAK) is None


def test_drift_only_affects_its_target_and_clears_at_once():
    faults = FaultManager()
    faults.inject(FaultType.SENSOR_DRIFT, 1.0, now=0, target="MOTOR_TEMP_C")
    faults.step(90, now=90)
    assert faults.drift_fraction("MOTOR_TEMP_C") == pytest.approx(0.25)
    assert faults.drift_fraction("TANK_01_LEVEL") == 0
    faults.clear(FaultType.SENSOR_DRIFT)
    assert faults.drift_fraction("MOTOR_TEMP_C") == 0


@pytest.mark.parametrize(
    "fault, kwargs",
    [
        (FaultType.SEAL_LEAK, {"severity": 0}),
        (FaultType.SEAL_LEAK, {"severity": 1.1}),
        (FaultType.SEAL_LEAK, {"severity": 1, "target": "TANK_01_LEVEL"}),
        (FaultType.SEAL_LEAK, {"severity": 1, "duration_s": 0}),
        (FaultType.SENSOR_DRIFT, {"severity": 1, "target": "ESD_INTERLOCK"}),
    ],
)
def test_invalid_injections(fault, kwargs):
    with pytest.raises(ValueError):
        FaultManager().inject(fault, now=0, **kwargs)


def test_clear_all():
    faults = FaultManager()
    faults.inject(FaultType.SEAL_LEAK, 1, now=0)
    faults.inject(FaultType.VALVE_STUCK, 1, now=0)
    assert set(faults.clear_all()) == {FaultType.SEAL_LEAK, FaultType.VALVE_STUCK}
    assert faults.clear_all() == []
