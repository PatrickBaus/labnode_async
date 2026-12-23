"""
Tests of the PID controller, if the Labnode cannot parse a request.
"""

from typing import Any

import pytest

from labnode_async.devices import PidFunctionID
from labnode_async.errors import InvalidFormatError

from .test_pid_controller import call

# The Labnode throws away the request, so the reply does not contain the function id, that was requested
INVALID_FORMAT = {PidFunctionID.INVALID_FORMAT.value: None}


@pytest.mark.parametrize(
    "method, kwargs, message",
    [
        ("set_lower_output_limit", {"limit": "a"}, "Invalid limit"),
        ("set_upper_output_limit", {"limit": "a"}, "Invalid limit"),
        ("set_kp", {"kp": 1}, "Invalid PID constant"),
        ("set_ki", {"ki": 1, "config_id": 1}, "Invalid PID constant"),
        ("set_kd", {"kd": 1}, "Invalid PID constant"),
        ("set_setpoint", {"value": 1}, "Invalid setpoint"),
        ("set_setpoint", {"value": 1, "config_id": 1}, "Invalid setpoint"),
        ("set_secondary_config", {"config_id": 1}, "Invalid configuration set. Use either 0 or 1."),
        ("set_secondary_pid_update_interval", {"value": 1}, "Invalid update interval"),
        ("set_serial", {"serial": 2**32}, "Invalid serial number"),
    ],
)
def test_an_invalid_value_is_rejected(method: str, kwargs: dict[str, Any], message: str) -> None:
    """The setters, that take a number, report a value, that the Labnode cannot parse, as a ValueError."""
    with pytest.raises(ValueError, match=message):
        call(method, kwargs, reply=INVALID_FORMAT)


@pytest.mark.parametrize(
    "method, kwargs",
    [("set_enabled", {"enabled": True}), ("is_enabled", {}), ("set_input", {"value": 1, "return_output": True})],
)
def test_an_invalid_format_is_reported(method: str, kwargs: dict[str, Any]) -> None:
    """All other functions raise an InvalidFormatError."""
    with pytest.raises(InvalidFormatError, match="Invalid data format. Check the datatype"):
        call(method, kwargs, reply=INVALID_FORMAT)
