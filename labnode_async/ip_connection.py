# ##### BEGIN GPL LICENSE BLOCK #####
#
# Copyright (C) 2022  Patrick Baus
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# ##### END GPL LICENSE BLOCK #####
"""The ip connection module for all Labnodes"""

import asyncio
import logging
import socket
from typing import Any

from .connection import Connection, NotConnectedError
from .devices import FunctionID

DEFAULT_KEEPALIVE_IDLE = 10.0  # in seconds, the time without data, before the first keepalive probe is sent
DEFAULT_KEEPALIVE_INTERVAL = 5.0  # in seconds, the time between two unanswered keepalive probes
DEFAULT_KEEPALIVE_COUNT = 3  # The number of unanswered keepalive probes, after which the connection is dead


def enable_tcp_keepalive(sock: Any, idle: float, interval: float, count: int) -> bool:
    """
    Enable TCP keepalive on a socket, so that the operating system detects a host that vanished without closing the
    connection, e.g. after a power loss or if the cable was pulled. Without it, an idle connection looks healthy
    forever. The connection is declared dead after `idle` + `count` * `interval` seconds without an answer and the
    socket fails with ETIMEDOUT.

    Keepalive only probes an idle connection. If data was sent, but is not acknowledged, because the host vanished in
    the meantime, the operating system retransmits it instead, for about 15 minutes on Linux. TCP_USER_TIMEOUT limits
    the time data may remain unacknowledged to the same `idle` + `count` * `interval` seconds. On Linux, it also
    decides when keepalive gives up, once it is set, so both give up at the same time. It also applies to a host that
    accepts no more data, because it stopped reading.

    Parameters
    ----------
    sock: socket.socket or asyncio.trsock.TransportSocket
        The socket of the connection
    idle: float
        The time in seconds without data, before the first probe is sent
    interval: float
        The time in seconds between two unanswered probes
    count: int
        The number of unanswered probes, after which the connection is dead

    Returns
    -------
    bool
        True, if keepalive was enabled and the idle time, the interval, the count and the user timeout were all set.
        If False, the operating system does not detect a dead peer in time on its own, whether the connection is idle
        or not.
    """
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except OSError:
        return False
    # macOS calls the idle time TCP_KEEPALIVE. The values are whole seconds, the user timeout is in milliseconds.
    idle_seconds, interval_seconds, count = max(1, round(idle)), max(1, round(interval)), max(1, count)
    options = (
        (getattr(socket, "TCP_KEEPIDLE", getattr(socket, "TCP_KEEPALIVE", None)), idle_seconds),
        (getattr(socket, "TCP_KEEPINTVL", None), interval_seconds),
        (getattr(socket, "TCP_KEEPCNT", None), count),
        # Only available on Linux. Without it, unacknowledged data is only detected by the probe of the application.
        (getattr(socket, "TCP_USER_TIMEOUT", None), (idle_seconds + interval_seconds * count) * 1000),
    )
    configured = True
    for option, value in options:
        try:
            if option is None:
                raise OSError("Not supported by the operating system")
            sock.setsockopt(socket.IPPROTO_TCP, option, value)
        except OSError:
            configured = False
    if not configured and hasattr(socket, "SIO_KEEPALIVE_VALS"):
        # Windows before Windows 10 version 1709 only sets the idle time and the interval, in milliseconds, with an
        # ioctl. The number of probes is fixed by the operating system, so it does not count as configured. The
        # TransportSocket of asyncio does not offer ioctl(), so it is called on a socket object, that shares the handle.
        raw_socket = socket.socket(fileno=sock.fileno())
        try:
            raw_socket.ioctl(  # type: ignore[attr-defined]  # Only available on Windows
                socket.SIO_KEEPALIVE_VALS, (1, round(idle * 1000), round(interval * 1000))
            )
        except OSError:
            pass
        finally:
            raw_socket.detach()  # Do not close the socket of the connection
    return configured


class IPConnection(Connection):
    """
    The ip connection is one of the two types of connections supported by the labnodes. See :class:`~SerialConnection`
    for the other option.
    """

    @property
    def hostname(self) -> str:
        """The hostname of the connection"""
        return self.__host[0]

    @property
    def port(self) -> int:
        """The port used by the connection"""
        return self.__host[1]

    @property
    def endpoint(self) -> str:
        """A string representation of the connection properties"""
        return f"{self.hostname}:{self.port}"

    def __init__(  # pylint: disable=too-many-arguments  # The keepalive settings are keyword-only
        self,
        hostname: str,
        port: int = 4223,
        timeout: float = 2.5,
        *,
        keepalive_idle: float = DEFAULT_KEEPALIVE_IDLE,
        keepalive_interval: float = DEFAULT_KEEPALIVE_INTERVAL,
        keepalive_count: int = DEFAULT_KEEPALIVE_COUNT,
    ) -> None:
        """
        Parameters
        ----------
        hostname: str
            The hostname or IP of the ethernet endpoint
        port: int
            port of the endpoint
        timeout: float
            the timeout in seconds used when making queries or connection attempts
        keepalive_idle: float
            The time in seconds without data from the Labnode, before it is probed. A Labnode that vanished without
            closing the connection, e.g. after a power loss, is detected after `keepalive_idle` + `keepalive_interval`
            * `keepalive_count` seconds. This also applies to a request, that was sent, but not acknowledged by the
            Labnode, which waits for the same time at most. The connection is then closed, as if the Labnode had closed
            it.
        keepalive_interval: float
            The time in seconds between two unanswered probes
        keepalive_count: int
            The number of unanswered probes, after which the Labnode is considered dead
        """
        super().__init__(timeout)
        self.__host: tuple[str, int] = hostname, port
        self.__keepalive = keepalive_idle, keepalive_interval, keepalive_count
        self.__logger = logging.getLogger(__name__)
        self.__logger.setLevel(logging.ERROR)  # Only log really important messages

    def __str__(self) -> str:
        return f"IPConnection({self.hostname}:{self.port})"

    async def send_request(
        self, data: dict[FunctionID | int, Any], response_expected: bool = False
    ) -> dict[int, Any] | None:
        """
        Send a request to the Labnode. The data is a dictionary with :class:`~FunctionID` keys and the appropriate
        parameters as values.

        Parameters
        ----------
        data: dict
            The dictionary with the requests.
        response_expected: bool
            Must be true if this is a query or if an ACK is requested

        Returns
        -------
        dict
            A dictionary with results and/or ACKs. They dictionary keys are the FunctionIDs of the request.
        """
        try:
            return await super().send_request(data, response_expected)
        except NotConnectedError:
            # reraise with different message
            raise NotConnectedError("Labnode IP connection not connected.") from None

    async def connect(self) -> None:
        """
        Connect to the Labnode using an ip connection and start the connection listener. If the context manager is not
        used, call this function first. If the connection is already up, it will return immediately.
        """
        async with self._connect_lock:
            if self.is_connected:
                return
            await self._wait_for_teardown()  # of a connection, that was lost

            # A timeout of None waits until the connection is established
            async with asyncio.timeout(self.timeout):
                reader, writer = await asyncio.open_connection(*self.__host)
            self.__logger.info("Labnode IP connection established to host '%s:%i'", *self.__host)

            # Detect a Labnode, that vanished without closing the connection. Let the operating system do it, if it can.
            probe = None
            sock = writer.get_extra_info("socket")
            if sock is None or not enable_tcp_keepalive(sock, *self.__keepalive):
                self.__logger.info(
                    "TCP keepalive cannot be fully configured for host '%s:%i', probing the host instead.", *self.__host
                )
                idle, interval, count = self.__keepalive
                probe = idle, interval * count
            await super()._connect(reader, writer, probe)
