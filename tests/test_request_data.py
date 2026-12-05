"""
Tests of the data of a request, that is passed to a connection.
"""

from __future__ import annotations

import asyncio
from typing import Any

from labnode_async import IPConnection
from labnode_async.devices import FunctionID

from .fake_labnode import DEVICE_TYPE, HOST, FakeLabnode


def test_the_request_of_the_caller_is_not_modified() -> None:
    """The request id is added to a copy, so the same dictionary can be sent again and again."""

    async def scenario() -> list[dict[int, Any]]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            request: dict[FunctionID | int, Any] = {FunctionID.GET_DEVICE_TYPE: None}
            assert await connection.send_request(request) is None
            assert await connection.send_request(request, response_expected=True) == {DEVICE_TYPE: 1}
            assert request == {FunctionID.GET_DEVICE_TYPE: None}
            assert list(request) == [FunctionID.GET_DEVICE_TYPE]
            await connection.disconnect()
            return labnode.requests

    assert asyncio.run(scenario()) == [{DEVICE_TYPE: None}] * 2
