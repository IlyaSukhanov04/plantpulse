"""Application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..alarms import AlarmError, UnknownAlarm
from ..bridges.modbus import ModbusServer
from ..bridges.mqtt import MqttBridge
from ..config import Settings
from ..sim.plc import WriteRejected
from ..station import Station
from ..tags import UnknownTag
from . import routes_alarms, routes_faults, routes_historian, routes_tags, stream

log = logging.getLogger(__name__)

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(settings: Optional[Settings] = None, run_loop: bool = True) -> FastAPI:
    """Build the app. ``run_loop=False`` leaves scanning to the caller, for tests."""
    settings = settings or Settings.from_env()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        station: Station = app.state.station
        tasks: List[asyncio.Task] = []
        mqtt: Optional[MqttBridge] = None
        modbus: Optional[ModbusServer] = None
        try:
            if run_loop:
                station.backfill()
                tasks.append(asyncio.create_task(station.run()))
            if settings.mqtt_host:
                mqtt = MqttBridge.connect(station, settings)
                tasks.append(asyncio.create_task(mqtt.run()))
            if settings.modbus_port is not None:
                modbus = ModbusServer(station, settings.modbus_host, settings.modbus_port)
                await modbus.start()
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if mqtt:
                mqtt.close()
            if modbus:
                await modbus.stop()
            station.close()

    app = FastAPI(
        title="plantpulse",
        version=__version__,
        description="SCADA simulator, ISA-18.2 alarm manager and time-series historian.",
        lifespan=lifespan,
    )
    app.state.station = Station(settings)

    def error(status: int):
        async def handler(_: Request, exc: Exception) -> JSONResponse:
            return JSONResponse({"detail": str(exc)}, status_code=status)

        return handler

    app.add_exception_handler(UnknownTag, error(404))
    app.add_exception_handler(UnknownAlarm, error(404))
    app.add_exception_handler(WriteRejected, error(409))
    app.add_exception_handler(AlarmError, error(409))
    app.add_exception_handler(ValueError, error(422))

    @app.get("/api/health", tags=["system"])
    def health() -> Dict[str, Any]:
        station: Station = app.state.station
        return {"status": "ok", "version": __version__, "scans": station.scans}

    app.include_router(routes_tags.router)
    app.include_router(routes_alarms.router)
    app.include_router(routes_historian.router)
    app.include_router(routes_faults.router)
    app.include_router(stream.router)

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="hmi")
    else:
        log.info("no HMI build at %s; serving the API only", FRONTEND_DIST)
    return app
