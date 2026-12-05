"""
Tests of packets, that are larger than the buffer of the stream reader.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from labnode_async import IPConnection

from .fake_labnode import DEVICE_TYPE, HOST, QUERY, FakeLabnode, packet


@pytest.mark.parametrize("size", [70000, 200000])
def test_an_oversized_packet_is_dropped(size: int, caplog: pytest.LogCaptureFixture) -> None:
    """
    A packet, that does not fit into the buffer of the reader, stays in the buffer. It must be dropped, or else no more
    packets are read from the connection.
    """

    async def scenario() -> dict[int, Any] | None:
        replies = iter([b"\x01" * size + b"\x00" + packet({0: 0, DEVICE_TYPE: 7})])
        async with FakeLabnode(lambda request: next(replies, None)) as labnode:
            connection = IPConnection(HOST, labnode.port, timeout=2)
            await connection.connect()
            result = await connection.send_request(QUERY, response_expected=True)
            await connection.disconnect()
            return result

    assert asyncio.run(scenario()) == {DEVICE_TYPE: 7}
    assert "of an oversized packet from '127.0.0.1:" in caplog.text
