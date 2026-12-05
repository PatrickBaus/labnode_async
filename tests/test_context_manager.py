"""
Tests of the context manager of a connection, if the Labnode cannot be enumerated.
"""

from __future__ import annotations

import asyncio

import pytest

from labnode_async import IPConnection

from .fake_labnode import HOST, FakeLabnode, tasks_of, until


def test_the_context_manager_closes_the_connection_if_the_device_is_unknown() -> None:
    """__aexit__() is not called, if __aenter__() fails. The connection must not stay open."""

    async def scenario() -> None:
        async with FakeLabnode() as labnode:  # Its device type is 1
            connection = IPConnection(HOST, labnode.port)
            with pytest.raises(ValueError, match="1 is not a valid DeviceIdentifier"):
                async with connection:
                    pytest.fail("The device is unknown")  # pragma: no cover
            assert not connection.is_connected
            assert not tasks_of(connection)
            await until(lambda: labnode.closed == 1)

    asyncio.run(scenario())


def test_the_context_manager_closes_the_connection_if_the_labnode_does_not_answer() -> None:
    """The request for the device type times out."""

    async def scenario() -> None:
        async with FakeLabnode(responder=None) as labnode:
            connection = IPConnection(HOST, labnode.port, timeout=0.01)
            with pytest.raises(asyncio.TimeoutError):
                async with connection:
                    pytest.fail("The device is unknown")  # pragma: no cover
            assert not connection.is_connected
            await until(lambda: labnode.closed == 1)

    asyncio.run(scenario())
