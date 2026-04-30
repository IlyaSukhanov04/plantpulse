"""Alarm configuration, runtime state and events."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class AlarmKind(str, Enum):
    HIHI = "HIHI"
    HI = "HI"
    LO = "LO"
    LOLO = "LOLO"
    STATE = "STATE"  # discrete: active while the tag is non-zero

    @property
    def is_high(self) -> bool:
        return self in (AlarmKind.HIHI, AlarmKind.HI, AlarmKind.STATE)


class Priority(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        return list(Priority).index(self)


class AlarmState(str, Enum):
    NORMAL = "NORMAL"
    UNACK_ACTIVE = "UNACK_ACTIVE"
    ACK_ACTIVE = "ACK_ACTIVE"
    UNACK_CLEARED = "UNACK_CLEARED"


@dataclass
class AlarmConfig:
    tag: str
    kind: AlarmKind
    setpoint: float
    priority: Priority
    message: str
    response: str = ""  # what the operator is expected to do about it
    deadband: float = 0.0
    on_delay: float = 0.0
    enabled: bool = True
    # Suppressed by design while this discrete tag is set, e.g. low-flow alarms
    # during an ESD, where low flow is the expected outcome.
    suppress_when: Optional[str] = None

    def __post_init__(self) -> None:
        if self.deadband < 0 or self.on_delay < 0:
            raise ValueError("deadband and on_delay cannot be negative")

    @property
    def id(self) -> str:
        return f"{self.tag}.{self.kind.value}"

    def in_alarm(self, value: float, already_active: bool) -> bool:
        """Limit check. Once active, the value must retreat past the deadband to clear."""
        band = self.deadband if already_active else 0.0
        if self.kind.is_high:
            # With no deadband the alarm clears as soon as the value is under the limit.
            return value > self.setpoint - band if band else value >= self.setpoint
        return value < self.setpoint + band if band else value <= self.setpoint


@dataclass
class AlarmStatus:
    state: AlarmState = AlarmState.NORMAL
    condition: bool = False  # limit exceeded for at least on_delay
    suppressed: bool = False
    value: float = 0.0
    pending_since: Optional[float] = None
    active_since: Optional[float] = None
    cleared_at: Optional[float] = None
    acked_at: Optional[float] = None
    acked_by: Optional[str] = None
    ack_note: Optional[str] = None
    shelved_until: Optional[float] = None
    shelved_by: Optional[str] = None
    shelve_reason: Optional[str] = None

    @property
    def shelved(self) -> bool:
        return self.shelved_until is not None


@dataclass(frozen=True)
class AlarmEvent:
    ts: float
    alarm_id: str
    event: str  # ACTIVE, ACK, CLEARED, SHELVED, UNSHELVED
    state: AlarmState
    priority: Priority
    value: float
    operator: Optional[str] = None
    note: Optional[str] = None
