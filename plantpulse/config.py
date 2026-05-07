"""Runtime settings, read from ``PLANTPULSE_*`` environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from typing import Mapping, Optional

ENV_PREFIX = "PLANTPULSE_"


@dataclass
class Settings:
    db_path: str = "plantpulse.db"
    scan_hz: float = 10.0
    stream_hz: float = 2.0  # WebSocket update rate
    backfill_s: float = 900.0  # simulated history written on first start
    retention_days: float = 7.0
    seed: Optional[int] = None

    mqtt_host: Optional[str] = None  # bridge is off until a broker is set
    mqtt_port: int = 1883
    mqtt_site: str = "station-01"
    mqtt_username: Optional[str] = None
    mqtt_password: Optional[str] = None

    modbus_port: Optional[int] = None  # server is off until a port is set
    modbus_host: str = "127.0.0.1"

    def __post_init__(self) -> None:
        for name in ("scan_hz", "stream_hz", "retention_days"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> Settings:
        source = os.environ if env is None else env
        values = {}
        for item in fields(cls):
            raw = source.get(ENV_PREFIX + item.name.upper())
            if raw is None or raw == "":
                continue
            # Annotations are strings here ("Optional[int]"), so match on the name.
            kind = str(item.type)
            try:
                if "int" in kind:
                    values[item.name] = int(raw)
                elif "float" in kind:
                    values[item.name] = float(raw)
                else:
                    values[item.name] = raw
            except ValueError:
                raise ValueError(
                    f"{ENV_PREFIX}{item.name.upper()} is not a number: {raw}"
                ) from None
        return cls(**values)
