"""The station: wires the PLC, alarm engine and historian together.

Every operator action goes through this class whatever protocol it arrived on,
so REST, MQTT and Modbus writes share the same checks and the same audit trail.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .alarms import AlarmEngine, AlarmEvent, AlarmState, Priority
from .alarms.defaults import default_alarms
from .config import Settings
from .historian import Historian
from .sim.faults import SPECS, ActiveFault, FaultManager, FaultType
from .sim.plc import PLC
from .tags import TagDatabase

log = logging.getLogger(__name__)

MAX_CATCH_UP_S = 2.0
PRUNE_EVERY_S = 3600.0


class Station:
    def __init__(self, settings: Settings, clock: Callable[[], float] = time.time) -> None:
        self.settings = settings
        self.clock = clock
        self.lock = threading.RLock()
        self.tags = TagDatabase()
        self.faults = FaultManager()
        self.plc = PLC(self.tags, self.faults, settings.seed)
        self.historian = Historian(settings.db_path, self.tags.definitions)
        self.alarms = AlarmEngine(default_alarms(), self._on_alarm_event)
        self.alarm_listeners: List[Callable[[AlarmEvent], None]] = []
        self.scans = 0
        self.dt = 1.0 / settings.scan_hz

    def _on_alarm_event(self, event: AlarmEvent) -> None:
        self.historian.log_alarm_event(event)
        for listener in self.alarm_listeners:
            listener(event)

    # -- scan loop ------------------------------------------------------------

    def step(self, now: float) -> None:
        with self.lock:
            self.plc.scan(self.dt, now)
            self.alarms.evaluate(self.tags, now)
            self.historian.record(self.tags.snapshot(), now)
            self.scans += 1

    def backfill(self) -> int:
        """Simulate recent history so trends are not empty on first start.

        Skipped when the database already holds samples: invented data must never
        be mixed into a recorded history.
        """
        if self.settings.backfill_s <= 0 or self.historian.last_sample_ts() is not None:
            return 0
        now = self.clock()
        steps = int(self.settings.backfill_s / self.dt)
        for index in range(steps, 0, -1):
            self.step(now - index * self.dt)
        return steps

    async def run(self) -> None:
        """Scan at a fixed rate until cancelled, catching up after short stalls."""
        due = self.clock()
        next_prune = due
        while True:
            now = self.clock()
            if not -MAX_CATCH_UP_S <= now - due <= MAX_CATCH_UP_S:
                log.warning("scan loop was %.1f s off schedule, resynchronising", now - due)
                due = now
            while due <= now:
                try:
                    self.step(due)
                except Exception:
                    log.exception("scan failed")
                due += self.dt
            if now >= next_prune:
                self.historian.prune(now - self.settings.retention_days * 86400)
                next_prune = now + PRUNE_EVERY_S
            await asyncio.sleep(max(due - self.clock(), 0.001))

    def close(self) -> None:
        self.historian.close()

    # -- operator actions -----------------------------------------------------

    def _audit(self, operator: str, source: str, action: str, target: str, **detail: Any) -> None:
        self.historian.log_audit(self.clock(), operator, source, action, target, **detail)

    def write_tag(
        self, name: str, value: float, operator: str, source: str = "rest", note: str = ""
    ) -> float:
        with self.lock:
            previous = self.plc.write(name, value)
            self._audit(
                operator,
                source,
                "write",
                name,
                old_value=f"{previous:g}",
                new_value=f"{value:g}",
                note=note,
            )
            return previous

    def trip_esd(self, operator: str, source: str = "rest", note: str = "") -> bool:
        with self.lock:
            tripped = self.plc.trip(f"manual trip by {operator}", self.clock())
            if tripped:
                self._audit(operator, source, "esd_trip", "ESD_INTERLOCK", note=note)
            return tripped

    def reset_esd(self, operator: str, source: str = "rest", note: str = "") -> None:
        with self.lock:
            cause = self.plc.interlock.cause
            self.plc.reset()
            self._audit(operator, source, "esd_reset", "ESD_INTERLOCK", old_value=cause, note=note)

    def acknowledge(
        self, alarm_id: str, operator: str, note: str = "", source: str = "rest"
    ) -> AlarmState:
        with self.lock:
            state = self.alarms.acknowledge(alarm_id, operator, self.clock(), note)
            self._audit(operator, source, "alarm_ack", alarm_id, note=note)
            return state

    def acknowledge_all(self, operator: str, note: str = "", source: str = "rest") -> List[str]:
        with self.lock:
            ids = self.alarms.acknowledge_all(operator, self.clock(), note)
            for alarm_id in ids:
                self._audit(operator, source, "alarm_ack", alarm_id, note=note)
            return ids

    def shelve(
        self, alarm_id: str, duration_s: float, operator: str, reason: str, source: str = "rest"
    ) -> None:
        with self.lock:
            self.alarms.shelve(alarm_id, duration_s, operator, reason, self.clock())
            self._audit(
                operator,
                source,
                "alarm_shelve",
                alarm_id,
                new_value=f"{duration_s:g} s",
                note=reason,
            )

    def unshelve(self, alarm_id: str, operator: str, source: str = "rest") -> None:
        with self.lock:
            self.alarms.unshelve(alarm_id, operator, self.clock())
            self._audit(operator, source, "alarm_unshelve", alarm_id)

    def configure_alarm(
        self, alarm_id: str, operator: str, note: str = "", source: str = "rest", **changes: Any
    ) -> None:
        def text(value: object) -> str:
            return value.value if isinstance(value, Priority) else str(value)

        with self.lock:
            applied = self.alarms.configure(alarm_id, **changes)
            for field, (old, new) in applied.items():
                self._audit(
                    operator,
                    source,
                    "alarm_config",
                    f"{alarm_id}:{field}",
                    old_value=text(old),
                    new_value=text(new),
                    note=note,
                )

    def inject_fault(
        self,
        fault: FaultType,
        severity: float,
        operator: str,
        target: Optional[str] = None,
        duration_s: Optional[float] = None,
        source: str = "rest",
    ) -> ActiveFault:
        with self.lock:
            active = self.faults.inject(fault, severity, self.clock(), target, duration_s)
            self._audit(
                operator,
                source,
                "fault_inject",
                fault.value if active.target is None else f"{fault.value}:{active.target}",
                new_value=f"{severity:g}",
            )
            return active

    def clear_fault(self, fault: FaultType, operator: str, source: str = "rest") -> bool:
        with self.lock:
            cleared = self.faults.clear(fault)
            if cleared:
                self._audit(operator, source, "fault_clear", fault.value)
            return cleared

    def clear_all_faults(self, operator: str, source: str = "rest") -> List[FaultType]:
        with self.lock:
            cleared = self.faults.clear_all()
            for fault in cleared:
                self._audit(operator, source, "fault_clear", fault.value)
            return cleared

    # -- views ----------------------------------------------------------------

    def tag_values(self) -> Dict[str, Dict[str, Any]]:
        with self.lock:
            return {
                name: {"value": round(s.value, 3), "quality": s.quality.value, "ts": s.ts}
                for name, s in self.tags.snapshot().items()
            }

    def alarm_view(self, alarm_id: str) -> Dict[str, Any]:
        with self.lock:
            config, status = self.alarms.config(alarm_id), self.alarms.status(alarm_id)
            return {
                "id": config.id,
                "tag": config.tag,
                "kind": config.kind.value,
                "priority": config.priority.value,
                "message": config.message,
                "response": config.response,
                "setpoint": config.setpoint,
                "deadband": config.deadband,
                "on_delay": config.on_delay,
                "enabled": config.enabled,
                "unit": self.tags.definition(config.tag).unit,
                "state": status.state.value,
                "value": round(status.value, 3),
                "suppressed": status.suppressed,
                "active_since": status.active_since,
                "cleared_at": status.cleared_at,
                "acked_at": status.acked_at,
                "acked_by": status.acked_by,
                "ack_note": status.ack_note,
                "shelved_until": status.shelved_until,
                "shelved_by": status.shelved_by,
                "shelve_reason": status.shelve_reason,
            }

    def alarm_list(self, annunciated_only: bool = False) -> List[Dict[str, Any]]:
        """Annunciated alarms first, in display order, then the rest."""
        with self.lock:
            active = self.alarms.annunciated()
            rest = [] if annunciated_only else [c.id for c in self.alarms.configs]
            return [self.alarm_view(key) for key in dict.fromkeys(active + rest)]

    def loop_views(self) -> List[Dict[str, Any]]:
        with self.lock:
            return [
                {
                    "name": loop.name,
                    "description": loop.description,
                    "pv_tag": loop.pv_tag,
                    "sp_tag": loop.sp_tag,
                    "op_tag": loop.op_tag,
                    "mode_tag": loop.mode_tag,
                }
                for loop in self.plc.loops
            ]

    def esd_view(self) -> Dict[str, Any]:
        with self.lock:
            interlock = self.plc.interlock
            return {
                "tripped": interlock.tripped,
                "cause": interlock.cause,
                "since": interlock.since,
                "reset_blockers": self.plc.reset_blockers() if interlock.tripped else [],
            }

    def fault_views(self) -> List[Dict[str, Any]]:
        with self.lock:
            views = []
            for fault, spec in SPECS.items():
                active = self.faults.get(fault)
                views.append(
                    {
                        "type": fault.value,
                        "label": spec.label,
                        "description": spec.description,
                        "active": active is not None,
                        "severity": active.severity if active else None,
                        "target": active.target if active else None,
                        "injected_at": active.injected_at if active else None,
                        "expires_at": active.expires_at if active else None,
                        "intensity": round(self.faults.intensity(fault), 3),
                    }
                )
            return views
