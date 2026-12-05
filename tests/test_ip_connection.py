"""
Tests of the IP connection. They talk to a fake Labnode on a local port. Most tests concern the detection of a Labnode,
that vanished without closing the connection. The operating system does it with TCP keepalive. If it does not support
it, the connection probes the Labnode itself.
"""

import asyncio
import errno
import gc
import logging
import socket
from typing import Any

import pytest

from labnode_async import IPConnection
from labnode_async.connection import Connection, NotConnectedError
from labnode_async.devices import FunctionID
from labnode_async.ip_connection import (
    DEFAULT_KEEPALIVE_COUNT,
    DEFAULT_KEEPALIVE_IDLE,
    DEFAULT_KEEPALIVE_INTERVAL,
    enable_tcp_keepalive,
)

from .fake_labnode import HOST, QUERY, FakeLabnode, main_task_of, task_of, tasks_of, until

LOGGER = "labnode_async"
PROBE = {FunctionID.GET_API_VERSION.value: None}


def options_of(connection: IPConnection) -> tuple[int, int, int, int, int]:
    """The keepalive options of the socket of a connection"""
    sock = getattr(connection, "_Connection__writer").get_extra_info("socket")
    return (
        sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE),
        sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE),
        sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL),
        sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT),
        sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT),
    )


@pytest.fixture(name="unsupported")
def unsupported_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """An operating system, that cannot set the timings of TCP keepalive."""
    for name in (
        "TCP_KEEPIDLE",
        "TCP_KEEPALIVE",
        "TCP_KEEPINTVL",
        "TCP_KEEPCNT",
        "TCP_USER_TIMEOUT",
        "SIO_KEEPALIVE_VALS",
    ):
        monkeypatch.delattr(socket, name, raising=False)


class FakeSocket:  # pylint: disable=too-few-public-methods
    """Records the options, that are set."""

    def __init__(self, failing: tuple[int, ...] = ()) -> None:
        self.options: dict[tuple[int, int], int] = {}
        self.failing = failing

    def setsockopt(self, level: int, option: int, value: int) -> None:
        """Set an option, or fail, if it is not supported"""
        if option in self.failing:
            raise OSError(errno.ENOPROTOOPT, "Protocol not available")
        self.options[level, option] = value


# ----------------------------------------------------------------------------------------------------------------------
# The connection
# ----------------------------------------------------------------------------------------------------------------------
def test_properties() -> None:
    """The parameters of the connection can be read."""
    connection = IPConnection("localhost", 1234, timeout=3)
    assert (connection.hostname, connection.port, connection.endpoint) == ("localhost", 1234, "localhost:1234")
    assert str(connection) == "IPConnection(localhost:1234)"
    assert not connection.is_connected


def test_requests() -> None:
    """A request is answered. The connection can be closed and established again."""

    async def scenario() -> dict[int, Any] | None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            await connection.disconnect()
            await connection.connect()
            result = await connection.send_request({FunctionID.GET_DEVICE_TYPE: None}, response_expected=True)
            await connection.disconnect()
            with pytest.raises(NotConnectedError, match="Labnode IP connection not connected."):
                await connection.send_request({FunctionID.GET_DEVICE_TYPE: None})
            return result

    assert asyncio.run(scenario()) == {FunctionID.GET_DEVICE_TYPE.value: 1}


# ----------------------------------------------------------------------------------------------------------------------
# TCP keepalive of the operating system
# ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.skipif(not hasattr(socket, "TCP_KEEPIDLE"), reason="Linux only")
def test_keepalive_is_enabled_on_the_socket() -> None:
    """The options are set on the socket of the connection. Without other settings, the defaults are used."""

    async def scenario(**settings: Any) -> tuple[int, int, int, int, int]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port, **settings)
            await connection.connect()
            try:
                return options_of(connection)
            finally:
                await connection.disconnect()

    assert (DEFAULT_KEEPALIVE_IDLE, DEFAULT_KEEPALIVE_INTERVAL, DEFAULT_KEEPALIVE_COUNT) == (10, 5, 3)
    assert asyncio.run(scenario()) == (1, 10, 5, 3, 25000)
    assert asyncio.run(scenario(keepalive_idle=30, keepalive_interval=2.4, keepalive_count=7)) == (1, 30, 2, 7, 44000)


@pytest.mark.skipif(not hasattr(socket, "TCP_KEEPIDLE"), reason="Linux only")
def test_the_labnode_is_not_probed_if_the_operating_system_supports_keepalive() -> None:
    """The operating system takes care of the connection, so no requests are sent."""

    async def scenario() -> list[dict[int, Any]]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port, keepalive_idle=0.01)
            await connection.connect()
            await asyncio.sleep(0.1)
            assert connection.is_connected
            await connection.disconnect()
            return labnode.requests

    assert not asyncio.run(scenario())


def test_keepalive_on_linux(monkeypatch: pytest.MonkeyPatch, unsupported: None) -> None:
    """The operating system takes whole seconds. They are at least one second."""
    del unsupported
    monkeypatch.setattr(socket, "TCP_KEEPIDLE", 4, raising=False)
    monkeypatch.setattr(socket, "TCP_KEEPINTVL", 5, raising=False)
    monkeypatch.setattr(socket, "TCP_KEEPCNT", 6, raising=False)
    monkeypatch.setattr(socket, "TCP_USER_TIMEOUT", 18, raising=False)
    sock = FakeSocket()
    assert enable_tcp_keepalive(sock, 0.2, 1.6, 0)
    assert sock.options == {
        (socket.SOL_SOCKET, socket.SO_KEEPALIVE): 1,
        (socket.IPPROTO_TCP, 4): 1,
        (socket.IPPROTO_TCP, 5): 2,
        (socket.IPPROTO_TCP, 6): 1,
        # The data may stay unacknowledged as long as keepalive waits, in milliseconds of the rounded values
        (socket.IPPROTO_TCP, 18): 3000,
    }


def test_keepalive_on_macos(monkeypatch: pytest.MonkeyPatch, unsupported: None) -> None:
    """
    macOS calls the idle time TCP_KEEPALIVE. It has no TCP_USER_TIMEOUT, so data, that is not acknowledged, would be
    retransmitted for minutes. The probe of the application must detect it, so keepalive does not count as configured.
    """
    del unsupported
    monkeypatch.setattr(socket, "TCP_KEEPALIVE", 0x10, raising=False)
    monkeypatch.setattr(socket, "TCP_KEEPINTVL", 0x101, raising=False)
    monkeypatch.setattr(socket, "TCP_KEEPCNT", 0x102, raising=False)
    sock = FakeSocket()
    assert not enable_tcp_keepalive(sock, 10, 5, 3)
    assert sock.options == {
        (socket.SOL_SOCKET, socket.SO_KEEPALIVE): 1,
        (socket.IPPROTO_TCP, 0x10): 10,
        (socket.IPPROTO_TCP, 0x101): 5,
        (socket.IPPROTO_TCP, 0x102): 3,
    }


def test_keepalive_cannot_be_enabled() -> None:
    """Nothing else is tried, if the socket does not support keepalive at all."""
    sock = FakeSocket(failing=(socket.SO_KEEPALIVE,))
    assert not enable_tcp_keepalive(sock, 10, 5, 3)
    assert not sock.options


def test_an_option_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """The keepalive is enabled, but the operating system does not detect a dead peer in time."""
    monkeypatch.setattr(socket, "TCP_KEEPCNT", 0x102, raising=False)
    monkeypatch.delattr(socket, "SIO_KEEPALIVE_VALS", raising=False)
    sock = FakeSocket(failing=(0x102,))
    assert not enable_tcp_keepalive(sock, 10, 5, 3)
    assert sock.options[socket.SOL_SOCKET, socket.SO_KEEPALIVE] == 1


@pytest.mark.parametrize("error", [None, OSError(errno.EINVAL, "Invalid argument")])
def test_keepalive_on_old_windows(monkeypatch: pytest.MonkeyPatch, unsupported: None, error: OSError | None) -> None:
    """
    Windows before Windows 10 version 1709 sets the idle time and the interval in milliseconds with an ioctl. The number
    of probes cannot be set, so the connection probes the host as well. The socket of the connection is not closed.
    """
    del unsupported
    calls: list[tuple[int, Any]] = []
    detached: list[bool] = []
    real_detach = socket.socket.detach

    def ioctl(_sock: socket.socket, control: int, values: Any) -> None:
        calls.append((control, values))
        if error is not None:
            raise error

    def detach(sock: socket.socket) -> int:
        detached.append(True)
        return real_detach(sock)

    monkeypatch.setattr(socket, "SIO_KEEPALIVE_VALS", 0x98000004, raising=False)
    monkeypatch.setattr(socket.socket, "ioctl", ioctl, raising=False)
    monkeypatch.setattr(socket.socket, "detach", detach)
    with socket.socket() as sock:
        assert not enable_tcp_keepalive(sock, 10, 5.5, 3)
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) == 1
    assert calls == [(0x98000004, (1, 10000, 5500))]
    assert detached == [True]


def test_a_connection_timed_out_by_the_operating_system_is_closed(caplog: pytest.LogCaptureFixture) -> None:
    """
    TCP keepalive fails the socket with ETIMEDOUT. asyncio passes the error to the reader. The connection is closed, as
    if the Labnode had closed it, instead of trying to read from the failed socket again and again.
    """

    async def scenario() -> None:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            reader: asyncio.StreamReader = getattr(connection, "_Connection__reader")
            reader.set_exception(TimeoutError(errno.ETIMEDOUT, "Connection timed out"))
            await until(lambda: not connection.is_connected)
            await connection.disconnect()

    asyncio.run(scenario())
    assert "closed the connection" in caplog.text
    assert "Error while reading packet" not in caplog.text


# ----------------------------------------------------------------------------------------------------------------------
# The connection probes the Labnode, if the operating system cannot
# ----------------------------------------------------------------------------------------------------------------------
def test_an_idle_labnode_is_probed(unsupported: None, caplog: pytest.LogCaptureFixture) -> None:
    """The Labnode is asked for its API version. The connection stays open, while it answers."""
    del unsupported

    async def scenario() -> list[dict[int, Any]]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port, keepalive_idle=0.01)
            caplog.set_level(logging.DEBUG, f"{LOGGER}.ip_connection")  # The level is set when it is created
            await connection.connect()
            requests = await labnode.wait_for_requests(3)
            assert connection.is_connected
            await connection.disconnect()
            return requests[:3]

    assert asyncio.run(scenario()) == [PROBE] * 3
    assert "TCP keepalive cannot be fully configured for host '127.0.0.1:" in caplog.text


def test_a_labnode_without_a_socket_is_probed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transport, that does not expose its socket, cannot be configured."""
    get_extra_info = asyncio.StreamWriter.get_extra_info

    def without_socket(writer: asyncio.StreamWriter, name: str, default: Any = None) -> Any:
        return None if name == "socket" else get_extra_info(writer, name, default)

    monkeypatch.setattr(asyncio.StreamWriter, "get_extra_info", without_socket)

    async def scenario() -> dict[int, Any]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port, keepalive_idle=0.01)
            await connection.connect()
            requests = await labnode.wait_for_requests(1)
            await connection.disconnect()
            return requests[0]

    assert asyncio.run(scenario()) == PROBE


def test_a_labnode_that_sends_data_is_not_probed(unsupported: None) -> None:
    """The replies show, that the Labnode is alive. It is only probed, once it is quiet."""
    del unsupported

    async def scenario() -> list[dict[int, Any]]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port, keepalive_idle=0.2)
            await connection.connect()
            for _ in range(20):
                await connection.send_request({FunctionID.GET_DEVICE_TYPE: None}, response_expected=True)
                await asyncio.sleep(0.02)
            assert PROBE not in labnode.requests
            requests = await labnode.wait_for_requests(21)
            await connection.disconnect()
            return requests

    assert asyncio.run(scenario())[20] == PROBE


def test_a_dead_labnode_is_detected_by_the_probe(unsupported: None, caplog: pytest.LogCaptureFixture) -> None:
    """
    The Labnode does not answer the probe within `keepalive_interval` * `keepalive_count`. The connection is closed, as
    if the Labnode had closed it: Pending requests fail and the connection can be established again.
    """
    del unsupported

    async def scenario() -> None:
        async with FakeLabnode(responder=None) as labnode:  # It does not answer anything, like a Labnode that is gone
            connection = IPConnection(
                HOST, labnode.port, timeout=10, keepalive_idle=0.05, keepalive_interval=0.01, keepalive_count=3
            )
            await connection.connect()
            request = asyncio.create_task(
                connection.send_request({FunctionID.GET_DEVICE_TYPE: None}, response_expected=True)
            )
            with pytest.raises(ConnectionError, match="closed"):
                async with asyncio.timeout(2):
                    await request
            assert not connection.is_connected
            with pytest.raises(NotConnectedError):
                await connection.send_request({FunctionID.GET_DEVICE_TYPE: None})
            await connection.connect()
            assert connection.is_connected
            await connection.disconnect()

    asyncio.run(scenario())
    assert "did not answer the probe" in caplog.text


def test_the_probe_stops_if_the_connection_is_closed(unsupported: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """The connection was lost, before the probe was sent. The probe leaves it to the main loop to clean up."""
    del unsupported

    async def scenario() -> tuple[list[dict[int, Any]], bool]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port, keepalive_idle=0.05)
            await connection.connect()
            await until(lambda: len(tasks_of(connection)) == 2)  # The main loop has started the probe
            main_loop, probe = task_of(connection, "main loop"), task_of(connection, "probe")
            with monkeypatch.context() as patch:
                # The transport is closing
                patch.setattr(IPConnection, "is_connected", property(lambda self: False))
                async with asyncio.timeout(1):
                    await probe
            assert not main_loop.done()
            await connection.disconnect()
            return labnode.requests, main_loop.cancelled()

    assert asyncio.run(scenario()) == ([], True)


def test_the_probe_is_cancelled_when_disconnecting(unsupported: None) -> None:
    """No task is left behind."""
    del unsupported

    async def scenario() -> list[asyncio.Task]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            await until(lambda: len(tasks_of(connection)) == 2)  # The main loop has started the probe
            tasks = list(tasks_of(connection))  # The main loop and the probe
            await connection.disconnect()
            return tasks

    tasks = asyncio.run(scenario())
    assert len(tasks) == 2
    assert all(task.cancelled() for task in tasks)


def test_the_probe_is_cancelled_if_the_labnode_closes_the_connection(unsupported: None) -> None:
    """The main loop stops the probe, when it closes the connection."""
    del unsupported

    async def scenario() -> list[asyncio.Task]:
        async with FakeLabnode() as labnode:
            connection = IPConnection(HOST, labnode.port)
            await connection.connect()
            await until(lambda: len(tasks_of(connection)) == 2)  # The main loop has started the probe
            main_loop, probe = task_of(connection, "main loop"), task_of(connection, "probe")
            reader: asyncio.StreamReader = getattr(connection, "_Connection__reader")
            reader.feed_eof()  # The Labnode closed the connection
            await until(lambda: not tasks_of(connection))
            assert not connection.is_connected
            return [main_loop, probe]

    main_loop, probe = asyncio.run(scenario())
    assert not main_loop.cancelled()  # It has ended
    assert probe.cancelled()


def test_an_unexpected_error_of_the_probe_closes_the_connection(
    unsupported: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """
    The task group cancels the main loop. The error is logged and the connection is closed, as if the Labnode had closed
    it: Pending requests fail, no task is left behind and the connection can be established again.
    """
    del unsupported

    async def broken_probe(_connection: Connection, _idle: float, _timeout: float) -> None:
        await asyncio.sleep(0.01)
        raise RuntimeError("The probe is broken")

    async def scenario() -> None:
        async with FakeLabnode(responder=None) as labnode:
            connection = IPConnection(HOST, labnode.port, timeout=10)
            with monkeypatch.context() as patch:
                patch.setattr(Connection, "_Connection__probe_loop", broken_probe)
                await connection.connect()
                request = asyncio.create_task(connection.send_request(QUERY, response_expected=True))
                with pytest.raises(ConnectionError, match="closed"):
                    async with asyncio.timeout(2):
                        await request
            assert not connection.is_connected
            await until(lambda: not tasks_of(connection) and main_task_of(connection) is None)
            await connection.connect()
            assert connection.is_connected
            await connection.disconnect()

    asyncio.run(scenario())
    gc.collect()  # A task exception, that was never retrieved, is logged, when the task is collected
    assert "Unexpected error in the connection to '127.0.0.1:" in caplog.text
    assert "The probe is broken" in caplog.text
    assert "never retrieved" not in caplog.text
