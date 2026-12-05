"""
Tests of connecting to a Labnode, that is already connected.
"""

from __future__ import annotations

import asyncio

from labnode_async import IPConnection

from .fake_labnode import HOST, FakeLabnode, tasks_of


def test_connecting_twice_returns_immediately() -> None:
    """
    The second call does not wait for data from the Labnode. The main loop holds the lock of the reader, while it waits
    for data, so connect() must not wait for that lock.
    """

    async def scenario() -> int:
        async with FakeLabnode(responder=None) as labnode:  # It never sends anything
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            await asyncio.sleep(0.01)  # The main loop is waiting for data
            await asyncio.wait_for(connection.connect(), 1)
            assert connection.is_connected
            await connection.disconnect()
            return labnode.connections

    assert asyncio.run(scenario()) == 1


def test_connecting_concurrently_opens_one_connection() -> None:
    """Only one coroutine connects, the others find the connection established."""

    async def scenario() -> int:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await asyncio.gather(connection.connect(), connection.connect(), connection.connect())
            assert len(tasks_of(connection)) == 1
            await connection.disconnect()
            return labnode.connections

    assert asyncio.run(scenario()) == 1
