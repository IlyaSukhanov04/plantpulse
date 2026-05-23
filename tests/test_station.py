import asyncio
import time

import pytest

from plantpulse.config import Settings
from plantpulse.sim.faults import FaultType
from plantpulse.sim.plc import WriteRejected
from plantpulse.station import Station

from .conftest import Clock, advance


def test_surge_runs_from_fault_to_acknowledged_alarm(station):
    """Fault -> physics -> alarm -> operator -> audit, end to end."""
    station.inject_fault(FaultType.PRESSURE_SURGE, 0.85, "OP1")
    advance(station, 15)
    alarm = station.alarm_list(annunciated_only=True)[0]
    assert alarm["id"] == "LINE_PRESSURE_KPA.HIHI"
    assert alarm["state"] == "UNACK_ACTIVE"

    station.acknowledge(alarm["id"], "OP1", "called the receiving station")
    station.clear_fault(FaultType.PRESSURE_SURGE, "OP1")
    advance(station, 60)
    assert station.alarm_view(alarm["id"])["state"] == "NORMAL"

    actions = [row["action"] for row in reversed(station.historian.audit_log())]
    assert actions == ["fault_inject", "alarm_ack", "fault_clear"]
    events = [e for e in station.historian.alarm_events() if e["alarm_id"] == alarm["id"]]
    assert [e["event"] for e in reversed(events)] == ["ACTIVE", "ACK", "CLEARED"]


def test_esd_does_not_flood_the_alarm_list(station):
    station.trip_esd("OP1", note="drill")
    advance(station, 60)
    assert [a["id"] for a in station.alarm_list(annunciated_only=True)] == ["ESD_INTERLOCK.STATE"]
    assert station.alarm_view("FLOW_RATE_LPM.LO")["suppressed"]


def test_restart_after_an_esd_is_quiet(station):
    advance(station, 60)
    station.trip_esd("OP1")
    advance(station, 60)
    station.acknowledge_all("OP1")
    station.reset_esd("OP1")
    advance(station, 120)
    assert station.alarm_list(annunciated_only=True) == []
    assert station.tags.value("LINE_PRESSURE_KPA") == pytest.approx(620, abs=25)


def test_writes_are_audited_and_rejected_writes_are_not(station):
    station.write_tag("LINE_PRESSURE_SP", 650, "OP2", note="ramping up")
    with pytest.raises(WriteRejected):
        station.write_tag("LINE_PRESSURE_SP", 9999, "OP2")
    (row,) = station.historian.audit_log()
    assert (row["operator"], row["source"], row["target"]) == ("OP2", "rest", "LINE_PRESSURE_SP")
    assert (row["old_value"], row["new_value"], row["note"]) == ("620", "650", "ramping up")


def test_backfill_fills_a_new_database_once(tmp_path):
    settings = Settings(db_path=str(tmp_path / "h.db"), seed=1, backfill_s=30)
    station = Station(settings, clock=Clock())
    assert station.backfill() == 300
    newest = station.historian.last_sample_ts()
    assert station.clock.now - 30 <= newest < station.clock.now
    assert station.backfill() == 0
    station.close()


def test_run_scans_in_real_time(settings):
    station = Station(settings)

    async def main():
        task = asyncio.create_task(station.run())
        started = time.monotonic()
        await asyncio.sleep(0.55)
        elapsed = time.monotonic() - started
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return elapsed

    elapsed = asyncio.run(main())
    assert station.scans == pytest.approx(elapsed * settings.scan_hz, abs=2)
    station.close()


def test_settings_from_env():
    env = {
        "PLANTPULSE_DB_PATH": "x.db",
        "PLANTPULSE_SEED": "7",
        "PLANTPULSE_STREAM_HZ": "4",
        "PLANTPULSE_MODBUS_PORT": "5020",
        "PLANTPULSE_MQTT_HOST": "",
        "UNRELATED": "1",
    }
    settings = Settings.from_env(env)
    assert (settings.db_path, settings.seed, settings.stream_hz) == ("x.db", 7, 4.0)
    assert (settings.modbus_port, settings.mqtt_host) == (5020, None)


@pytest.mark.parametrize("env", [{"PLANTPULSE_SEED": "abc"}, {"PLANTPULSE_SCAN_HZ": "0"}])
def test_bad_settings(env):
    with pytest.raises(ValueError):
        Settings.from_env(env)
