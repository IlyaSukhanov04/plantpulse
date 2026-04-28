import math

import pytest

from plantpulse.sim.faults import FaultType
from plantpulse.sim.plc import WriteRejected
from plantpulse.tags import UnknownTag


def test_loops_hold_setpoint(rig):
    rig.run(300)
    assert rig["TANK_01_LEVEL"] == pytest.approx(55, abs=1.5)
    assert rig["LINE_PRESSURE_KPA"] == pytest.approx(620, abs=20)
    assert rig["SEP_PRESSURE_KPA"] == pytest.approx(350, abs=15)
    assert rig["ESD_INTERLOCK"] == 0


def test_same_seed_gives_the_same_run(rig):
    twin = type(rig)(seed=1)
    other = type(rig)(seed=2)
    for each in (rig, twin, other):
        each.run(20)
    assert rig.tags.snapshot() == twin.tags.snapshot()
    assert rig.tags.snapshot() != other.tags.snapshot()


def test_setpoint_change_moves_the_process(rig):
    assert rig.plc.write("LINE_PRESSURE_SP", 700) == 620
    rig.plc.write("TANK_01_LEVEL_SP", 65)
    rig.run(400)
    assert rig["LINE_PRESSURE_KPA"] == pytest.approx(700, abs=20)
    assert rig["TANK_01_LEVEL"] == pytest.approx(65, abs=2)


def test_manual_output_is_held_and_return_to_auto_is_bumpless(rig):
    rig.run(10)
    rig.plc.write("PIC_201_MODE", 0)
    rig.plc.write("PUMP_A_RPM_CMD", 2700)
    rig.run(30)
    assert rig["PUMP_A_RPM_CMD"] == 2700
    assert rig["PUMP_A_RPM"] == pytest.approx(2700, abs=15)
    rig.plc.write("PIC_201_MODE", 1)
    rig.run(0.1)
    assert rig["PUMP_A_RPM_CMD"] == pytest.approx(2700, abs=25)


@pytest.mark.parametrize(
    "tag, value, reason",
    [
        ("TANK_01_LEVEL", 50, "read-only"),
        ("ESD_INTERLOCK", 0, "read-only"),
        ("PUMP_A_RPM_CMD", 2000, "is in AUTO"),
        ("LINE_PRESSURE_SP", 5000, "outside the range"),
        ("LINE_PRESSURE_SP", math.nan, "outside the range"),
        ("LIC_101_MODE", 0.5, "must be 0"),
    ],
)
def test_rejected_writes(rig, tag, value, reason):
    before = rig.tags.snapshot()
    with pytest.raises(WriteRejected, match=reason):
        rig.plc.write(tag, value)
    assert rig.tags.snapshot() == before


def test_write_to_unknown_tag(rig):
    with pytest.raises(UnknownTag):
        rig.plc.write("NOPE", 1)


def test_high_pressure_trips_the_esd_and_shuts_the_station_down(rig):
    rig.run(5)
    rig.faults.inject(FaultType.PRESSURE_SURGE, 1.0, rig.now)
    rig.run(15)
    assert rig["ESD_INTERLOCK"] == 1
    assert rig.plc.interlock.cause == "LINE_PRESSURE_KPA >= 950"
    rig.run(60)
    assert rig["PUMP_A_RPM"] == 0
    assert rig["VALVE_INLET_POS"] == 0
    assert rig["COMP_K1_CMD"] == 0


def test_trip_delay_filters_a_single_spike(rig):
    rig.run(5)
    rig.plc.process.state.line_kpa = 960
    rig.run(0.2)
    assert not rig.plc.interlock.tripped


def test_esd_latches_until_reset_and_needs_healthy_conditions(rig):
    rig.run(5)
    rig.plc.process.state.motor_c = 115
    rig.run(10)
    assert rig.plc.interlock.tripped
    with pytest.raises(WriteRejected, match="MOTOR_TEMP_C must be below 90"):
        rig.plc.reset()
    rig.run(200)  # motor cools down, latch stays
    assert rig["MOTOR_TEMP_C"] < 90
    assert rig.plc.interlock.tripped
    rig.plc.reset()
    rig.run(200)
    assert not rig.plc.interlock.tripped
    assert rig["LINE_PRESSURE_KPA"] == pytest.approx(620, abs=25)


def test_reset_without_a_trip_is_refused(rig):
    with pytest.raises(WriteRejected, match="not tripped"):
        rig.plc.reset()


def test_outputs_cannot_be_forced_during_an_esd(rig):
    rig.plc.write("PIC_201_MODE", 0)
    assert rig.plc.trip("manual", 0)
    assert not rig.plc.trip("again", 1)
    with pytest.raises(WriteRejected, match="ESD is tripped"):
        rig.plc.write("PUMP_A_RPM_CMD", 3000)
