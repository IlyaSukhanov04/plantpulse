import csv
import io

import pytest

from .conftest import advance

OP = {"operator": "OP1"}


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["scans"] == 10


# -- tags ---------------------------------------------------------------------


def test_list_and_read_tags(client):
    tags = {t["name"]: t for t in client.get("/api/tags").json()}
    assert tags["TANK_01_LEVEL"]["quality"] == "GOOD"
    assert tags["LINE_PRESSURE_SP"]["writable"]
    one = client.get("/api/tags/TANK_01_LEVEL").json()
    assert one == tags["TANK_01_LEVEL"]


def test_write_is_visible_at_once_and_audited(client):
    response = client.post(
        "/api/tags/LINE_PRESSURE_SP/write", json={**OP, "value": 640, "note": "test"}
    )
    assert response.json() == {"name": "LINE_PRESSURE_SP", "previous": 620, "value": 640}
    assert client.get("/api/tags/LINE_PRESSURE_SP").json()["value"] == 640
    (row,) = client.get("/api/historian/audit").json()
    assert row["note"] == "test"


@pytest.mark.parametrize(
    "path, body, status",
    [
        ("/api/tags/NOPE/write", {**OP, "value": 1}, 404),
        ("/api/tags/TANK_01_LEVEL/write", {**OP, "value": 1}, 409),
        ("/api/tags/PUMP_A_RPM_CMD/write", {**OP, "value": 1000}, 409),
        ("/api/tags/LINE_PRESSURE_SP/write", {"value": 640}, 422),
        ("/api/tags/LINE_PRESSURE_SP/write", {"operator": "  ", "value": 640}, 422),
        ("/api/tags/LINE_PRESSURE_SP/write", {**OP, "value": "high"}, 422),
    ],
)
def test_bad_writes(client, path, body, status):
    response = client.post(path, json=body)
    assert response.status_code == status
    assert response.json()["detail"]
    assert client.get("/api/historian/audit").json() == []


def test_loops_reference_real_tags(client):
    names = {t["name"] for t in client.get("/api/tags").json()}
    loops = client.get("/api/loops").json()
    assert [loop["name"] for loop in loops] == ["LIC-101", "PIC-201", "PIC-301"]
    for loop in loops:
        assert {loop["pv_tag"], loop["sp_tag"], loop["op_tag"], loop["mode_tag"]} <= names


def test_esd_trip_and_reset(client):
    assert client.post("/api/esd/reset", json=OP).status_code == 409
    body = client.post("/api/esd/trip", json=OP).json()
    assert body["tripped"] and body["cause"] == "manual trip by OP1"
    advance(client.station, 30)
    assert client.get("/api/tags/ESD_INTERLOCK").json()["value"] == 1
    assert not client.post("/api/esd/reset", json=OP).json()["tripped"]


# -- alarms -------------------------------------------------------------------


@pytest.fixture
def surging(client):
    client.post("/api/faults/pressure_surge", json={**OP, "severity": 0.85})
    advance(client.station, 15)
    return client


HIHI = "LINE_PRESSURE_KPA.HIHI"


def test_alarm_acknowledge(surging):
    active = surging.get("/api/alarms", params={"active": True}).json()
    assert active[0]["id"] == HIHI
    body = surging.post(f"/api/alarms/{HIHI}/ack", json={**OP, "note": "seen"}).json()
    assert (body["state"], body["acked_by"], body["ack_note"]) == ("ACK_ACTIVE", "OP1", "seen")
    assert surging.post(f"/api/alarms/{HIHI}/ack", json=OP).status_code == 409
    assert surging.get("/api/alarms/events").json()[0]["event"] == "ACK"


def test_acknowledge_all(surging):
    acknowledged = surging.post("/api/alarms/ack-all", json=OP).json()["acknowledged"]
    assert HIHI in acknowledged and "LINE_PRESSURE_KPA.HI" in acknowledged
    states = {a["state"] for a in surging.get("/api/alarms?active=true").json()}
    assert states == {"ACK_ACTIVE"}


def test_shelve_and_unshelve(surging):
    url = f"/api/alarms/{HIHI}"
    assert surging.post(f"{url}/shelve", json={**OP, "duration_s": 600}).status_code == 422
    body = surging.post(f"{url}/shelve", json={**OP, "duration_s": 600, "note": "test"}).json()
    assert body["shelve_reason"] == "test"
    assert HIHI not in [a["id"] for a in surging.get("/api/alarms?active=true").json()]
    surging.post(f"{url}/unshelve", json=OP)
    advance(surging.station, 1)
    assert HIHI in [a["id"] for a in surging.get("/api/alarms?active=true").json()]


def test_alarm_configuration(client):
    url = f"/api/alarms/{HIHI}/config"
    body = client.patch(url, json={**OP, "setpoint": 860, "on_delay": 2}).json()
    assert (body["setpoint"], body["on_delay"], body["deadband"]) == (860, 2, 15)
    assert client.patch(url, json={**OP, "setpoint": 700}).status_code == 409
    targets = [row["target"] for row in client.get("/api/historian/audit").json()]
    assert sorted(targets) == [f"{HIHI}:on_delay", f"{HIHI}:setpoint"]


def test_unknown_alarm(client):
    assert client.post("/api/alarms/NOPE/ack", json=OP).status_code == 404


# -- faults -------------------------------------------------------------------


def test_fault_lifecycle(client):
    body = {**OP, "severity": 0.5, "target": "MOTOR_TEMP_C", "duration_s": 60}
    faults = client.post("/api/faults/sensor_drift", json=body).json()
    drift = next(f for f in faults if f["type"] == "sensor_drift")
    assert drift["active"] and drift["target"] == "MOTOR_TEMP_C"
    client.post("/api/faults/seal_leak", json=OP)
    faults = client.delete("/api/faults/seal_leak", params=OP).json()
    assert [f["type"] for f in faults if f["active"]] == ["sensor_drift"]
    faults = client.delete("/api/faults", params=OP).json()
    assert not any(f["active"] for f in faults)


@pytest.mark.parametrize(
    "fault, body",
    [
        ("gremlins", OP),
        ("seal_leak", {**OP, "severity": 2}),
        ("sensor_drift", {**OP, "target": "ESD_INTERLOCK"}),
    ],
)
def test_bad_faults(client, fault, body):
    assert client.post(f"/api/faults/{fault}", json=body).status_code == 422


# -- historian ----------------------------------------------------------------


def test_trend(client):
    advance(client.station, 30)
    body = client.get(
        "/api/historian/trend",
        params={"tag": ["TANK_01_LEVEL", "LINE_PRESSURE_KPA"], "window": "1m"},
    ).json()
    assert body["resolution"] == "1s"
    level = body["series"]["TANK_01_LEVEL"]
    assert 30 <= len(level) <= 33
    assert all(p["min"] <= p["avg"] <= p["max"] for p in level)


@pytest.mark.parametrize("window", ["1m", "5m", "15m", "1h"])
def test_trend_windows(client, window):
    params = {"tag": "TANK_01_LEVEL", "window": window, "resolution": "1m"}
    body = client.get("/api/historian/trend", params=params).json()
    assert body["bucket_s"] == 60
    assert body["series"]["TANK_01_LEVEL"]


def test_trend_errors(client):
    assert client.get("/api/historian/trend?tag=NOPE").status_code == 404
    assert client.get("/api/historian/trend?tag=TANK_01_LEVEL&window=3d").status_code == 422


def test_csv_export(client):
    response = client.get("/api/historian/export?tag=TANK_01_LEVEL&window=5m")
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="plantpulse-5m.csv"' in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows and {r["tag"] for r in rows} == {"TANK_01_LEVEL"}
    assert rows[0]["quality"] == "GOOD"
    assert float(rows[0]["value"]) == pytest.approx(55, abs=1)


def test_json_export_defaults_to_all_tags(client):
    rows = client.get("/api/historian/export?format=json").json()
    assert len({r["tag"] for r in rows}) == len(client.get("/api/tags").json())
    empty = client.get("/api/historian/export?format=csv&tag=NOPE")
    assert empty.status_code == 404


def test_historian_stats(client):
    advance(client.station, 60)
    assert client.get("/api/historian/stats").json()["compression_ratio"] > 3


# -- live stream --------------------------------------------------------------


def test_stream_sends_state_and_resends_alarms_only_on_change(client):
    client.station.settings.stream_hz = 50
    with client.websocket_connect("/ws/tags") as socket:
        first = socket.receive_json()
        assert first["tags"]["TANK_01_LEVEL"]["q"] == "GOOD"
        assert len(first["alarms"]) == len(client.station.alarms.configs)
        assert not first["esd"]["tripped"]
        assert "alarms" not in socket.receive_json()

        client.post("/api/esd/trip", json=OP)
        advance(client.station, 1)
        for _ in range(50):
            message = socket.receive_json()
            if "alarms" in message:
                break
        assert message["alarms"][0]["id"] == "ESD_INTERLOCK.STATE"
        assert message["esd"]["tripped"]
