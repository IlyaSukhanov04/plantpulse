"""Fault injection."""

from __future__ import annotations

from typing import Annotated, Any, Dict, List

from fastapi import APIRouter, Query

from ..sim.faults import FaultType
from .deps import StationDep
from .schemas import FaultRequest

router = APIRouter(prefix="/api/faults", tags=["faults"])

Operator = Annotated[str, Query(min_length=1, max_length=40)]


@router.get("")
def list_faults(station: StationDep) -> List[Dict[str, Any]]:
    return station.fault_views()


@router.post("/{fault}")
def inject(station: StationDep, fault: FaultType, body: FaultRequest) -> List[Dict[str, Any]]:
    station.inject_fault(fault, body.severity, body.operator, body.target, body.duration_s)
    return station.fault_views()


@router.delete("/{fault}")
def clear(station: StationDep, fault: FaultType, operator: Operator) -> List[Dict[str, Any]]:
    station.clear_fault(fault, operator)
    return station.fault_views()


@router.delete("")
def clear_all(station: StationDep, operator: Operator) -> List[Dict[str, Any]]:
    station.clear_all_faults(operator)
    return station.fault_views()
