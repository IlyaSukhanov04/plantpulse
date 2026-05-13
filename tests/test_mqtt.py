import json

import pytest

from plantpulse.bridges.mqtt import MqttBridge

from .conftest import advance

ROOT = "plantpulse/station-01"


class FakeClient:
    def __init__(self):
        self.sent = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, payload, retain))

    def take(self):
        sent, self.sent = self.sent, []
        return sent


@pytest.fixture
def broker():
    return FakeClient()


@pytest.fixture
def bridge(station, broker):
    return MqttBridge(station, broker)


def test_publishes_every_tag_once_then_only_changes(station, broker, bridge):
    assert bridge.publish_changes() == len(station.tags.definitions)
    messages = {topic: (json.loads(payload), retain) for topic, payload, retain in broker.take()}
    body, retained = messages[f"{ROOT}/tags/TANK_01_LEVEL"]
    assert body["quality"] == "GOOD" and body["value"] == pytest.approx(55, abs=1)
    assert retained

    assert bridge.publish_changes() == 0
    station.write_tag("LINE_PRESSURE_SP", 700, "OP1")
    bridge.publish_changes()
    assert f"{ROOT}/tags/LINE_PRESSURE_SP" in [topic for topic, _, _ in broker.take()]


def test_reconnect_republishes_tags_that_did_not_change(station, broker, bridge):
    bridge.publish_changes()
    broker.take()
    bridge.republish_all()
    assert bridge.publish_changes() == len(station.tags.definitions)


def test_command_writes_the_tag_and_is_audited_as_mqtt(station, broker, bridge):
    payload = json.dumps({"value": 600, "operator": "scada-2"}).encode()
    assert bridge.handle_command(f"{ROOT}/cmd/LINE_PRESSURE_SP", payload)
    assert station.tags.value("LINE_PRESSURE_SP") == 600
    (row,) = station.historian.audit_log()
    assert (row["operator"], row["source"]) == ("scada-2", "mqtt")
    topic, result, _ = broker.take()[-1]
    assert topic == f"{ROOT}/cmd/LINE_PRESSURE_SP/result"
    assert json.loads(result) == {"ok": True}


@pytest.mark.parametrize(
    "tag, payload, error",
    [
        ("LINE_PRESSURE_SP", b"600", "payload must be JSON"),
        ("LINE_PRESSURE_SP", b"not json", "payload must be JSON"),
        ("LINE_PRESSURE_SP", b"\xff\xfe\x00", "payload must be JSON"),
        ("LINE_PRESSURE_SP", b'{"value": 600}', "payload must be JSON"),
        ("LINE_PRESSURE_SP", b'{"value": 600, "operator": " "}', "payload must be JSON"),
        ("LINE_PRESSURE_SP", b'{"value": 9999, "operator": "x"}', "outside the range"),
        ("TANK_01_LEVEL", b'{"value": 1, "operator": "x"}', "read-only"),
        ("NOPE", b'{"value": 1, "operator": "x"}', "unknown tag"),
    ],
)
def test_bad_commands_are_reported_and_change_nothing(station, broker, bridge, tag, payload, error):
    assert not bridge.handle_command(f"{ROOT}/cmd/{tag}", payload)
    result = json.loads(broker.take()[-1][1])
    assert not result["ok"] and error in result["error"]
    assert station.historian.audit_log() == []


def test_other_topics_are_ignored(broker, bridge):
    assert not bridge.handle_command(f"{ROOT}/cmd/LINE_PRESSURE_SP/result", b"{}")
    assert not bridge.handle_command("other/cmd/LINE_PRESSURE_SP", b"{}")
    assert broker.take() == []


def test_alarm_events_are_published(station, broker, bridge):
    station.trip_esd("OP1")
    advance(station, 0.5)
    events = [json.loads(p) for topic, p, _ in broker.take() if topic == f"{ROOT}/alarms"]
    assert events[0]["alarm"] == "ESD_INTERLOCK.STATE"
    assert events[0]["event"] == "ACTIVE"
