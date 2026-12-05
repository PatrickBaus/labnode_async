"""
A fake Labnode on a local port and helpers, that are shared by the tests.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import cbor2 as cbor
from cobs import cobs

from labnode_async.connection import Connection
from labnode_async.devices import FunctionID

HOST = "127.0.0.1"
DEVICE_TYPE = FunctionID.GET_DEVICE_TYPE.value
API_VERSION = FunctionID.GET_API_VERSION.value
QUERY: dict[FunctionID | int, Any] = {FunctionID.GET_DEVICE_TYPE: None}  # A request, as it is passed to a connection


def answer(request: dict[int, Any]) -> dict[int, Any] | None:
    """A Labnode, that answers all requests"""
    return {key: [0, 1, 0] if key == FunctionID.GET_API_VERSION.value else 1 for key in request}


def answer_all(request: dict[int, Any]) -> dict[int, Any]:
    """A Labnode, that answers all requests with 1"""
    return {key: 1 for key in request}


def packet(data: Any) -> bytes:
    """Encode a packet like a Labnode does."""
    return cobs.encode(cbor.dumps(data)) + b"\x00"


class FakeLabnode:
    """
    A Labnode on a local port. It records the requests and answers them with `responder`, if it returns a reply. If the
    reply is a bytestring, it is sent as it is.
    """

    def __init__(self, responder: Callable[[dict[int, Any]], dict[int, Any] | bytes | None] | None = answer) -> None:
        self.requests: list[dict[int, Any]] = []
        self.responder = responder
        self.server: asyncio.AbstractServer | None = None
        self.port = 0
        self.connections = 0  # The number of connections, that were accepted
        self.closed = 0  # The number of connections, that were closed by the client

    async def __aenter__(self) -> FakeLabnode:
        self.server = await asyncio.start_server(self.serve, HOST, 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_exc_info: Any) -> None:
        assert self.server is not None
        self.server.close()
        await self.server.wait_closed()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Answer the requests of a client"""
        self.connections += 1
        try:
            while True:
                request = cbor.loads(cobs.decode((await reader.readuntil(b"\x00"))[:-1]))
                number = request.pop(FunctionID.REQUEST_ID.value)
                self.requests.append(request)
                reply = None if self.responder is None else self.responder(request)
                if isinstance(reply, bytes):
                    writer.write(reply)
                elif reply is not None:
                    reply[FunctionID.REQUEST_ID.value] = number
                    writer.write(packet(reply))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.closed += 1
            writer.close()

    async def wait_for_requests(self, count: int) -> list[dict[int, Any]]:
        """Wait until a number of requests has been received."""
        await until(lambda: len(self.requests) >= count)
        return self.requests


async def until(condition: Callable[[], object]) -> None:
    """Wait until a condition is met, that is fulfilled by a task in the background."""
    for _ in range(5000):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise TimeoutError


def tasks_of(connection: Connection) -> set[asyncio.Task]:
    """
    The background tasks of a connection, that are not done: the main loop and the probe. They are named after the
    connection.
    """
    return {task for task in asyncio.all_tasks() if task.get_name().startswith(f"{connection} ")}


def task_of(connection: Connection, role: str) -> asyncio.Task:
    """A background task of a connection, that is not done: the 'main loop' or the 'probe'"""
    (task,) = (task for task in asyncio.all_tasks() if task.get_name() == f"{connection} {role}")
    return task


def main_task_of(connection: Connection) -> asyncio.Task | None:
    """The task of the main loop, as the connection keeps it"""
    return getattr(connection, "_Connection__main_task")


def reader_of(connection: Connection) -> asyncio.StreamReader:
    """The stream reader of a connection"""
    return getattr(connection, "_Connection__reader")


def writer_of(connection: Connection) -> asyncio.StreamWriter:
    """The stream writer of a connection"""
    return getattr(connection, "_Connection__writer")
