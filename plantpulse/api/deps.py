"""Shared route dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from ..station import Station


def get_station(request: Request) -> Station:
    return request.app.state.station


StationDep = Annotated[Station, Depends(get_station)]
