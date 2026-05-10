"""Alarm list, acknowledgment, shelving and configuration."""

from __future__ import annotations

from typing import Annotated, Any, Dict, List

from fastapi import APIRouter, Query

from .deps import StationDep
from .schemas import AlarmConfigPatch, OperatorAction, ShelveRequest

router = APIRouter(prefix="/api/alarms", tags=["alarms"])


@router.get("")
def list_alarms(
    station: StationDep,
    active: Annotated[bool, Query(description="Only annunciated alarms")] = False,
) -> List[Dict[str, Any]]:
    return station.alarm_list(annunciated_only=active)


@router.get("/events")
def list_events(
    station: StationDep, limit: Annotated[int, Query(ge=1, le=1000)] = 100
) -> List[Dict[str, Any]]:
    return station.historian.alarm_events(limit)


@router.post("/ack-all")
def acknowledge_all(station: StationDep, body: OperatorAction) -> Dict[str, List[str]]:
    return {"acknowledged": station.acknowledge_all(body.operator, body.note)}


@router.post("/{alarm_id}/ack")
def acknowledge(station: StationDep, alarm_id: str, body: OperatorAction) -> Dict[str, Any]:
    station.acknowledge(alarm_id, body.operator, body.note)
    return station.alarm_view(alarm_id)


@router.post("/{alarm_id}/shelve")
def shelve(station: StationDep, alarm_id: str, body: ShelveRequest) -> Dict[str, Any]:
    station.shelve(alarm_id, body.duration_s, body.operator, body.note)
    return station.alarm_view(alarm_id)


@router.post("/{alarm_id}/unshelve")
def unshelve(station: StationDep, alarm_id: str, body: OperatorAction) -> Dict[str, Any]:
    station.unshelve(alarm_id, body.operator)
    return station.alarm_view(alarm_id)


@router.patch("/{alarm_id}/config")
def configure(station: StationDep, alarm_id: str, body: AlarmConfigPatch) -> Dict[str, Any]:
    changes = body.model_dump(exclude={"operator", "note"}, exclude_none=True)
    station.configure_alarm(alarm_id, body.operator, body.note, **changes)
    return station.alarm_view(alarm_id)
