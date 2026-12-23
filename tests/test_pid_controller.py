"""
Tests of the PID controller. They use a connection, that records the requests and answers them like a Labnode.
"""

import asyncio
import inspect
import warnings
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from labnode_async import FeedbackDirection, PidController
from labnode_async.devices import DeviceIdentifier, ErrorCode, PidFunctionID
from labnode_async.errors import (
    FunctionNotImplementedError,
    InvalidCommandError,
    InvalidModeError,
    InvalidReplyError,
    PidNotInitializedError,
)
from labnode_async.labnode import Labnode

NEW_API = (0, 12, 0)
OLD_API = (0, 10, 0)
TEST_UUID = UUID("12345678-1234-5678-1234-567812345678")


class FakeConnection:
    """Records the requests. Setters are acknowledged and getters return the value from `values`."""

    def __init__(self, values: dict[int, Any] | None = None, reply: dict[int, Any] | None = None) -> None:
        self.requests: list[dict[int, Any]] = []
        self.values = {} if values is None else values
        self.reply = reply  # Send this instead of the regular reply

    def __str__(self) -> str:
        return "FakeConnection"

    async def send_request(self, data: dict[int, Any], response_expected: bool = False) -> dict[int, Any] | None:
        """Answer a request"""
        assert response_expected
        self.requests.append({int(key): value for key, value in data.items()})
        if self.reply is not None:
            return dict(self.reply)
        return {int(key): ErrorCode.ACK.value if key > 0 else self.values.get(int(key)) for key in data}


def call(
    method: str,
    kwargs: dict[str, Any] | None = None,
    *,
    api_version: tuple[int, int, int] = NEW_API,
    **connection_settings: Any,
) -> tuple[Any, list[dict[int, Any]]]:
    """Call a method of the controller with keyword arguments. Returns its result and the requests, that were sent."""
    connection = FakeConnection(**connection_settings)
    controller = PidController(connection, api_version)  # type: ignore[arg-type]
    result = asyncio.run(getattr(controller, method)(**(kwargs or {})))
    return result, connection.requests


def test_properties() -> None:
    """The controller knows its type, its API version and its connection."""
    connection = FakeConnection()
    controller = PidController(connection, NEW_API)  # type: ignore[arg-type]
    assert PidController.device_identifier() is DeviceIdentifier.PID
    assert PidController.device_name() == "PID Controller"
    assert controller.device_name() == "PID Controller"
    assert controller.api_version == NEW_API
    assert controller.connection is connection  # type: ignore[comparison-overlap]
    assert str(controller) == "Labnode at FakeConnection"


@pytest.mark.parametrize("device_class", [Labnode, PidController])
def test_getters_and_setters_are_keyword_only(device_class: type[Labnode]) -> None:
    """No getter or setter accepts a positional argument."""
    positional = [
        f"{name}({parameter})"
        for name, function in inspect.getmembers(device_class, inspect.isfunction)
        if name.startswith(("get_", "set_", "is_"))
        for parameter in list(inspect.signature(function).parameters.values())[1:]  # Skip self
        if parameter.kind is not inspect.Parameter.KEYWORD_ONLY
    ]
    assert not positional


# ----------------------------------------------------------------------------------------------------------------------
# Getters
# ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "method, kwargs, function_id, raw, expected",
    [
        ("get_software_version", {}, PidFunctionID.GET_SOFTWARE_VERSION, [1, 2, 3], [1, 2, 3]),
        ("get_hardware_version", {}, PidFunctionID.GET_HARDWARE_VERSION, [4, 5, 6], [4, 5, 6]),
        ("get_serial", {}, PidFunctionID.GET_SERIAL_NUMBER, 42, 42),
        ("get_device_temperature", {}, PidFunctionID.GET_BOARD_TEMPERATURE, 25.5, Decimal("298.65")),
        ("get_humidity", {}, PidFunctionID.GET_HUMIDITY, 45.678, Decimal("45.68")),
        ("get_mac_address", {}, PidFunctionID.GET_MAC_ADDRESS, [1, 2, 3, 4, 5, 255], bytearray([1, 2, 3, 4, 5, 255])),
        ("get_uuid", {}, PidFunctionID.GET_UUID, list(TEST_UUID.bytes), TEST_UUID),
        ("get_auto_resume", {}, PidFunctionID.GET_AUTO_RESUME, True, True),
        ("get_lower_output_limit", {}, PidFunctionID.GET_LOWER_OUTPUT_LIMIT, 10, 10),
        ("get_upper_output_limit", {}, PidFunctionID.GET_UPPER_OUTPUT_LIMIT, 4095, 4095),
        ("get_timeout", {}, PidFunctionID.GET_TIMEOUT, 1500, 1.5),
        ("is_dac_gain_enabled", {}, PidFunctionID.GET_GAIN, True, True),
        ("get_pid_feedback_direction", {}, PidFunctionID.GET_DIRECTION, True, FeedbackDirection.POSITIVE),
        ("get_pid_feedback_direction", {}, PidFunctionID.GET_DIRECTION, False, FeedbackDirection.NEGATIVE),
        ("get_output", {}, PidFunctionID.GET_OUTPUT, 2048, 2048),
        ("is_enabled", {}, PidFunctionID.GET_ENABLED, False, False),
        ("get_kp", {}, PidFunctionID.GET_KP, 11, 11),
        ("get_kp", {"config_id": 0}, PidFunctionID.GET_KP, 11, 11),
        ("get_kp", {"config_id": 1}, PidFunctionID.GET_SECONDARY_KP, 12, 12),
        ("get_ki", {}, PidFunctionID.GET_KI, 21, 21),
        ("get_ki", {"config_id": 1}, PidFunctionID.GET_SECONDARY_KI, 22, 22),
        ("get_kd", {}, PidFunctionID.GET_KD, 31, 31),
        ("get_kd", {"config_id": 1}, PidFunctionID.GET_SECONDARY_KD, 32, 32),
        ("get_setpoint", {}, PidFunctionID.GET_SETPOINT, 41, 41),
        ("get_setpoint", {"config_id": 1}, PidFunctionID.GET_SECONDARY_SETPOINT, 42, 42),
        ("get_secondary_config", {}, PidFunctionID.GET_SECONDARY_PID_PARAMETER_SET, 1, 1),
        ("get_secondary_pid_update_interval", {}, PidFunctionID.GET_FALLBACK_UPDATE_INTERVAL, 2500, 2.5),
        ("get_active_connection_count", {}, PidFunctionID.GET_ACTIVE_CONNECTION_COUNT, 3, 3),
        ("get_by_function_id", {"function_id": PidFunctionID.GET_OUTPUT}, PidFunctionID.GET_OUTPUT, 7, 7),
        ("get_by_function_id", {"function_id": -11}, PidFunctionID.GET_OUTPUT, 7, 7),
    ],
)
def test_getters(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    method: str, kwargs: dict[str, Any], function_id: PidFunctionID, raw: Any, expected: Any
) -> None:
    """The value is requested by its function id and converted."""
    result, requests = call(method, kwargs, values={function_id.value: raw})
    assert result == expected
    assert type(result) is type(expected)  # pylint: disable=unidiomatic-typecheck
    assert requests == [{function_id.value: None}]


@pytest.mark.parametrize(
    "method, old_function_id, function_id, raw, expected",
    [
        ("get_device_temperature", -20, PidFunctionID.GET_BOARD_TEMPERATURE, 0, Decimal("226.30")),
        ("get_device_temperature", -20, PidFunctionID.GET_BOARD_TEMPERATURE, 2**16 - 1, Decimal("402.02")),
        ("get_humidity", -21, PidFunctionID.GET_HUMIDITY, 0, Decimal("0.00")),  # Would be -6 %rH
        ("get_humidity", -21, PidFunctionID.GET_HUMIDITY, 2**15, Decimal("56.50")),
        ("get_humidity", -21, PidFunctionID.GET_HUMIDITY, 2**16 - 1, Decimal("100.00")),  # Would be 119 %rH
    ],
)
def test_sensors_of_the_old_api(
    method: str, old_function_id: int, function_id: PidFunctionID, raw: int, expected: Decimal
) -> None:
    """API versions before 0.11.0 use other function ids and return the raw value of the sensor."""
    result, requests = call(method, api_version=OLD_API, values={old_function_id: raw})
    assert result == expected
    assert requests == [{old_function_id: None}]
    assert function_id.value != old_function_id


def test_the_mac_address_of_the_old_api() -> None:
    """Values, that are not rewritten, are converted as well."""
    result, _ = call("get_mac_address", api_version=OLD_API, values={PidFunctionID.GET_MAC_ADDRESS.value: [1, 2]})
    assert result == bytearray([1, 2])


def test_an_unknown_function_id_is_rejected() -> None:
    """The request is not sent."""
    with pytest.raises(InvalidCommandError, match="Command 12345 is invalid."):
        call("get_by_function_id", {"function_id": 12345})


def test_a_setter_cannot_be_queried() -> None:
    """All getters have negative ids."""
    with pytest.raises(AssertionError):
        call("get_by_function_id", {"function_id": PidFunctionID.RESET})


# ----------------------------------------------------------------------------------------------------------------------
# Setters
# ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "method, kwargs, function_id, value",
    [
        ("set_mac_address", {"mac": (1, 2, 3, 4, 5, 6)}, PidFunctionID.SET_MAC_ADDRESS, bytearray([1, 2, 3, 4, 5, 6])),
        ("set_uuid", {"uuid": TEST_UUID}, PidFunctionID.SET_UUID, tuple(TEST_UUID.bytes)),
        ("set_auto_resume", {"value": 1}, PidFunctionID.SET_AUTO_RESUME, True),
        ("set_lower_output_limit", {"limit": 10}, PidFunctionID.SET_LOWER_OUTPUT_LIMIT, 10),
        ("set_upper_output_limit", {"limit": 4095}, PidFunctionID.SET_UPPER_OUTPUT_LIMIT, 4095),
        ("set_timeout", {"timeout": 1.5}, PidFunctionID.SET_TIMEOUT, 1500),
        ("set_dac_gain", {"enable": 0}, PidFunctionID.SET_GAIN, False),
        ("set_pid_feedback_direction", {"feedback": FeedbackDirection.POSITIVE}, PidFunctionID.SET_DIRECTION, True),
        ("set_pid_feedback_direction", {"feedback": False}, PidFunctionID.SET_DIRECTION, False),
        ("set_output", {"value": 2048.9}, PidFunctionID.SET_OUTPUT, 2048),
        ("set_enabled", {"enabled": 1}, PidFunctionID.SET_ENABLED, True),
        ("set_kp", {"kp": 11}, PidFunctionID.SET_KP, 11),
        ("set_kp", {"kp": 12, "config_id": 1}, PidFunctionID.SET_SECONDARY_KP, 12),
        ("set_ki", {"ki": 21}, PidFunctionID.SET_KI, 21),
        ("set_ki", {"ki": 22, "config_id": 1}, PidFunctionID.SET_SECONDARY_KI, 22),
        ("set_kd", {"kd": 31}, PidFunctionID.SET_KD, 31),
        ("set_kd", {"kd": 32, "config_id": 1}, PidFunctionID.SET_SECONDARY_KD, 32),
        ("set_input", {"value": 51}, PidFunctionID.SET_INPUT, 51),
        ("set_setpoint", {"value": 41}, PidFunctionID.SET_SETPOINT, 41),
        ("set_setpoint", {"value": 42, "config_id": 1}, PidFunctionID.SET_SECONDARY_SETPOINT, 42),
        ("set_secondary_config", {"config_id": 1}, PidFunctionID.SET_SECONDARY_PID_PARAMETER_SET, 1),
        ("set_secondary_pid_update_interval", {"value": 2.5}, PidFunctionID.SET_FALLBACK_UPDATE_INTERVAL, 2500),
        ("reset", {}, PidFunctionID.RESET, None),
        ("reset_settings", {}, PidFunctionID.RESET_SETTINGS, None),
        ("set_serial", {"serial": 42}, PidFunctionID.SET_SERIAL_NUMBER, 42),
    ],
)
def test_setters(method: str, kwargs: dict[str, Any], function_id: PidFunctionID, value: Any) -> None:
    """The value is converted and sent with the function id. The Labnode acknowledges it."""
    result, requests = call(method, kwargs)
    assert result is None
    assert requests == [{function_id.value: value}]
    assert type(requests[0][function_id.value]) is type(value)  # pylint: disable=unidiomatic-typecheck


def test_set_input_returns_the_output() -> None:
    """The output is queried in the same request, so it is the output after the input was set."""
    result, requests = call(
        "set_input", {"value": 51, "return_output": True}, values={PidFunctionID.GET_OUTPUT.value: 2048}
    )
    assert result == 2048
    assert requests == [{PidFunctionID.SET_INPUT.value: 51, PidFunctionID.GET_OUTPUT.value: None}]


@pytest.mark.parametrize(
    "method, kwargs",
    [
        ("set_mac_address", {"mac": (1, 2, 3)}),
        ("set_timeout", {"timeout": 0}),
        ("set_secondary_pid_update_interval", {"value": 0}),
        ("set_kp", {"kp": 1, "config_id": 2}),
        ("get_kp", {"config_id": 2}),
        ("set_ki", {"ki": 1, "config_id": 2}),
        ("get_ki", {"config_id": 2}),
        ("set_kd", {"kd": 1, "config_id": 2}),
        ("get_kd", {"config_id": 2}),
        ("set_setpoint", {"value": 1, "config_id": 2}),
        ("get_setpoint", {"config_id": 2}),
        ("set_secondary_config", {"config_id": 2}),
    ],
)
def test_invalid_parameters_are_not_sent(method: str, kwargs: dict[str, Any]) -> None:
    """They are caught by an assertion."""
    connection = FakeConnection()
    controller = PidController(connection, NEW_API)  # type: ignore[arg-type]
    with pytest.raises(AssertionError):
        asyncio.run(getattr(controller, method)(**kwargs))
    assert not connection.requests


# ----------------------------------------------------------------------------------------------------------------------
# The API version
# ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "method, kwargs, api_version, name",
    [
        ("get_uuid", {}, (0, 11, 0), "GET_UUID is only supported in api version >= 0.12.0"),
        ("set_uuid", {"uuid": TEST_UUID}, (0, 11, 0), "SET_UUID is only supported in api version >= 0.12.0"),
        ("set_kp", {"kp": 1, "config_id": 1}, OLD_API, "SET_SECONDARY_KP is only supported in api version >= 0.11.0"),
        ("get_kp", {"config_id": 1}, OLD_API, "GET_SECONDARY_KP is only supported in api version >= 0.11.0"),
        ("set_ki", {"ki": 1, "config_id": 1}, OLD_API, "SET_SECONDARY_KI is only supported in api version >= 0.11.0"),
        ("get_ki", {"config_id": 1}, OLD_API, "GET_SECONDARY_KI is only supported in api version >= 0.11.0"),
        ("set_kd", {"kd": 1, "config_id": 1}, OLD_API, "SET_SECONDARY_KD is only supported in api version >= 0.11.0"),
        ("get_kd", {"config_id": 1}, OLD_API, "GET_SECONDARY_KD is only supported in api version >= 0.11.0"),
        (
            "set_setpoint",
            {"value": 1, "config_id": 1},
            OLD_API,
            "SET_SECONDARY_SETPOINT is only supported in api version >= 0.11.0",
        ),
        (
            "get_setpoint",
            {"config_id": 1},
            OLD_API,
            "GET_SECONDARY_SETPOINT is only supported in api version >= 0.11.0",
        ),
        ("set_secondary_config", {"config_id": 1}, OLD_API, "SET_SECONDARY_PID_PARAMETER_SET is only supported"),
        ("get_secondary_config", {}, OLD_API, "GET_SECONDARY_PID_PARAMETER_SET is only supported"),
        ("get_active_connection_count", {}, OLD_API, "GET_ACTIVE_CONNECTION_COUNT is only supported"),
    ],
)
def test_functions_of_a_newer_api_are_not_sent(
    method: str, kwargs: dict[str, Any], api_version: tuple[int, int, int], name: str
) -> None:
    """The firmware does not know the function."""
    connection = FakeConnection()
    controller = PidController(connection, api_version)  # type: ignore[arg-type]
    with pytest.raises(FunctionNotImplementedError, match=name):
        asyncio.run(getattr(controller, method)(**kwargs))
    assert not connection.requests


@pytest.mark.parametrize(
    "method, kwargs, function_id",
    [
        ("set_kp", {"kp": 1}, PidFunctionID.SET_KP),
        ("get_kp", {}, PidFunctionID.GET_KP),
        ("get_ki", {}, PidFunctionID.GET_KI),
        ("get_kd", {}, PidFunctionID.GET_KD),
        ("set_setpoint", {"value": 1}, PidFunctionID.SET_SETPOINT),
        ("get_setpoint", {}, PidFunctionID.GET_SETPOINT),
    ],
)
def test_the_primary_parameters_work_with_the_old_api(
    method: str, kwargs: dict[str, Any], function_id: PidFunctionID
) -> None:
    """Only the secondary parameter set needs API version 0.11.0."""
    _, requests = call(method, kwargs, api_version=OLD_API, values={function_id.value: 1})
    assert list(requests[0]) == [function_id.value]


# ----------------------------------------------------------------------------------------------------------------------
# Errors reported by the Labnode
# ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "status, error, message",
    [
        (ErrorCode.INVALID_MODE, InvalidModeError, "wrong mode"),
        (ErrorCode.INVALID_COMMAND, TypeError, "The command '7' is invalid"),
        (ErrorCode.INVALID_PARAMETER_TYPE, ValueError, "Invalid value for request 7"),
        (ErrorCode.NOT_INITIALIZED, PidNotInitializedError, "PID controller not initialized"),
        (ErrorCode.NOT_IMPLEMENTED, FunctionNotImplementedError, "The function 7 is not implemented"),
    ],
)
def test_the_labnode_rejects_a_setter(status: ErrorCode, error: type[Exception], message: str) -> None:
    """The status of the setter is turned into an exception."""
    with pytest.raises(error, match=message):
        call("set_enabled", {"enabled": True}, reply={PidFunctionID.SET_ENABLED.value: status.value})


def test_a_deprecated_setter_warns() -> None:
    """The setter was executed nonetheless."""
    with pytest.warns(DeprecationWarning, match="The function 7 is deprecated"):
        call("set_enabled", {"enabled": True}, reply={PidFunctionID.SET_ENABLED.value: ErrorCode.DEPRECATED.value})


def test_an_acknowledged_setter_does_not_warn() -> None:
    """Nothing is reported for an ACK."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        call("set_enabled", {"enabled": True})


def test_a_reply_to_another_request_is_rejected() -> None:
    """The reply does not contain the function id, that was requested."""
    with pytest.raises(InvalidReplyError, match="Invalid reply received for request id -7"):
        call("is_enabled", reply={PidFunctionID.GET_OUTPUT.value: 1})


def test_an_unknown_function_id_in_the_reply_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """The reply is returned with its integer keys."""
    reply = {PidFunctionID.GET_OUTPUT.value: 1, 99: 2}
    result, _ = call("send_multi_request", {"data": {PidFunctionID.GET_OUTPUT: None}}, reply=reply)
    assert result == reply
    assert "Received unknown function id" in caplog.text


def test_the_old_api_rewrites_multi_requests() -> None:
    """Both sensors can be queried in one request."""
    result, requests = call(
        "send_multi_request",
        {
            "data": {
                PidFunctionID.GET_HUMIDITY: None,
                PidFunctionID.GET_BOARD_TEMPERATURE: None,
                PidFunctionID.GET_OUTPUT: None,
            }
        },
        api_version=OLD_API,
        values={-21: 1, -20: 2, PidFunctionID.GET_OUTPUT.value: 3},
    )
    assert requests == [{-21: None, -20: None, PidFunctionID.GET_OUTPUT.value: None}]
    assert result == {
        PidFunctionID.GET_HUMIDITY: 1,
        PidFunctionID.GET_BOARD_TEMPERATURE: 2,
        PidFunctionID.GET_OUTPUT: 3,
    }
