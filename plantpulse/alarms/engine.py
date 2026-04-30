"""Alarm state machine.

    NORMAL --active--> UNACK_ACTIVE --ack--> ACK_ACTIVE --clear--> NORMAL
                           |    ^
                         clear  active
                           v    |
                       UNACK_CLEARED --ack--> NORMAL

An alarm that clears before anyone acknowledged it stays on the list as
UNACK_CLEARED, so short excursions are never lost.
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, List, Optional

from ..tags import Quality, TagDatabase
from .model import AlarmConfig, AlarmEvent, AlarmKind, AlarmState, AlarmStatus, Priority

MAX_SHELVE_S = 8 * 3600.0  # one shift

_LIMIT_ORDER = (AlarmKind.LOLO, AlarmKind.LO, AlarmKind.HI, AlarmKind.HIHI)


class AlarmError(ValueError):
    """The requested alarm action is not valid in the current state."""


class UnknownAlarm(KeyError):
    def __str__(self) -> str:
        return f"unknown alarm: {self.args[0]}"


class AlarmEngine:
    def __init__(
        self,
        configs: Iterable[AlarmConfig],
        on_event: Optional[Callable[[AlarmEvent], None]] = None,
    ) -> None:
        self._configs: Dict[str, AlarmConfig] = {}
        for config in configs:
            if config.id in self._configs:
                raise ValueError(f"duplicate alarm: {config.id}")
            self._configs[config.id] = config
        self._status: Dict[str, AlarmStatus] = {key: AlarmStatus() for key in self._configs}
        self._on_event = on_event
        self.revision = 0  # bumped on every change clients should see

    # -- queries --------------------------------------------------------------

    @property
    def configs(self) -> List[AlarmConfig]:
        return list(self._configs.values())

    def config(self, alarm_id: str) -> AlarmConfig:
        try:
            return self._configs[alarm_id]
        except KeyError:
            raise UnknownAlarm(alarm_id) from None

    def status(self, alarm_id: str) -> AlarmStatus:
        self.config(alarm_id)
        return self._status[alarm_id]

    def annunciated(self) -> List[str]:
        """Alarms on the operator's list, unacknowledged first, then by priority and age."""
        ids = [key for key, s in self._status.items() if s.state is not AlarmState.NORMAL]
        return sorted(
            ids,
            key=lambda key: (
                self._status[key].state is AlarmState.ACK_ACTIVE,
                self._configs[key].priority.rank,
                -(self._status[key].active_since or 0.0),
            ),
        )

    # -- evaluation -----------------------------------------------------------

    def evaluate(self, tags: TagDatabase, now: float) -> None:
        for alarm_id, config in self._configs.items():
            self._evaluate_one(config, self._status[alarm_id], tags, now)

    def _evaluate_one(
        self, config: AlarmConfig, status: AlarmStatus, tags: TagDatabase, now: float
    ) -> None:
        if status.shelved_until is not None and now >= status.shelved_until:
            self._unshelve(config, status, now, operator=None, note="shelving time expired")

        sample = tags.read(config.tag)
        if sample.quality is Quality.BAD:
            return  # hold the last state; a dead signal is not a return to normal
        status.value = sample.value

        suppressed = config.suppress_when is not None and tags.value(config.suppress_when) > 0
        if suppressed != status.suppressed:
            status.suppressed = suppressed
            self.revision += 1

        exceeded = (
            config.enabled
            and not suppressed
            and config.in_alarm(sample.value, already_active=status.condition)
        )
        if not exceeded:
            status.pending_since = None
            status.condition = False
        elif not status.condition:
            if status.pending_since is None:
                status.pending_since = now
            if now - status.pending_since >= config.on_delay:
                status.condition = True

        if status.shelved:
            return
        if status.condition and status.state in (AlarmState.NORMAL, AlarmState.UNACK_CLEARED):
            self._activate(config, status, now)
        elif not status.condition and status.state is AlarmState.UNACK_ACTIVE:
            status.cleared_at = now
            self._transition(config, status, AlarmState.UNACK_CLEARED, "CLEARED", now)
        elif not status.condition and status.state is AlarmState.ACK_ACTIVE:
            status.cleared_at = now
            self._transition(config, status, AlarmState.NORMAL, "CLEARED", now)

    def _activate(self, config: AlarmConfig, status: AlarmStatus, now: float) -> None:
        status.active_since = now
        status.cleared_at = None
        status.acked_at = status.acked_by = status.ack_note = None
        self._transition(config, status, AlarmState.UNACK_ACTIVE, "ACTIVE", now)

    def _transition(
        self,
        config: AlarmConfig,
        status: AlarmStatus,
        state: AlarmState,
        event: str,
        now: float,
        operator: Optional[str] = None,
        note: Optional[str] = None,
    ) -> None:
        status.state = state
        self.revision += 1
        if self._on_event:
            self._on_event(
                AlarmEvent(
                    now, config.id, event, state, config.priority, status.value, operator, note
                )
            )

    # -- operator actions -----------------------------------------------------

    def acknowledge(self, alarm_id: str, operator: str, now: float, note: str = "") -> AlarmState:
        config, status = self.config(alarm_id), self.status(alarm_id)
        if status.state is AlarmState.UNACK_ACTIVE:
            target = AlarmState.ACK_ACTIVE
        elif status.state is AlarmState.UNACK_CLEARED:
            target = AlarmState.NORMAL
        else:
            raise AlarmError(f"{alarm_id} has nothing to acknowledge ({status.state.value})")
        status.acked_at = now
        status.acked_by = operator
        status.ack_note = note or None
        self._transition(config, status, target, "ACK", now, operator, note or None)
        return target

    def acknowledge_all(self, operator: str, now: float, note: str = "") -> List[str]:
        waiting = (AlarmState.UNACK_ACTIVE, AlarmState.UNACK_CLEARED)
        ids = [key for key in self.annunciated() if self._status[key].state in waiting]
        for alarm_id in ids:
            self.acknowledge(alarm_id, operator, now, note)
        return ids

    def shelve(
        self, alarm_id: str, duration_s: float, operator: str, reason: str, now: float
    ) -> None:
        """Take an alarm off the list for a limited time. A reason is mandatory."""
        config, status = self.config(alarm_id), self.status(alarm_id)
        if not 0 < duration_s <= MAX_SHELVE_S:
            raise AlarmError(f"shelve duration must be between 0 and {MAX_SHELVE_S:g} seconds")
        if not reason.strip():
            raise AlarmError("shelving needs a reason")
        status.shelved_until = now + duration_s
        status.shelved_by = operator
        status.shelve_reason = reason
        self._transition(config, status, AlarmState.NORMAL, "SHELVED", now, operator, reason)

    def unshelve(self, alarm_id: str, operator: str, now: float) -> None:
        config, status = self.config(alarm_id), self.status(alarm_id)
        if not status.shelved:
            raise AlarmError(f"{alarm_id} is not shelved")
        self._unshelve(config, status, now, operator, None)

    def _unshelve(
        self,
        config: AlarmConfig,
        status: AlarmStatus,
        now: float,
        operator: Optional[str],
        note: Optional[str],
    ) -> None:
        # The condition was tracked while shelved, so an alarm that is still
        # standing comes back as UNACK_ACTIVE on the next evaluation.
        status.shelved_until = status.shelved_by = status.shelve_reason = None
        self._transition(config, status, AlarmState.NORMAL, "UNSHELVED", now, operator, note)

    def configure(
        self,
        alarm_id: str,
        setpoint: Optional[float] = None,
        deadband: Optional[float] = None,
        on_delay: Optional[float] = None,
        priority: Optional[Priority] = None,
        enabled: Optional[bool] = None,
    ) -> Dict[str, List[object]]:
        """Change alarm settings. Returns ``{field: [old, new]}`` for the audit log."""
        config = self.config(alarm_id)
        requested = {
            "setpoint": setpoint,
            "deadband": deadband,
            "on_delay": on_delay,
            "priority": priority,
            "enabled": enabled,
        }
        changes = {
            field: [getattr(config, field), value]
            for field, value in requested.items()
            if value is not None and value != getattr(config, field)
        }
        if "setpoint" in changes:
            if config.kind is AlarmKind.STATE:
                raise AlarmError(f"{alarm_id} is discrete and has no adjustable setpoint")
            self._check_limit_order(config, float(changes["setpoint"][1]))
        if any(changes.get(f, [0, 0])[1] < 0 for f in ("deadband", "on_delay")):
            raise AlarmError("deadband and on_delay cannot be negative")
        for field, (_, new) in changes.items():
            setattr(config, field, new)
        if changes:
            self.revision += 1
        return changes

    def _check_limit_order(self, config: AlarmConfig, setpoint: float) -> None:
        """Keep LOLO < LO < HI < HIHI for every tag."""
        rank = _LIMIT_ORDER.index(config.kind)
        for other in self._configs.values():
            if other.tag != config.tag or other is config or other.kind not in _LIMIT_ORDER:
                continue
            above = _LIMIT_ORDER.index(other.kind) > rank
            if (above and setpoint >= other.setpoint) or (not above and setpoint <= other.setpoint):
                side = "below" if above else "above"
                raise AlarmError(
                    f"{config.id} setpoint must stay {side} {other.kind.value} ({other.setpoint:g})"
                )
