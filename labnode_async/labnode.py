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
"""The abstract base class for all labnodes"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import IntEnum
from typing import TYPE_CHECKING, Any
from uuid import UUID

from labnode_async.devices import FunctionID

if TYPE_CHECKING:
    from labnode_async.connection import Connection
    from labnode_async.devices import DeviceIdentifier


class Labnode(ABC):
    """
    The labnode base class used by all Labnode devices
    """

    @classmethod
    @abstractmethod
    def device_identifier(cls) -> DeviceIdentifier:
        """
        Returns
        -------
        DeviceIdentifier
            The device identifier version of the device
        """

    @classmethod
    @abstractmethod
    def device_name(cls) -> str:
        """
        Returns
        -------
        str
            The human-readable name of the device type, e.g. "PID Controller"
        """

    @classmethod
    def function_ids(cls) -> type[IntEnum]:
        """
        Returns
        -------
        type[IntEnum]
            The function ids of the device type. The getters (``GET_*``) are the values, that can be read with
            ``get_by_function_id()``. Device classes return their own enum, by default it is ``FunctionID``, the
            function ids every Labnode supports.
        """
        return FunctionID

    @property
    def api_version(self) -> tuple[int, int, int]:
        """
        The API version used by the device to communicate. The style is
        `semantic versioning <https://semver.org/spec/v2.0.0.html>`_.

        Returns
        -------
        tuple of int
            The API version used by the device to communicate
        """
        return self.__api_version

    @property
    def connection(self) -> Connection:
        """
        Returns
        -------
        Connection
            The ip or serial connection used by the device
        """
        return self.__connection

    def __init__(self, connection: Connection, api_version: tuple[int, int, int]) -> None:
        self.__api_version = api_version
        self.__connection = connection

    @abstractmethod
    async def get_software_version(self) -> tuple[int, int, int]:
        """
        Returns
        -------
        tuple
            The firmware version of the device
        """

    @abstractmethod
    async def get_hardware_version(self) -> tuple[int, int, int]:
        """
        Returns
        -------
        tuple
            The hardware version of the device
        """

    @abstractmethod
    async def get_serial(self) -> int:
        """
        Returns
        -------
        int
            The serial number of the device
        """

    @abstractmethod
    async def get_uuid(self) -> UUID:
        """
        Returns
        -------
        UUID
            The universally unique identifier of the node
        """

    @abstractmethod
    async def get_by_function_id(self, *, function_id: int) -> Any:
        """
        Query a value by function id, instead of calling the named function.

        Parameters
        ----------
        function_id: int
            The function to query

        Returns
        -------
        Any
            The result of the query.
        """

    async def set_uuid(self, *, uuid: UUID) -> None:
        """
        Set the universally unique identifier of the node

        Parameters
        ----------
        uuid: UUID
            The universally unique identifier of the node
        """
