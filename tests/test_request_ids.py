"""
Tests of requests, that wait for a free request id.
"""

from __future__ import annotations

import asyncio
from typing import Any

from labnode_async import IPConnection
from labnode_async.connection import NotConnectedError

from .fake_labnode import HOST, QUERY, FakeLabnode


def test_a_request_waiting_for_a_request_id_fails_if_the_connection_is_closed() -> None:
    """There are 24 request ids. More requests wait for a free one and must notice, that the connection is gone."""

    async def scenario() -> list[BaseException | Any]:
        async with FakeLabnode(responder=None) as labnode:
            connection = IPConnection(HOST, labnode.port, timeout=10)
            await connection.connect()
            requests = [asyncio.create_task(connection.send_request(QUERY, response_expected=True)) for _ in range(26)]
            await labnode.wait_for_requests(24)
            await connection.disconnect()
            results = await asyncio.wait_for(asyncio.gather(*requests, return_exceptions=True), 1)
            assert len(labnode.requests) == 24
            return results

    results = asyncio.run(scenario())
    assert all(type(result) is ConnectionError for result in results[:24])  # pylint: disable=unidiomatic-typecheck
    assert all(isinstance(result, NotConnectedError) for result in results[24:])
