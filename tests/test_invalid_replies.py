"""
Tests of replies, that match no pending request.
"""

from __future__ import annotations

import asyncio
from typing import Any

from labnode_async import IPConnection

from .fake_labnode import DEVICE_TYPE, HOST, QUERY, FakeLabnode, answer_all, packet


def test_a_second_reply_to_a_request_is_dropped() -> None:
    """Both replies arrive at once, so the request is done, when the second reply is processed."""

    async def scenario() -> list[dict[int, Any] | None]:
        replies = iter([packet({0: 0, DEVICE_TYPE: 7}) * 2])  # The first request has the id 0
        async with FakeLabnode(lambda request: next(replies, None) or answer_all(request)) as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            results = [await connection.send_request(QUERY, response_expected=True) for _ in range(2)]
            assert connection.is_connected
            await connection.disconnect()
            return results

    assert asyncio.run(scenario()) == [{DEVICE_TYPE: 7}, {DEVICE_TYPE: 1}]


def test_a_reply_with_an_invalid_request_id_is_dropped() -> None:
    """A list cannot be looked up in the pending requests. The reply is dropped like any other unknown request id."""

    async def scenario() -> dict[int, Any] | None:
        replies = iter([packet({0: [1, 2], DEVICE_TYPE: 5}) + packet({0: 0, DEVICE_TYPE: 7})])
        async with FakeLabnode(lambda request: next(replies, None)) as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            try:
                return await connection.send_request(QUERY, response_expected=True)
            finally:
                await connection.disconnect()

    assert asyncio.run(scenario()) == {DEVICE_TYPE: 7}
