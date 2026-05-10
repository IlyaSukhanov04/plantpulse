"""Trends, exports and the audit log."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Annotated, Any, Dict, Iterator, List, Literal, Optional

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from ..historian import RESOLUTIONS, WINDOWS
from .deps import StationDep

router = APIRouter(prefix="/api/historian", tags=["historian"])

Window = Literal["1m", "5m", "15m", "1h", "8h", "24h"]
Resolution = Literal["1s", "5s", "15s", "1m", "5m", "15m", "1h"]


@router.get("/trend")
def trend(
    station: StationDep,
    tag: Annotated[List[str], Query(description="Repeat for several tags")],
    window: Window = "15m",
    resolution: Annotated[
        Optional[Resolution], Query(description="Bucket size; default is automatic")
    ] = None,
    end: Annotated[
        Optional[float], Query(allow_inf_nan=False, description="Unix time; default is now")
    ] = None,
) -> Dict[str, Any]:
    for name in tag:
        station.tags.definition(name)
    stop = station.clock() if end is None else end
    start = stop - WINDOWS[window]
    chosen: Optional[str] = resolution
    series = {}
    for name in tag:
        chosen, points = station.historian.trend(name, start, stop, chosen)
        series[name] = [
            {key: round(value, 3) for key, value in asdict(point).items()} for point in points
        ]
    return {
        "start": start,
        "end": stop,
        "resolution": chosen,
        "bucket_s": RESOLUTIONS[chosen],
        "series": series,
    }


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


@router.get("/export")
def export(
    station: StationDep,
    tag: Annotated[
        Optional[List[str]], Query(description="Repeat for several; default is all tags")
    ] = None,
    window: Window = "1h",
    format: Literal["csv", "json"] = "csv",
) -> StreamingResponse:
    """Raw compressed samples, streamed."""
    names = tag or [d.name for d in station.tags.definitions]
    for name in names:
        station.tags.definition(name)
    end = station.clock()
    rows = station.historian.export_rows(names, end - WINDOWS[window], end)

    def as_csv() -> Iterator[str]:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["tag", "timestamp", "value", "quality"])
        for name, ts, value, quality in rows:
            writer.writerow([name, _iso(ts), f"{value:.4f}", quality])
            if buffer.tell() > 65536:
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()
        yield buffer.getvalue()

    def as_json() -> Iterator[str]:
        separator = "["
        for name, ts, value, quality in rows:
            row = {"tag": name, "timestamp": _iso(ts), "value": round(value, 4), "quality": quality}
            yield separator + json.dumps(row)
            separator = ",\n"
        yield "]" if separator != "[" else "[]"

    is_csv = format == "csv"
    filename = f"plantpulse-{window}.{format}"
    return StreamingResponse(
        as_csv() if is_csv else as_json(),
        media_type="text/csv" if is_csv else "application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/audit")
def audit(
    station: StationDep, limit: Annotated[int, Query(ge=1, le=1000)] = 100
) -> List[Dict[str, Any]]:
    return station.historian.audit_log(limit)


@router.get("/stats")
def stats(station: StationDep) -> Dict[str, Any]:
    return station.historian.stats()
