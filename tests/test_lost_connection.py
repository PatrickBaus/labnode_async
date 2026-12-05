"""
Tests of a connection, that was lost and is used again.
"""

from __future__ import annotations

import asyncio
from typing import Any

from labnode_async import IPConnection

from .fake_labnode import DEVICE_TYPE, HOST, QUERY, FakeLabnode, reader_of, tasks_of, until, writer_of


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

    asyncio.run(scenario())
