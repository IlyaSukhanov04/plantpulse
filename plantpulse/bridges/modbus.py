"""Minimal Modbus-TCP server exposing the station as holding registers.

Supports function codes 03 (read holding registers), 06 (write single
register) and 16 (write multiple registers). Values are unsigned 16-bit
integers holding ``value * scale``; see REGISTERS for the map.

Modbus has no authentication and no concept of a user, so writes are audited
under the peer's address. The server binds to localhost unless told otherwise.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

from ..sim.plc import WriteRejected
from ..station import Station

log = logging.getLogger(__name__)

READ_HOLDING, WRITE_SINGLE, WRITE_MULTIPLE = 0x03, 0x06, 0x10
ILLEGAL_FUNCTION, ILLEGAL_ADDRESS, ILLEGAL_VALUE, DEVICE_FAILURE = 1, 2, 3, 4

MAX_READ, MAX_WRITE = 125, 123


@dataclass(frozen=True)
class Register:
    address: int  # zero-based; add 40001 for the conventional notation
    tag: str
    scale: int


REGISTERS: List[Register] = [
    Register(0, "TANK_01_LEVEL", 100),
    Register(1, "PUMP_A_RPM", 1),
    Register(2, "PUMP_A_CURRENT", 100),
    Register(3, "LINE_PRESSURE_KPA", 10),
    Register(4, "FLOW_RATE_LPM", 10),
    Register(5, "VALVE_INLET_POS", 100),
    Register(6, "MOTOR_TEMP_C", 100),
    Register(7, "ESD_INTERLOCK", 1),
    Register(8, "INLET_FLOW_LPM", 10),
    Register(9, "SEP_PRESSURE_KPA", 10),
    Register(10, "COMP_K1_SPEED", 100),
    # Writable block
    Register(100, "TANK_01_LEVEL_SP", 100),
    Register(101, "LINE_PRESSURE_SP", 10),
    Register(102, "SEP_PRESSURE_SP", 10),
    Register(103, "VALVE_INLET_CMD", 100),
    Register(104, "PUMP_A_RPM_CMD", 1),
    Register(105, "COMP_K1_CMD", 100),
    Register(106, "LIC_101_MODE", 1),
    Register(107, "PIC_201_MODE", 1),
    Register(108, "PIC_301_MODE", 1),
]


class ModbusError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"modbus exception {code}")
        self.code = code


class ModbusServer:
    def __init__(self, station: Station, host: str = "127.0.0.1", port: int = 5020) -> None:
        self.station = station
        self.host = host
        self.port = port
        self._map: Dict[int, Register] = {r.address: r for r in REGISTERS}
        self._server: Optional[asyncio.AbstractServer] = None
        self._writers: Set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._serve_client, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        log.info("Modbus-TCP listening on %s:%s", self.host, self.port)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            for writer in list(self._writers):
                writer.close()
            await self._server.wait_closed()

    # -- transport ------------------------------------------------------------

    async def _serve_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = writer.get_extra_info("peername")
        client = f"modbus:{peer[0]}" if peer else "modbus"
        self._writers.add(writer)
        try:
            while True:
                header = await reader.readexactly(7)
                transaction, protocol, length, unit = struct.unpack(">HHHB", header)
                # length counts the unit id plus the PDU, which is at most 253 bytes.
                if protocol != 0 or not 2 <= length <= 254:
                    break
                pdu = await reader.readexactly(length - 1)
                reply = self.handle_pdu(pdu, client)
                writer.write(struct.pack(">HHHB", transaction, 0, len(reply) + 1, unit) + reply)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._writers.discard(writer)
            writer.close()

    # -- protocol -------------------------------------------------------------

    def handle_pdu(self, pdu: bytes, client: str = "modbus") -> bytes:
        function = pdu[0]
        try:
            if function == READ_HOLDING:
                return self._read(pdu)
            if function == WRITE_SINGLE:
                return self._write_single(pdu, client)
            if function == WRITE_MULTIPLE:
                return self._write_multiple(pdu, client)
            raise ModbusError(ILLEGAL_FUNCTION)
        except ModbusError as exc:
            return bytes([function | 0x80, exc.code])
        except struct.error:
            return bytes([function | 0x80, ILLEGAL_VALUE])

    def _register(self, address: int) -> Register:
        try:
            return self._map[address]
        except KeyError:
            raise ModbusError(ILLEGAL_ADDRESS) from None

    def _read(self, pdu: bytes) -> bytes:
        address, count = struct.unpack(">HH", pdu[1:])
        if not 1 <= count <= MAX_READ:
            raise ModbusError(ILLEGAL_VALUE)
        registers = [self._register(address + offset) for offset in range(count)]
        with self.station.lock:
            words = [
                min(max(round(self.station.tags.value(r.tag) * r.scale), 0), 0xFFFF)
                for r in registers
            ]
        return struct.pack(f">BB{count}H", READ_HOLDING, count * 2, *words)

    def _write_single(self, pdu: bytes, client: str) -> bytes:
        address, word = struct.unpack(">HH", pdu[1:])
        self._apply([(self._register(address), word)], client)
        return pdu

    def _write_multiple(self, pdu: bytes, client: str) -> bytes:
        address, count, size = struct.unpack(">HHB", pdu[1:6])
        if not 1 <= count <= MAX_WRITE or size != count * 2:
            raise ModbusError(ILLEGAL_VALUE)
        words = struct.unpack(f">{count}H", pdu[6:])
        writes = [(self._register(address + i), word) for i, word in enumerate(words)]
        self._apply(writes, client)
        return struct.pack(">BHH", WRITE_MULTIPLE, address, count)

    def _apply(self, writes: List[Tuple[Register, int]], client: str) -> None:
        with self.station.lock:
            for register, _ in writes:
                if not self.station.tags.definition(register.tag).writable:
                    raise ModbusError(ILLEGAL_ADDRESS)
            # Registers are applied in order. Like most PLCs, a rejected value
            # stops the request but does not undo the registers before it.
            for register, word in writes:
                try:
                    self.station.write_tag(register.tag, word / register.scale, client, "modbus")
                except WriteRejected as exc:
                    log.warning("rejected Modbus write to %s: %s", register.tag, exc)
                    raise ModbusError(ILLEGAL_VALUE) from exc
