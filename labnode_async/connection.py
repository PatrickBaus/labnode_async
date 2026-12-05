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
"""All basic classes for connection can be found here"""

import asyncio
import errno
import logging
from asyncio import StreamReader, StreamWriter
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Any, cast

import cbor2 as cbor

# All messages are COBS encoded, while the data is serialized using the CBOR protocol
from cobs import cobs

from .device_factory import device_factory
from .devices import DeviceIdentifier, FunctionID
from .labnode import Labnode


class NotConnectedError(ConnectionError):
    """
    Raised if there is no connection
    """


class Connection:  # pylint: disable=too-many-instance-attributes
    """The base connection used for all Labnode connections."""

    _SEPARATOR = b"\x00"

    @property
    def timeout(self) -> float:
        """The timeout in seconds for async operations."""
        return self.__timeout

    @timeout.setter
    def timeout(self, value: float) -> None:
        self.__timeout = None if value is None else abs(float(value))

    @property
    def is_connected(self) -> bool:
        """*True* if the connection is established."""
        return self.__writer is not None and not self.__writer.is_closing()

    @property
    def endpoint(self) -> str:
        """A string representation of the connection endpoint."""
        raise NotImplementedError

    def __init__(self, timeout: float = 2.5) -> None:
        """
        Parameters
        ----------
        timeout: float
            the timeout in seconds used when making queries or connection attempts
        """
        # The task, that runs the main loop and owns the task group of the probe
        self.__main_task: asyncio.Task | None = None
        self.__last_received = 0.0  # The time of the event loop, when the last packet was received
        self.__reader: asyncio.StreamReader | None = None
        self.__writer: asyncio.StreamWriter | None = None
        self.__request_id_queue: asyncio.Queue[int] = asyncio.Queue(maxsize=24)
        # Initialize the sequence numbers used.
        # The maximum sequence number is a uint8_t. That means 255.
        # We only use the range of 0 to 23, because that requires only
        # one byte when CBOR encoded
        for i in range(24):
            self.__request_id_queue.put_nowait(i)

        self.timeout = timeout
        self._read_lock = asyncio.Lock()  # We need to lock the asyncio stream reader
        # Only one coroutine may connect at a time. This must not be the read lock, because that one is held by the
        # main loop, while it waits for data.
        self._connect_lock = asyncio.Lock()
        self.__pending_requests: dict[int, asyncio.Future] = {}

        self.__logger = logging.getLogger(__name__)
        self.__logger.setLevel(logging.ERROR)  # Only log really important messages

    async def __aenter__(self) -> Labnode:
        """
        Connect to the Labnode and automatically enumerate it.

        Returns
        -------
        Labnode
            Device of the Labnode family
        """
        await self.connect()
        try:
            return await self._get_device()
        except BaseException as exc:
            # __aexit__() is not called, if __aenter__() fails, so the connection would stay open
            await self.__aexit__(type(exc), exc, exc.__traceback__)
            raise

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        await self.disconnect()

    def __encode_data(self, data: bytes) -> bytes:
        """
        Encode a bytestring using the COBS encoder.

        Parameters
        ----------
        data: bytes
            The bytestring to be encoded
        Returns
        -------
        bytes
            The encoded bytestring
        """
        self.__logger.debug("Encoding data with COBS: %s", data.hex())
        return cobs.encode(data) + self._SEPARATOR

    @staticmethod
    def __decode_data(data: bytes) -> bytes:
        """
        Decode the data using the COBS decoder.

        Parameters
        ----------
        data: bytes
            The encoded data

        Returns
        -------
        bytes
            The decoded bytestring
        """
        return cobs.decode(data[:-1])  # Strip the separator

    async def get_device_id(self) -> tuple[DeviceIdentifier, tuple[int, int, int]]:
        """
        Query the Labnode for its device id and the version of its API implementation.

        Returns
        -------
        Tuple of DeviceIdentifier and tuple of int
            The Device id and the api version
        """
        self.__logger.debug("Getting device type")
        result = await self.send_request(
            data={
                FunctionID.GET_DEVICE_TYPE: None,
                FunctionID.GET_API_VERSION: None,
            },
            response_expected=True,
        )
        try:
            assert result is not None
            api_version = cast(tuple[int, int, int], tuple(result[FunctionID.GET_API_VERSION]))
            return DeviceIdentifier(result[FunctionID.GET_DEVICE_TYPE]), api_version
        except KeyError:
            self.__logger.error("Got invalid reply for device id request: %s", result)
            raise

    async def _get_device(self) -> Labnode:
        """
        Autodiscover the device by querying its id and then producing the corresponding device class.

        Returns
        -------
        Labnode
            The Labnode object representing the device
        """
        device_id, api_version = await self.get_device_id()
        return device_factory.get(device_id, self, api_version=api_version)

    async def connect(self) -> None:
        """
        Connect to the Labnode and start the connection listener.
        """
        raise NotImplementedError

    async def _connect(
        self, reader: StreamReader, writer: StreamWriter, probe: tuple[float, float] | None = None
    ) -> None:
        """
        Starts the data producer tasks when given the StreamReader/Writer.

        Parameters
        ----------
        reader: StreamReader
            The reader interface of the connection
        writer: StreamWriter
            The writer interface of the connection
        probe: tuple of float, optional
            If given, probe the Labnode, if it was idle for `probe[0]` seconds. This is the fallback for operating
            systems, that do not support TCP keepalive with custom timings or TCP_USER_TIMEOUT. If the probe is not
            answered within `probe[1]` seconds, the Labnode is gone and the connection is closed, as if the remote
            endpoint had closed it. The Labnode is idle, if nothing was received, so this also detects a Labnode, that
            vanished while a request was waiting for its answer.
        """
        self.__reader, self.__writer = reader, writer

        self.__last_received = asyncio.get_running_loop().time()
        main_task = asyncio.create_task(self.__run(probe), name=f"{self} main loop")
        self.__main_task = main_task
        # Do not keep the task of a connection, that was closed by the remote endpoint
        main_task.add_done_callback(self.__forget_main_task)

    def __forget_main_task(self, task: asyncio.Task) -> None:
        if self.__main_task is task:  # It is not the task of a new connection
            self.__main_task = None

    async def __run(self, probe: tuple[float, float] | None) -> None:
        """
        The main task of the connection. It runs the main loop and owns the task group, that runs the probe. The main
        loop ends, if the remote endpoint closes the connection, or if the probe finds the Labnode gone, then the probe
        is cancelled. Both are cancelled, if this task is cancelled by disconnect(). If either fails, the task group
        cancels the other one. In all cases, the connection is closed, once both are done.

        Parameters
        ----------
        probe: tuple of float or None
            The idle time and the timeout of the probe, if the Labnode is probed. See _connect().
        """
        try:
            async with asyncio.TaskGroup() as task_group:
                probe_task = None
                if probe is not None:
                    probe_task = task_group.create_task(self.__probe_loop(*probe), name=f"{self} probe")
                try:
                    await self.__main_loop()
                finally:
                    if probe_task is not None:
                        probe_task.cancel()  # The probe is useless, once the connection is gone
        except* Exception:  # pylint: disable=broad-exception-caught  # Nobody else would see the error
            self.__logger.exception("Unexpected error in the connection to '%s'. Closing it.", self.endpoint)
        finally:
            try:
                await self.__close_transport()
            except Exception:  # pylint: disable=broad-exception-caught
                if cast(asyncio.Task, asyncio.current_task()).cancelling():
                    raise  # disconnect() is waiting for the result and raises the error
                # The connection was lost and nobody waits for the result
                self.__logger.exception("Error while closing the connection to '%s'.", self.endpoint)

    async def _wait_for_teardown(self) -> None:
        """
        Wait until a connection, that is being closed, is gone. A connection, that was lost, is no longer connected, but
        its main task is still closing the transport. A new connection must not be established before that is done,
        because the main task would close the new connection instead.
        """
        main_task = self.__main_task
        if main_task is not None:
            await asyncio.wait([main_task])

    async def __probe_loop(self, idle: float, timeout: float) -> None:
        loop = asyncio.get_running_loop()
        while "connected":
            idle_for = loop.time() - self.__last_received
            if idle_for < idle:
                await asyncio.sleep(idle - idle_for)
                continue
            self.__logger.debug("Probing the idle Labnode at '%s'", self.endpoint)
            try:
                # A harmless query. A single request suffices, because TCP retransmits it, if it is lost.
                await self.__send_request({FunctionID.GET_API_VERSION: None}, True, timeout)
            except TimeoutError:
                self.__logger.error(
                    "The Labnode at '%s' did not answer the probe. Closing the connection.", self.endpoint
                )
                assert self.__writer is not None  # The connection is still open, because the request timed out
                # The reader sees the end of the stream, so the main loop closes the connection as usual
                self.__writer.transport.abort()
                return
            except ConnectionError:
                return  # The connection was closed in the meantime

    async def send_request(
        self, data: dict[FunctionID | int, Any], response_expected: bool = False
    ) -> dict[int, Any] | None:
        """
        Send a request to the Labnode.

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
        return await self.__send_request(data, response_expected, self.__timeout)

    async def __send_request(
        self, data: dict[FunctionID | int, Any], response_expected: bool, timeout: float | None
    ) -> dict[int, Any] | None:
        if not self.is_connected:
            raise NotConnectedError("Not connected")

        # If we are waiting for a response, send the request, then pass on the response as a future
        request_id = await self.__request_id_queue.get()
        self.__request_id_queue.task_done()
        try:
            if not self.is_connected:
                # The connection was closed, while waiting for a free request id
                raise NotConnectedError("Not connected")
            assert self.__writer is not None  # Tell the type checker, what self.is_connected has checked
            data = {**data, FunctionID.REQUEST_ID: request_id}  # Do not modify the dictionary of the caller
            self.__logger.debug("Sending data: %(payload)s", {"payload": data})
            request = self.__encode_data(cbor.dumps(data))
            self.__logger.debug("Sending request: %(payload)s", {"payload": request})
            self.__writer.write(request)
            if response_expected:
                self.__logger.debug("Waiting for reply for request number %(request_id)s.", {"request_id": request_id})
                # The future will be resolved by the main_loop() and __process_packet()
                self.__pending_requests[request_id] = asyncio.Future()
                try:
                    # A timeout of None waits until the request is done
                    async with asyncio.timeout(timeout):
                        response = await self.__pending_requests[request_id]
                finally:
                    # Cleanup. Note: The request_id, might not be in the dict anymore, because
                    # if the remote endpoint shuts down the connection, __close_transport() is called,
                    # which clears all pending requests.
                    self.__pending_requests.pop(request_id, None)
                self.__logger.debug(
                    "Got reply for request number %(request_id)s: %(response)s",
                    {"request_id": request_id, "response": response},
                )
                # strip the request id, because we have added it, and the result should be transparent
                del response[FunctionID.REQUEST_ID]
                return response
                # TODO: Raise invalid command errors (252)
            return None
        finally:
            # Return the sequence number
            self.__request_id_queue.put_nowait(request_id)

    async def __read_packets(self) -> AsyncIterator[dict[int, Any]]:
        """
        Read data from the connection.

        Yields
        -------
        dict
            A dictionary with int keys, that contains the reply of the Labnode
        """
        while "loop not cancelled":
            try:
                # We need to lock the stream reader, because only one coroutine is allowed to read data
                async with self._read_lock:
                    # Always true, because the function is only called by __main_loop()
                    assert self.__reader is not None
                    try:
                        data = await self.__reader.readuntil(self._SEPARATOR)
                    except asyncio.LimitOverrunError as exc:
                        # The packet is larger than the buffer of the reader. It stays in the buffer, so it must be
                        # dropped, or else the same error is raised again and again and no more packets are read.
                        self.__logger.error(
                            "Dropping %i bytes of an oversized packet from '%s'.", exc.consumed, self.endpoint
                        )
                        await self.__reader.readexactly(exc.consumed)
                        continue
                self.__last_received = asyncio.get_running_loop().time()
                self.__logger.debug("Received COBS encoded data: %(data)s", {"data": data.hex()})
                data = self.__decode_data(data)
                self.__logger.debug("Unpacked CBOR encoded data: %(data)s", {"data": data.hex()})
                result = cbor.loads(data)
                self.__logger.debug("Decoded received data: %(result)s", {"result": result})

                # TODO: Add some pydantic type checking here
                yield result
            except (asyncio.exceptions.IncompleteReadError, OSError):
                # the remote endpoint closed the connection, or the TCP keepalive of the operating system failed the
                # socket with ETIMEDOUT, because the remote endpoint vanished
                self.__logger.error(
                    "Labnode serial connection: The remote endpoint '%s' closed the connection.", self.endpoint
                )
                break  # terminate the connection
            except cobs.DecodeError as exp:
                # raised by `self.__decode_data()`
                self.__logger.error("Cobs decode error: %s, Data was '%s'", exp, data.hex())
                await asyncio.sleep(0.01)
            except Exception:  # We parse undefined content from an external source pylint: disable=broad-except
                # TODO: Add explicit error handling for CBOR
                self.__logger.exception("Error while reading packet.")
                await asyncio.sleep(0.1)

    async def __process_packet(self, data: dict[int, Any]) -> None:
        try:
            request_id: int = cast(int, data.get(FunctionID.REQUEST_ID))
        except AttributeError:
            self.__logger.error("Received invalid data: %(data)s", {"data": data})
        else:
            try:
                # Get the future and mark it as done
                future = self.__pending_requests[request_id]
                # The future is done, if it was cancelled, or if the Labnode sent a second reply to the same request
                if not future.done():
                    # TODO: Check for invalid commands and raise errors
                    future.set_result(data)
            except (KeyError, TypeError):
                # Drop the packet, because it is not our sequence number. A TypeError is raised if the request id is
                # not hashable, e.g. a list.
                pass

    async def __main_loop(self) -> None:
        """
        This loops reads data from the connection and forwards it to the waiters (Futures). It ends, when the remote
        endpoint closes the connection.
        """
        async for packet in self.__read_packets():
            # Read packets from the socket and process them.
            await self.__process_packet(packet)

    async def disconnect(self) -> None:
        """
        Closes the connection. Returns early if the connection is not up.
        """
        if not self.is_connected:
            # The connection might have been lost and is still being closed
            await self._wait_for_teardown()
            return
        # Cancel the main task. Its task group cancels the probe, then it shuts down the transport via
        # __close_transport().
        main_task = self.__main_task
        assert main_task is not None  # The main task is started, when the connection is established
        main_task.cancel()
        try:
            # gather() returns the error, instead of raising it, so the transport is closed below in any case. If this
            # coroutine is cancelled, it still waits until the main task is done.
            result = (await asyncio.gather(main_task, return_exceptions=True))[0]
        finally:
            if self.__writer is not None:
                # The main task was cancelled before it started, so it could not close the transport
                await self.__close_transport()
        if isinstance(result, Exception):
            raise result  # The transport could not be closed

    async def __close_transport(self) -> None:
        # Flush data
        try:
            # This assertion is always true, because the function is only called by the main task, which is started
            # after self.__writer is assigned, or by disconnect(), if the connection is up.
            writer = self.__writer
            assert writer is not None
            try:
                if writer.can_write_eof():
                    writer.write_eof()
                await writer.drain()
            finally:
                # Always close the transport, even if the data cannot be flushed, or else the socket is leaked
                writer.close()
            await writer.wait_closed()
        except ConnectionError:
            # Ignore connection related errors, because we are dropping the connection anyway
            pass
        except OSError as exc:
            if exc.errno in (errno.ENOTCONN, errno.ETIMEDOUT):
                # Socket is no longer connected, so we can't send the EOF. ETIMEDOUT is raised, if the TCP keepalive
                # of the operating system has declared the remote endpoint dead.
                pass
            else:
                raise
        finally:
            self.__writer, self.__reader = None, None
            # Cancel all pending requests, that have not been resolved
            for _, future in self.__pending_requests.items():
                if not future.done():
                    future.set_exception(ConnectionError(f"Connection to '{self.endpoint}' closed."))
            self.__pending_requests = {}
