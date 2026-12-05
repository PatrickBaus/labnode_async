"""
Tests of the PID controller, if the Labnode cannot parse a request.
"""

from __future__ import annotations

from typing import Any

import pytest

from labnode_async.devices import PidFunctionID
from labnode_async.errors import InvalidFormatError

from .test_pid_controller import call

# The Labnode throws away the request, so the reply does not contain the function id, that was requested
INVALID_FORMAT = {PidFunctionID.INVALID_FORMAT.value: None}


@pytest.mark.parametrize(
    "method, args, message",
    [
        ("set_lower_output_limit", ("a",), "Invalid limit"),
        ("set_upper_output_limit", ("a",), "Invalid limit"),
        ("set_kp", (1,), "Invalid PID constant"),
        ("set_ki", (1, 1), "Invalid PID constant"),
        ("set_kd", (1,), "Invalid PID constant"),
        ("set_setpoint", (1,), "Invalid setpoint"),
        ("set_setpoint", (1, 1), "Invalid setpoint"),
        ("set_secondary_config", (1,), "Invalid configuration set. Use either 0 or 1."),
        ("set_secondary_pid_update_interval", (1,), "Invalid update interval"),
        ("set_serial", (2**32,), "Invalid serial number"),
    ],
)
def test_an_invalid_value_is_rejected(method: str, args: tuple[Any, ...], message: str) -> None:
    """The setters, that take a number, report a value, that the Labnode cannot parse, as a ValueError."""
    with pytest.raises(ValueError, match=message):
        call(method, *args, reply=INVALID_FORMAT)


@pytest.mark.parametrize("method, args", [("set_enabled", (True,)), ("is_enabled", ()), ("set_input", (1, True))])
def test_an_invalid_format_is_reported(method: str, args: tuple[Any, ...]) -> None:
    """All other functions raise an InvalidFormatError."""
    with pytest.raises(InvalidFormatError, match="Invalid data format. Check the datatype"):
        call(method, *args, reply=INVALID_FORMAT)
