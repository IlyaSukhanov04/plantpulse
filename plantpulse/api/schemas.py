"""Request bodies."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from ..alarms.engine import MAX_SHELVE_S
from ..alarms.model import Priority


class OperatorAction(BaseModel):
    """Every control action names the operator, so the audit log is never anonymous."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    operator: str = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=500)


class TagWrite(OperatorAction):
    value: float


class ShelveRequest(OperatorAction):
    duration_s: float = Field(gt=0, le=MAX_SHELVE_S)
    note: str = Field(min_length=1, max_length=500, description="Reason for shelving")


class AlarmConfigPatch(OperatorAction):
    setpoint: Optional[float] = Field(default=None, allow_inf_nan=False)
    deadband: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    on_delay: Optional[float] = Field(default=None, ge=0, le=600)
    priority: Optional[Priority] = None
    enabled: Optional[bool] = None


class FaultRequest(OperatorAction):
    severity: float = Field(default=1.0, gt=0, le=1)
    target: Optional[str] = Field(default=None, description="Tag to drift (sensor_drift only)")
    duration_s: Optional[float] = Field(default=None, gt=0, le=86400)
