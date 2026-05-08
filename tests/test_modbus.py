import asyncio
import struct

import pytest

from plantpulse.bridges.modbus import REGISTERS, ModbusServer
from plantpulse.tags import CATALOGUE


@pytest.fixture
def server(station):
    return ModbusServer(station, port=0)


def read(address, count):
    return struct.pack(">BHH", 3, address, count)


def test_read_holding_registers(station, server):
    reply = server.handle_pdu(read(0, 4))
    assert reply[:2] == bytes([3, 8])
    level, rpm, _, pressure = struct.unpack(">4H", reply[2:])
    assert level / 100 == pytest.approx(station.tags.value("TANK_01_LEVEL"), abs=0.01)
    assert rpm == pytest.approx(station.tags.value("PUMP_A_RPM"), abs=1)
    assert pressure / 10 == pytest.approx(station.tags.value("LINE_PRESSURE_KPA"), abs=0.1)


def test_write_single_register(station, server):
    request = struct.pack(">BHH", 6, 101, 6500)
    assert server.handle_pdu(request, "modbus:10.0.0.5") == request
    assert station.tags.value("LINE_PRESSURE_SP") == 650
    (row,) = station.historian.audit_log()
    assert (row["operator"], row["source"]) == ("modbus:10.0.0.5", "modbus")


def test_write_multiple_registers(station, server):
    request = struct.pack(">BHHBHH", 16, 100, 2, 4, 6000, 6400)
    assert server.handle_pdu(request) == struct.pack(">BHH", 16, 100, 2)
    assert station.tags.value("TANK_01_LEVEL_SP") == 60
    assert station.tags.value("LINE_PRESSURE_SP") == 640


@pytest.mark.parametrize(
    "request_pdu, code",
    [
        (bytes([4, 0, 0, 0, 1]), 1),  # unsupported function
        (read(50, 1), 2),  # hole in the map
        (read(10, 2), 2),  # runs off the end of a block
        (read(0, 0), 3),
        (read(0, 126), 3),
        (bytes([3, 0]), 3),  # truncated
        (struct.pack(">BHH", 6, 0, 1), 2),  # process values are read-only
        (struct.pack(">BHH", 6, 101, 65535), 3),  # out of engineering range
        (struct.pack(">BHH", 6, 104, 1000), 3),  # loop is in AUTO
        (struct.pack(">BHHBH", 16, 100, 2, 4, 6000), 3),  # byte count does not match
    ],
)
def test_exceptions(station, server, request_pdu, code):
    reply = server.handle_pdu(request_pdu)
    assert reply == bytes([request_pdu[0] | 0x80, code])
    assert station.historian.audit_log() == []


def test_register_map_covers_every_tag_and_fits_16_bits():
    definitions = {d.name: d for d in CATALOGUE}
    assert {r.tag for r in REGISTERS} == set(definitions)
    assert len({r.address for r in REGISTERS}) == len(REGISTERS)
    for register in REGISTERS:
        assert definitions[register.tag].hi * register.scale <= 0xFFFF


def test_over_tcp(station, server):
    async def main():
        await server.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        replies = []
        # Two pipelined requests, the second split across packets.
        frames = b"".join(
            struct.pack(">HHHB", tid, 0, 6, 1) + read(address, 1)
            for tid, address in ((7, 0), (8, 3))
        )
        writer.write(frames[:15])
        await writer.drain()
        await asyncio.sleep(0.01)
        writer.write(frames[15:])
        for _ in range(2):
            header = struct.unpack(">HHHB", await reader.readexactly(7))
            replies.append((header, await reader.readexactly(header[2] - 1)))
        # A frame that is not Modbus closes the connection.
        writer.write(b"GET / HTTP/1.1\r\n\r\n")
        assert await asyncio.wait_for(reader.read(), 2) == b""
        writer.close()
        await server.stop()
        return replies

    replies = asyncio.run(main())
    assert [header[0] for header, _ in replies] == [7, 8]
    assert all(pdu[0] == 3 for _, pdu in replies)
