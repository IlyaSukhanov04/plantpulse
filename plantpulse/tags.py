"""Tag catalogue and the in-memory tag database.

A tag is the unit of exchange between every layer: the PLC scan writes them,
the alarm engine and historian read them, and the bridges expose them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Iterable, List


class Quality(str, Enum):
    GOOD = "GOOD"
    UNCERTAIN = "UNCERTAIN"  # transmitter is pegged at the end of its range
    BAD = "BAD"  # never scanned


class TagKind(str, Enum):
    PV = "pv"  # measured process value
    SP = "sp"  # controller setpoint
    CMD = "cmd"  # controller output / manual command
    MODE = "mode"  # 1 = AUTO, 0 = MANUAL
    STATUS = "status"  # discrete status


@dataclass(frozen=True)
class TagDef:
    name: str
    description: str
    unit: str
    lo: float
    hi: float
    deadband: float  # smallest change the historian and MQTT bridge care about
    kind: TagKind = TagKind.PV
    decimals: int = 1

    @property
    def writable(self) -> bool:
        return self.kind in (TagKind.SP, TagKind.CMD, TagKind.MODE)

    @property
    def span(self) -> float:
        return self.hi - self.lo


@dataclass(frozen=True)
class TagValue:
    value: float
    quality: Quality
    ts: float


_PV, _SP, _CMD, _MODE, _ST = (
    TagKind.PV,
    TagKind.SP,
    TagKind.CMD,
    TagKind.MODE,
    TagKind.STATUS,
)

CATALOGUE: List[TagDef] = [
    # Process values
    TagDef("TANK_01_LEVEL", "Surge tank level", "%", 0, 100, 0.25, _PV, 1),
    TagDef("PUMP_A_RPM", "Export pump speed", "rpm", 0, 3600, 10, _PV, 0),
    TagDef("PUMP_A_CURRENT", "Export pump motor current", "A", 0, 80, 0.4, _PV, 1),
    TagDef("LINE_PRESSURE_KPA", "Discharge line pressure", "kPa", 0, 1200, 3, _PV, 0),
    TagDef("FLOW_RATE_LPM", "Export flow rate", "L/min", 0, 2000, 6, _PV, 0),
    TagDef("VALVE_INLET_POS", "Tank inlet valve position", "%", 0, 100, 0.5, _PV, 1),
    TagDef("MOTOR_TEMP_C", "Pump motor winding temperature", "°C", 0, 150, 0.3, _PV, 1),
    TagDef("INLET_FLOW_LPM", "Tank inlet flow rate", "L/min", 0, 3000, 10, _PV, 0),
    TagDef("SEP_PRESSURE_KPA", "Inlet separator pressure", "kPa", 0, 700, 1.5, _PV, 0),
    TagDef("COMP_K1_SPEED", "Gas compressor speed", "%", 0, 100, 0.5, _PV, 1),
    TagDef("ESD_INTERLOCK", "Emergency shutdown latch (1 = tripped)", "", 0, 1, 0.5, _ST, 0),
    # Controller setpoints
    TagDef("TANK_01_LEVEL_SP", "LIC-101 setpoint", "%", 15, 85, 0.05, _SP, 1),
    TagDef("LINE_PRESSURE_SP", "PIC-201 setpoint", "kPa", 300, 800, 0.5, _SP, 0),
    TagDef("SEP_PRESSURE_SP", "PIC-301 setpoint", "kPa", 250, 450, 0.5, _SP, 0),
    # Controller outputs. Writable only while the loop is in MANUAL.
    TagDef("VALVE_INLET_CMD", "LIC-101 output", "%", 0, 100, 0.5, _CMD, 1),
    TagDef("PUMP_A_RPM_CMD", "PIC-201 output", "rpm", 0, 3600, 10, _CMD, 0),
    TagDef("COMP_K1_CMD", "PIC-301 output", "%", 0, 100, 0.5, _CMD, 1),
    # Loop modes
    TagDef("LIC_101_MODE", "LIC-101 mode (1 = AUTO)", "", 0, 1, 0.5, _MODE, 0),
    TagDef("PIC_201_MODE", "PIC-201 mode (1 = AUTO)", "", 0, 1, 0.5, _MODE, 0),
    TagDef("PIC_301_MODE", "PIC-301 mode (1 = AUTO)", "", 0, 1, 0.5, _MODE, 0),
]


class UnknownTag(KeyError):
    """Raised when a tag name is not in the database."""

    def __str__(self) -> str:
        return f"unknown tag: {self.args[0]}"


class TagDatabase:
    """Latest value, quality and timestamp for every defined tag."""

    def __init__(self, definitions: Iterable[TagDef] = CATALOGUE) -> None:
        self._defs: Dict[str, TagDef] = {}
        for definition in definitions:
            if definition.name in self._defs:
                raise ValueError(f"duplicate tag: {definition.name}")
            self._defs[definition.name] = definition
        self._values: Dict[str, TagValue] = {
            name: TagValue(d.lo, Quality.BAD, 0.0) for name, d in self._defs.items()
        }

    def __contains__(self, name: str) -> bool:
        return name in self._defs

    @property
    def definitions(self) -> List[TagDef]:
        return list(self._defs.values())

    def definition(self, name: str) -> TagDef:
        try:
            return self._defs[name]
        except KeyError:
            raise UnknownTag(name) from None

    def read(self, name: str) -> TagValue:
        try:
            return self._values[name]
        except KeyError:
            raise UnknownTag(name) from None

    def value(self, name: str) -> float:
        return self.read(name).value

    def update(self, name: str, value: float, ts: float) -> TagValue:
        """Store a sample, clamping it to range the way a 4-20 mA loop would."""
        definition = self.definition(name)
        clamped = min(max(value, definition.lo), definition.hi)
        saturated = definition.kind is TagKind.PV and clamped != value
        sample = TagValue(clamped, Quality.UNCERTAIN if saturated else Quality.GOOD, ts)
        self._values[name] = sample
        return sample

    def snapshot(self) -> Dict[str, TagValue]:
        return dict(self._values)
