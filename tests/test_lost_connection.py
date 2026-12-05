"""
Tests of a connection, that was lost and is used again.
"""

import asyncio
import errno
import gc
from typing import Any

import pytest

from labnode_async import IPConnection
from labnode_async.connection import Connection

from .fake_labnode import DEVICE_TYPE, HOST, QUERY, FakeLabnode, main_task_of, reader_of, tasks_of, until, writer_of


def test_reconnecting_while_the_lost_connection_is_closed() -> None:
    """
    A connection that was lost is no longer connected, but its main loop has not closed the transport yet. A new
    connection must not be torn down by the main loop of the old one.
    """

    async def scenario() -> dict[int, Any] | None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            await asyncio.sleep(0.01)  # The main loop is waiting for data
            writer_of(connection).transport.abort()  # Like the probe does, if the Labnode is gone
            assert not connection.is_connected
            await connection.connect()
            await asyncio.sleep(0.05)  # The main loop of the first connection is done by now
            assert connection.is_connected
            assert len(tasks_of(connection)) == 1
            result = await connection.send_request(QUERY, response_expected=True)
            await connection.disconnect()
            return result

    assert asyncio.run(scenario()) == {DEVICE_TYPE: 1}


def test_disconnecting_waits_for_a_lost_connection_to_be_closed() -> None:
    """Nothing is left behind when disconnect() returns, even if the connection was already going down."""

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            await asyncio.sleep(0.01)  # The main loop is waiting for data
            writer_of(connection).transport.abort()
            assert tasks_of(connection)
            await connection.disconnect()
            assert not tasks_of(connection)
            assert main_task_of(connection) is None
            assert writer_of(connection) is None

    asyncio.run(scenario())


def test_the_tasks_of_a_connection_closed_by_the_labnode_are_not_kept() -> None:
    """A connection, that is used again and again, does not collect the tasks of all previous connections."""

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            for _ in range(3):
                await connection.connect()
                reader_of(connection).feed_eof()  # The Labnode closed the connection
                await until(lambda: not connection.is_connected)
                await connection.disconnect()
                assert not tasks_of(connection)
                assert main_task_of(connection) is None

    asyncio.run(scenario())


def test_an_unexpected_error_of_the_main_loop_closes_the_connection(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The error is logged and the connection is closed. Pending requests fail and no task is left behind."""

    async def broken(_connection: Connection, _data: dict[int, Any]) -> None:
        raise RuntimeError("The main loop is broken")

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port, timeout=10)
            await connection.connect()
            monkeypatch.setattr(Connection, "_Connection__process_packet", broken)
            with pytest.raises(ConnectionError, match="closed"):
                await connection.send_request(QUERY, response_expected=True)
            assert not connection.is_connected
            await until(lambda: not tasks_of(connection) and main_task_of(connection) is None)
            await connection.disconnect()
            await until(lambda: labnode.closed == 1)

    asyncio.run(scenario())
    gc.collect()  # A task exception, that was never retrieved, is logged, when the task is collected
    assert "Unexpected error in the connection to '127.0.0.1:" in caplog.text
    assert "The main loop is broken" in caplog.text
    assert "never retrieved" not in caplog.text


def test_an_error_while_closing_a_lost_connection_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Nobody waits for the connection, that was closed by the Labnode, so the error cannot be raised."""

    async def drain(_writer: asyncio.StreamWriter) -> None:
        raise OSError(errno.EIO, "Input/output error")

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            writer = writer_of(connection)
            monkeypatch.setattr(asyncio.StreamWriter, "drain", drain)
            reader_of(connection).feed_eof()  # The Labnode closed the connection
            await until(lambda: not tasks_of(connection))
            assert not connection.is_connected
            await connection.disconnect()  # Does not raise the error again
            await until(writer.transport.is_closing)  # The socket is not leaked

    asyncio.run(scenario())
    gc.collect()  # A task exception, that was never retrieved, is logged, when the task is collected
    assert "Error while closing the connection to '127.0.0.1:" in caplog.text
    assert "Input/output error" in caplog.text
    assert "never retrieved" not in caplog.text


def test_a_finished_main_task_does_not_forget_the_main_task_of_a_new_connection() -> None:
    """
    The main task is forgotten by a callback, when it is done. If the callback ran after a new connection was
    established, it must not forget the main task of the new connection.
    """

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            main_task = main_task_of(connection)
            old_task = asyncio.create_task(asyncio.sleep(0))
            await old_task
            getattr(connection, "_Connection__forget_main_task")(old_task)
            assert main_task_of(connection) is main_task
            await connection.disconnect()
            assert main_task_of(connection) is None

    asyncio.run(scenario())
