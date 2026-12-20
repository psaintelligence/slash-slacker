from __future__ import annotations

import pytest

from slash_slacker import Flag, SlashSlacker, SlashSlackerRequest
from slash_slacker.arg_types import FloatType, IntType, StringType
from slash_slacker.exceptions import InvalidAnnotationException
from slash_slacker.slash_slacker import _parse_func_params


def test_parse_func_params_with_future_annotations():
    def handler(
        text: str,
        count: int,
        ratio: float,
        req: SlashSlackerRequest,
        verbose: bool = Flag(),
    ) -> str:
        return f"{text}-{count}-{ratio}-{req.user_name}-{verbose}"

    params, flags, request_arg = _parse_func_params(handler)
    assert [(name, type(t), idx) for name, t, idx in params] == [
        ("text", StringType, 0),
        ("count", IntType, 1),
        ("ratio", FloatType, 2),
    ]
    assert request_arg == ("req", 3)
    assert len(flags) == 1
    assert flags[0][0] == "verbose"
    assert flags[0][2] == 4


def test_command_registration_with_future_annotations():
    slash = SlashSlacker(dev=True)

    @slash.command("greet")
    def greet(name: str, times: int, req: SlashSlackerRequest) -> str:
        return f"{name} x{times} ({req.user_name})"

    cmd = slash.commands["greet"]
    assert cmd.request_arg == ("req", 2)
    assert cmd.parse_args("alice 3") == ["alice", 3]


def test_invalid_future_annotation_raises():
    def bad_handler(items: list[str]) -> str:
        return ",".join(items)

    with pytest.raises(InvalidAnnotationException):
        _parse_func_params(bad_handler)
