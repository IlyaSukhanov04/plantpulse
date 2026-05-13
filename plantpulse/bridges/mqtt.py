"""MQTT bridge: publishes tags and alarm events, accepts tag writes.

Topics, with ``<site>`` from the settings:

    plantpulse/<site>/status        "online" / "offline" (retained, last will)
    plantpulse/<site>/tags/<TAG>    {"value", "quality", "ts"} (retained)
    plantpulse/<site>/alarms        one JSON object per alarm event
    plantpulse/<site>/cmd/<TAG>     subscribe: {"value", "operator", "note"?}
    plantpulse/<site>/cmd/<TAG>/result   {"ok", "error"?}

The bridge only needs an object with ``publish``, so it is testable without a
broker. ``MqttBridge.connect`` builds one on top of paho-mqtt.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional, Protocol

from ..alarms import AlarmEvent
from ..config import Settings
from ..sim.plc import WriteRejected
from ..station import Station
from ..tags import Quality, TagValue, UnknownTag

log = logging.getLogger(__name__)

PUBLISH_INTERVAL_S = 0.5


class Publisher(Protocol):
    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> Any: ...


class MqttBridge:
    def __init__(self, station: Station, client: Publisher, site: str = "station-01") -> None:
        self.station = station
        self.client = client
        self.root = f"plantpulse/{site}"
        self._published: Dict[str, TagValue] = {}
        station.alarm_listeners.append(self._on_alarm)

    @classmethod
    def connect(cls, station: Station, settings: Settings) -> MqttBridge:
        try:
            import paho.mqtt.client as paho
        except ImportError as exc:
            raise RuntimeError("MQTT needs the extra: pip install 'plantpulse[mqtt]'") from exc

        client = paho.Client(paho.CallbackAPIVersion.VERSION2)
        bridge = cls(station, client, settings.mqtt_site)
        if settings.mqtt_username:
            client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        client.will_set(f"{bridge.root}/status", "offline", qos=1, retain=True)

        def on_connect(_client, _userdata, _flags, reason_code, _properties) -> None:
            if reason_code.is_failure:
                log.error("MQTT connection refused: %s", reason_code)
                return
            log.info("MQTT connected to %s:%s", settings.mqtt_host, settings.mqtt_port)
            client.subscribe(f"{bridge.root}/cmd/+", qos=1)
            client.publish(f"{bridge.root}/status", "online", qos=1, retain=True)
            bridge.republish_all()

        def on_subscribe(_client, _userdata, _mid, reason_codes, _properties) -> None:
            if any(code.is_failure for code in reason_codes):
                log.error("broker refused the command subscription; check its ACL")

        def on_message(_client, _userdata, message) -> None:
            # A retained command would be replayed on every reconnect.
            if message.retain:
                log.warning("ignoring retained command on %s", message.topic)
                return
            bridge.handle_command(message.topic, message.payload)

        client.on_connect = on_connect
        client.on_subscribe = on_subscribe
        client.on_message = on_message
        client.connect_async(settings.mqtt_host, settings.mqtt_port)
        client.loop_start()
        return bridge

    def close(self) -> None:
        self.client.publish(f"{self.root}/status", "offline", qos=1, retain=True)
        for method in ("disconnect", "loop_stop"):
            if hasattr(self.client, method):
                getattr(self.client, method)()

    # -- outbound -------------------------------------------------------------

    async def run(self) -> None:
        while True:
            self.publish_changes()
            await asyncio.sleep(PUBLISH_INTERVAL_S)

    def republish_all(self) -> None:
        """Send every tag again on the next pass.

        Needed after each connect: messages published while the link was down
        are lost, and a tag that never changes would not be sent a second time.
        """
        self._published = {}

    def publish_changes(self) -> int:
        """Report by exception: only tags that moved past their deadband."""
        count = 0
        for name, sample in self.station.tags.snapshot().items():
            if sample.quality is Quality.BAD:
                continue
            last = self._published.get(name)
            deadband = self.station.tags.definition(name).deadband
            if (
                last is not None
                and last.quality is sample.quality
                and (abs(sample.value - last.value) < deadband or sample.value == last.value)
            ):
                continue
            self._published[name] = sample
            payload = {
                "value": round(sample.value, 3),
                "quality": sample.quality.value,
                "ts": round(sample.ts, 3),
            }
            self.client.publish(f"{self.root}/tags/{name}", json.dumps(payload), retain=True)
            count += 1
        return count

    def _on_alarm(self, event: AlarmEvent) -> None:
        payload = {
            "ts": round(event.ts, 3),
            "alarm": event.alarm_id,
            "event": event.event,
            "state": event.state.value,
            "priority": event.priority.value,
            "value": round(event.value, 3),
            "operator": event.operator,
        }
        self.client.publish(f"{self.root}/alarms", json.dumps(payload), qos=1)

    # -- inbound --------------------------------------------------------------

    def handle_command(self, topic: str, payload: bytes) -> bool:
        """Apply a write from the broker. Runs on the MQTT client's thread."""
        prefix = f"{self.root}/cmd/"
        name = topic[len(prefix) :]
        if not topic.startswith(prefix) or "/" in name:
            return False
        error: Optional[str] = None
        try:
            body = json.loads(payload)
            value, operator = float(body["value"]), str(body["operator"]).strip()
            if not operator:
                raise ValueError("operator is empty")
            self.station.write_tag(name, value, operator, "mqtt", str(body.get("note", "")))
        except (WriteRejected, UnknownTag) as exc:
            error = str(exc)
        except (ValueError, KeyError, TypeError, AttributeError):
            error = 'payload must be JSON with a numeric "value" and an "operator"'
        result = {"ok": error is None}
        if error is not None:
            result["error"] = error
            log.warning("rejected MQTT write to %s: %s", name, error)
        self.client.publish(f"{topic}/result", json.dumps(result), qos=1)
        return error is None
