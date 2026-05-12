"""Live tag stream over WebSocket."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any, Dict, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..station import Station

router = APIRouter()


def build_message(station: Station, seen_alarm_revision: Optional[int]) -> Dict[str, Any]:
    """Current state of the plant.

    Tag values are always complete and alarms are included only when they
    changed since this client's last message. Each message is built from live
    state at send time, so a slow client skips updates instead of falling behind.
    """
    with station.lock:
        message: Dict[str, Any] = {
            "ts": station.clock(),
            "tags": {
                name: {"v": item["value"], "q": item["quality"]}
                for name, item in station.tag_values().items()
            },
            "esd": station.esd_view(),
            "faults": station.fault_views(),
        }
        if station.alarms.revision != seen_alarm_revision:
            message["alarms"] = station.alarm_list()
        return message


@router.websocket("/ws/tags")
async def tag_stream(socket: WebSocket) -> None:
    station: Station = socket.app.state.station
    interval = 1.0 / station.settings.stream_hz
    await socket.accept()

    async def send_updates() -> None:
        revision: Optional[int] = None
        while True:
            with station.lock:
                message = build_message(station, revision)
                revision = station.alarms.revision
            await socket.send_json(message)
            await asyncio.sleep(interval)

    sender = asyncio.create_task(send_updates())
    try:
        # The stream is one-way. Receiving is only how a disconnect is noticed.
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
            await sender
