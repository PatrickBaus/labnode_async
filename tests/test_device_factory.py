"""
Tests of the device factory, that creates the device from its device id.
"""

from typing import Any, cast

import pytest

from labnode_async import PidController
from labnode_async.device_factory import DeviceFactory, device_factory
from labnode_async.devices import DeviceIdentifier


def test_the_pid_controller_is_registered() -> None:
    """The arguments are passed on to the device."""
    connection = cast(Any, object())
    device = device_factory.get(DeviceIdentifier.PID, connection, api_version=(0, 12, 0))
    assert isinstance(device, PidController)
    assert device.connection is connection
    assert device.api_version == (0, 12, 0)


def test_an_unknown_device_is_rejected() -> None:
    """Nothing is registered with a new factory."""
    with pytest.raises(ValueError, match="No device available for id 0"):
        DeviceFactory().get(DeviceIdentifier.PID, cast(Any, object()))


def test_register_returns_the_device_class() -> None:
    """register() returns the class, so it can be used as a class decorator, and the factory creates it."""
    factory = DeviceFactory()

    @factory.register
    class CustomPidController(PidController):  # pylint: disable=too-many-ancestors
        """A device class registered with the decorator."""

    assert CustomPidController.__name__ == "CustomPidController"
    device = factory.get(DeviceIdentifier.PID, cast(Any, object()), api_version=(0, 12, 0))
    assert isinstance(device, CustomPidController)
