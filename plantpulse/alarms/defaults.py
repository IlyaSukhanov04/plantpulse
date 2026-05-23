"""Default alarm set for the simulated station."""

from __future__ import annotations

from typing import List

from .model import AlarmConfig, AlarmKind, Priority

_HIHI, _HI, _LO, _LOLO = AlarmKind.HIHI, AlarmKind.HI, AlarmKind.LO, AlarmKind.LOLO
_CRIT, _HIGH, _MED, _LOW = Priority.CRITICAL, Priority.HIGH, Priority.MEDIUM, Priority.LOW
_ESD = "ESD_INTERLOCK"


def default_alarms() -> List[AlarmConfig]:
    """A fresh list every call, because the engine edits configurations in place.

    Low pressure and low flow have long on-delays, in line with the 15 s that
    EEMUA 191 suggests for such signals. P-A needs about ten seconds to come up
    to speed, and a normal restart must not raise alarms.
    """
    return [
        AlarmConfig(
            _ESD,
            AlarmKind.STATE,
            1,
            _CRIT,
            "Emergency shutdown tripped",
            "Find the trip cause, confirm the station is safe, then reset the ESD.",
        ),
        AlarmConfig(
            "LINE_PRESSURE_KPA",
            _HIHI,
            850,
            _CRIT,
            "Line pressure high-high",
            "Lower the PIC-201 setpoint. Call the receiving station. ESD trips at 950 kPa.",
            deadband=15,
            on_delay=0.5,
        ),
        AlarmConfig(
            "LINE_PRESSURE_KPA",
            _HI,
            750,
            _HIGH,
            "Line pressure high",
            "Check the export header for a downstream restriction.",
            deadband=15,
            on_delay=2,
        ),
        AlarmConfig(
            "LINE_PRESSURE_KPA",
            _LO,
            500,
            _MED,
            "Line pressure low",
            "Check P-A for cavitation or a seal leak.",
            deadband=15,
            on_delay=15,
            suppress_when=_ESD,
        ),
        AlarmConfig(
            "LINE_PRESSURE_KPA",
            _LOLO,
            350,
            _HIGH,
            "Line pressure low-low",
            "Suspect a line break or a lost pump. Prepare to shut in.",
            deadband=15,
            on_delay=15,
            suppress_when=_ESD,
        ),
        AlarmConfig(
            "TANK_01_LEVEL",
            _HIHI,
            90,
            _CRIT,
            "Tank level high-high",
            "Close FCV-101 in manual. ESD trips at 97 %.",
            deadband=2,
            on_delay=1,
        ),
        AlarmConfig(
            "TANK_01_LEVEL",
            _HI,
            80,
            _MED,
            "Tank level high",
            "Check that FCV-101 follows its command.",
            deadband=2,
            on_delay=3,
        ),
        AlarmConfig(
            "TANK_01_LEVEL",
            _LO,
            25,
            _MED,
            "Tank level low",
            "Check inlet flow and FCV-101 position.",
            deadband=2,
            on_delay=3,
        ),
        AlarmConfig(
            "TANK_01_LEVEL",
            _LOLO,
            12,
            _CRIT,
            "Tank level low-low",
            "Slow P-A down before it loses suction. ESD trips at 5 %.",
            deadband=2,
            on_delay=1,
        ),
        AlarmConfig(
            "MOTOR_TEMP_C",
            _HIHI,
            95,
            _HIGH,
            "Pump motor temperature high-high",
            "Reduce pump speed now. ESD trips at 105 °C.",
            deadband=2,
            on_delay=2,
        ),
        AlarmConfig(
            "MOTOR_TEMP_C",
            _HI,
            85,
            _MED,
            "Pump motor temperature high",
            "Inspect the seal and compare motor current with the trend.",
            deadband=2,
            on_delay=5,
        ),
        AlarmConfig(
            "PUMP_A_CURRENT",
            _HI,
            40,
            _MED,
            "Pump motor current high",
            "Compare current with flow: high current at normal flow means losses.",
            deadband=1.5,
            on_delay=4,
        ),
        AlarmConfig(
            "FLOW_RATE_LPM",
            _LO,
            800,
            _LOW,
            "Export flow low",
            "Check line pressure and pump speed.",
            deadband=40,
            on_delay=15,
            suppress_when=_ESD,
        ),
        AlarmConfig(
            "SEP_PRESSURE_KPA",
            _HIHI,
            520,
            _HIGH,
            "Separator pressure high-high",
            "Run K-1 at full speed in manual and cut the feed.",
            deadband=8,
            on_delay=1,
        ),
        AlarmConfig(
            "SEP_PRESSURE_KPA",
            _HI,
            450,
            _MED,
            "Separator pressure high",
            "Check that K-1 is loading.",
            deadband=8,
            on_delay=3,
        ),
    ]
