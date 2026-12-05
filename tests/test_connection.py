"""
Tests of the base connection, that is shared by the IP and the serial connection. They use an IP connection to a fake
Labnode on a local port.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from labnode_async import IPConnection, PidController
from labnode_async.connection import Connection, NotConnectedError
from labnode_async.devices import DeviceIdentifier, FunctionID

from .fake_labnode import API_VERSION, DEVICE_TYPE, HOST, QUERY, FakeLabnode, answer_all, packet, tasks_of


def pid_controller(request: dict[int, Any]) -> dict[int, Any]:
    """A PID controller, that enumerates itself"""
    return {key: {DEVICE_TYPE: DeviceIdentifier.PID.value, API_VERSION: [0, 12, 1]}.get(key, 1) for key in request}


def test_the_base_connection_is_abstract() -> None:
    """The endpoint and the transport are provided by the subclasses."""

    async def scenario() -> None:
        connection = Connection()
        assert not connection.is_connected
        with pytest.raises(NotImplementedError):
            _ = connection.endpoint
        with pytest.raises(NotImplementedError):
            await connection.connect()
        with pytest.raises(NotConnectedError, match="Not connected"):
            await connection.send_request(QUERY)
        await connection.disconnect()  # Does nothing

    asyncio.run(scenario())


def test_timeout() -> None:
    """The timeout is a positive number of seconds or None to wait forever."""

    async def scenario() -> None:
        connection = Connection(timeout=-3)
        assert connection.timeout == 3.0
        connection.timeout = "1.5"  # type: ignore[assignment]
        assert connection.timeout == 1.5
        connection.timeout = None  # type: ignore[assignment]
        assert connection.timeout is None

    asyncio.run(scenario())


def test_the_context_manager_enumerates_the_device() -> None:
    """The device is created from the device type and the API version. The connection is closed when leaving."""

    async def scenario() -> None:
        async with FakeLabnode(pid_controller) as labnode:
            connection = IPConnection(HOST, labnode.port)
            async with connection as device:
                assert isinstance(device, PidController)
                assert device.api_version == (0, 12, 1)
                assert device.connection is connection
                assert connection.is_connected
                assert labnode.requests == [{DEVICE_TYPE: None, API_VERSION: None}]
                assert await connection.get_device_id() == (DeviceIdentifier.PID, (0, 12, 1))
            assert not connection.is_connected
            assert not tasks_of(connection)

    asyncio.run(scenario())


def test_an_incomplete_device_id_is_rejected(caplog: pytest.LogCaptureFixture) -> None:
    """The Labnode does not tell its API version."""

    async def scenario() -> None:
        async with FakeLabnode(lambda request: {DEVICE_TYPE: 0}) as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            try:
                with pytest.raises(KeyError):
                    await connection.get_device_id()
            finally:
                await connection.disconnect()

    asyncio.run(scenario())
    assert "Got invalid reply for device id request" in caplog.text


def test_a_request_without_a_reply() -> None:
    """The request is sent, but nobody waits for the reply."""

    async def scenario() -> list[dict[int, Any]]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            assert await connection.send_request({FunctionID.RESET: None}) is None
            assert await connection.send_request(QUERY, response_expected=True) == {DEVICE_TYPE: 1}
            await connection.disconnect()
            return labnode.requests

    assert asyncio.run(scenario()) == [{FunctionID.RESET.value: None}, {DEVICE_TYPE: None}]


def test_a_request_times_out() -> None:
    """The request id is free again afterwards."""

    async def scenario() -> None:
        async with FakeLabnode(responder=None) as labnode:
            connection = IPConnection(HOST, labnode.port, timeout=0.01)
            await connection.connect()
            for _ in range(30):  # More than there are request ids
                with pytest.raises(asyncio.TimeoutError):
                    await connection.send_request(QUERY, response_expected=True)
            assert not getattr(connection, "_Connection__pending_requests")
            await connection.disconnect()

    asyncio.run(scenario())


def test_invalid_packets_are_dropped(caplog: pytest.LogCaptureFixture) -> None:
    """The Labnode is an external source. Whatever it sends, the connection keeps working."""
    garbage = (
        b"\x05\x01\x00"  # Not COBS encoded
        + b"\x02\x1c\x00"  # Not CBOR encoded
        + packet(42)  # Not a dictionary
        + packet({0: 23, DEVICE_TYPE: 5})  # Nobody waits for this request id
        + packet({DEVICE_TYPE: 5})  # No request id
    )

    async def scenario() -> dict[int, Any] | None:
        replies = iter([garbage])
        async with FakeLabnode(lambda request: next(replies, None) or answer_all(request)) as labnode:
            connection = IPConnection(HOST, labnode.port, timeout=0.5)
            await connection.connect()
            with pytest.raises(asyncio.TimeoutError):
                await connection.send_request(QUERY, response_expected=True)
            assert connection.is_connected
            result = await connection.send_request(QUERY, response_expected=True)
            await connection.disconnect()
            return result

    assert asyncio.run(scenario()) == {DEVICE_TYPE: 1}
    assert "Cobs decode error" in caplog.text
    assert "Error while reading packet" in caplog.text
    assert "Received invalid data: 42" in caplog.text
