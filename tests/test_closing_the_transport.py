"""
Tests of closing the transport of a connection, if the data cannot be flushed.
"""

from __future__ import annotations

import asyncio
import errno
from typing import Any

import pytest

from labnode_async import IPConnection

from .fake_labnode import DEVICE_TYPE, HOST, QUERY, FakeLabnode, packet, reader_of, tasks_of, until, writer_of


@pytest.mark.parametrize(
    "error", [ConnectionResetError(), OSError(errno.ENOTCONN, "Not connected"), OSError(errno.ETIMEDOUT, "Timed out")]
)
def test_errors_of_a_dead_connection_are_ignored_when_closing_it(
    monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    """The connection is dropped anyway."""

    async def drain(_writer: asyncio.StreamWriter) -> None:
        raise error

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            writer = writer_of(connection)
            with monkeypatch.context() as patch:
                patch.setattr(asyncio.StreamWriter, "drain", drain)
                await connection.disconnect()
            assert writer_of(connection) is None
            assert not tasks_of(connection)
            await until(writer.transport.is_closing)  # The socket is not leaked

    asyncio.run(scenario())


@pytest.mark.parametrize("delay", [0, 0.01])
def test_other_errors_are_raised_when_closing_the_connection(monkeypatch: pytest.MonkeyPatch, delay: float) -> None:
    """
    The error is raised by disconnect(), but the connection is gone nonetheless. It does not matter, whether the main
    loop was already running or not.
    """

    async def drain(_writer: asyncio.StreamWriter) -> None:
        raise OSError(errno.EIO, "Input/output error")

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            await asyncio.sleep(delay)
            writer = writer_of(connection)
            with monkeypatch.context() as patch:
                patch.setattr(asyncio.StreamWriter, "drain", drain)
                with pytest.raises(OSError, match="Input/output error"):
                    await connection.disconnect()
            assert writer_of(connection) is None
            assert not connection.is_connected
            assert not tasks_of(connection)
            await until(writer.transport.is_closing)  # The socket is not leaked

    asyncio.run(scenario())


def test_a_request_answered_just_before_the_connection_is_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reply and the end of the stream arrive at once. The request is not failed, because it was answered."""

    def write_eof(_writer: asyncio.StreamWriter) -> None:
        raise OSError(errno.ENOTCONN, "Not connected")

    async def scenario() -> dict[int, Any] | None:
        async with FakeLabnode(responder=None) as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            request = asyncio.create_task(connection.send_request(QUERY, response_expected=True))
            await labnode.wait_for_requests(1)
            writer = writer_of(connection)
            monkeypatch.setattr(asyncio.StreamWriter, "write_eof", write_eof)
            reader_of(connection).feed_data(packet({0: 0, DEVICE_TYPE: 7}))
            reader_of(connection).feed_eof()
            result = await request
            assert not connection.is_connected
            await until(writer.transport.is_closing)  # The socket is not leaked
            return result

    assert asyncio.run(scenario()) == {DEVICE_TYPE: 7}
