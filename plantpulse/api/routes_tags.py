"""Tags, control loops and the ESD."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter

from ..station import Station
from .deps import StationDep
from .schemas import OperatorAction, TagWrite

router = APIRouter(prefix="/api", tags=["tags"])


def tag_view(station: Station, name: str) -> Dict[str, Any]:
    d, sample = station.tags.definition(name), station.tags.read(name)
    return {
        "name": d.name,
        "description": d.description,
        "unit": d.unit,
        "lo": d.lo,
        "hi": d.hi,
        "decimals": d.decimals,
        "kind": d.kind.value,
        "writable": d.writable,
        "value": round(sample.value, 3),
        "quality": sample.quality.value,
        "ts": sample.ts,
    }


@router.get("/tags")
def list_tags(station: StationDep) -> List[Dict[str, Any]]:
    return [tag_view(station, d.name) for d in station.tags.definitions]


@router.get("/tags/{name}")
def read_tag(station: StationDep, name: str) -> Dict[str, Any]:
    return tag_view(station, name)


@router.post("/tags/{name}/write")
def write_tag(station: StationDep, name: str, body: TagWrite) -> Dict[str, Any]:
    previous = station.write_tag(name, body.value, body.operator, note=body.note)
    return {"name": name, "previous": previous, "value": body.value}


@router.get("/loops")
def list_loops(station: StationDep) -> List[Dict[str, Any]]:
    return station.loop_views()


@router.get("/esd")
def read_esd(station: StationDep) -> Dict[str, Any]:
    return station.esd_view()


@router.post("/esd/trip")
def trip_esd(station: StationDep, body: OperatorAction) -> Dict[str, Any]:
    station.trip_esd(body.operator, note=body.note)
    return station.esd_view()


@router.post("/esd/reset")
def reset_esd(station: StationDep, body: OperatorAction) -> Dict[str, Any]:
    station.reset_esd(body.operator, note=body.note)
    return station.esd_view()
