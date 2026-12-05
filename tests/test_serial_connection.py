"""
Tests of the serial connection. The serial port is replaced by a connection to a fake Labnode on a local port.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
import serial_asyncio_fast

from labnode_async import SerialConnection
from labnode_async.connection import NotConnectedError
from labnode_async.devices import FunctionID

from .fake_labnode import HOST, QUERY, FakeLabnode


@pytest.fixture(name="ports")
def ports_fixture(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The serial ports, that were opened. The url is the port of the fake Labnode."""
    opened: list[dict[str, Any]] = []

    async def open_serial_connection(**kwargs: Any) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        opened.append(kwargs)
        return await asyncio.open_connection(HOST, int(kwargs["url"]))

    monkeypatch.setattr(serial_asyncio_fast, "open_serial_connection", open_serial_connection)
    # A serial port cannot be half closed
    monkeypatch.setattr(asyncio.StreamWriter, "can_write_eof", lambda self: False)
    return opened


def test_properties() -> None:
    """The parameters of the connection can be read."""

    async def scenario() -> None:
        connection = SerialConnection("/dev/ttyACM0", baudrate=9600)
        assert (connection.tty, connection.baudrate, connection.endpoint) == ("/dev/ttyACM0", 9600, "/dev/ttyACM0")
        assert str(connection) == "SerialConnection(/dev/ttyACM0)"
        assert SerialConnection("COM3").baudrate == 115200
        assert not connection.is_connected
        with pytest.raises(NotConnectedError, match="Labnode serial connection not connected."):
            await connection.send_request(QUERY)

    asyncio.run(scenario())


def test_requests(ports: list[dict[str, Any]]) -> None:
    """The port is opened once with the settings of the connection. A request is answered."""

    async def scenario() -> dict[int, Any] | None:
        async with FakeLabnode() as labnode:
            connection = SerialConnection(str(labnode.port), timeout=3, parity="E")
            await connection.connect()
            await connection.connect()
            assert connection.is_connected
            result = await connection.send_request(QUERY, response_expected=True)
            await connection.disconnect()
            assert not connection.is_connected
            assert ports == [{"url": str(labnode.port), "baudrate": 115200, "write_timeout": 3, "parity": "E"}]
            return result

    assert asyncio.run(scenario()) == {FunctionID.GET_DEVICE_TYPE.value: 1}
