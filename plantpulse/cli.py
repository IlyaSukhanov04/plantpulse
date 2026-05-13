"""Command line entry point: ``plantpulse`` or ``python -m plantpulse``."""

from __future__ import annotations

import argparse
import logging
from typing import List, Optional

from . import __version__
from .config import Settings


def build_parser(defaults: Settings) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plantpulse",
        description="Run the simulated station, its API and the operator HMI.",
        epilog="Options can also be set with PLANTPULSE_* environment variables.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address (%(default)s)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port (%(default)s)")
    parser.add_argument(
        "--db", dest="db_path", default=defaults.db_path, help="historian file (%(default)s)"
    )
    parser.add_argument(
        "--backfill",
        dest="backfill_s",
        type=float,
        default=defaults.backfill_s,
        metavar="SECONDS",
        help="simulated history to write into a new database (%(default)s)",
    )
    parser.add_argument(
        "--seed", type=int, default=defaults.seed, help="random seed for a repeatable run"
    )
    parser.add_argument(
        "--mqtt-host", default=defaults.mqtt_host, help="broker address; enables the MQTT bridge"
    )
    parser.add_argument("--mqtt-port", type=int, default=defaults.mqtt_port)
    parser.add_argument(
        "--modbus-port",
        type=int,
        default=defaults.modbus_port,
        help="enables the Modbus-TCP server on this port, e.g. 5020",
    )
    return parser


def settings_from_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse arguments on top of the environment. The result carries ``.settings``."""
    settings = Settings.from_env()
    args = build_parser(settings).parse_args(argv)
    for name in ("db_path", "backfill_s", "seed", "mqtt_host", "mqtt_port", "modbus_port"):
        setattr(settings, name, getattr(args, name))
    args.settings = settings
    return args


def main(argv: Optional[List[str]] = None) -> int:
    import uvicorn

    from .api import create_app

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    args = settings_from_args(argv)
    uvicorn.run(create_app(args.settings), host=args.host, port=args.port, log_level="warning")
    return 0
