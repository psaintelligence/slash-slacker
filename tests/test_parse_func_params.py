import pytest

from slash_slacker import Flag, Float, Int, SlashSlackerRequest, String, UnknownLengthList
from slash_slacker.arg_types import (
    FlagType,
    FloatType,
    IntType,
    StringType,
    UnknownLengthListType,
)
from slash_slacker.exceptions import (
    InvalidAnnotationException,
    InvalidDefaultValueException,
    MultipleSlashSlackerRequestParametersException,
    ParamAfterUnknownLengthListException,
)
from slash_slacker.slash_slacker import _parse_func_params


class TestParseFuncParams:
    def test_no_params(self):
        def t():
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert params == []
        assert flags == []
        assert request_arg is None

    def test_single_string(self):
        def t(s: str):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert len(params) == 1
        assert params[0][0] == "s"
        assert isinstance(params[0][1], StringType)
        assert flags == []
        assert request_arg is None

    def test_single_unannotated(self):
        def t(s):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert len(params) == 1
        assert params[0][0] == "s"
        assert isinstance(params[0][1], StringType)
        assert flags == []
        assert request_arg is None

    def test_single_unknown_list(self):
        def t(items=UnknownLengthList(arg_type=String())):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert len(params) == 1
        assert params[0][0] == "items"
        assert isinstance(params[0][1], UnknownLengthListType)
        assert isinstance(params[0][1].arg_type, StringType)
        assert flags == []
        assert request_arg is None

    def test_just_annotations(self):
        def t(s: str, i: int, f: float):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert len(params) == 3

        assert params[0][0] == "s"
        assert isinstance(params[0][1], StringType)
        assert params[0][2] == 0

        assert params[1][0] == "i"
        assert isinstance(params[1][1], IntType)
        assert params[1][2] == 1

        assert params[2][0] == "f"
        assert isinstance(params[2][1], FloatType)
        assert params[2][2] == 2

        assert flags == []
        assert request_arg is None

    def test_default_builtins(self):
        def t(s="", i=1, f=1.0):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert len(params) == 3

        assert params[0][0] == "s"
        assert isinstance(params[0][1], StringType)
        assert params[0][2] == 0

        assert params[1][0] == "i"
        assert isinstance(params[1][1], IntType)
        assert params[1][2] == 1

        assert params[2][0] == "f"
        assert isinstance(params[2][1], FloatType)
        assert params[2][2] == 2

        assert flags == []
        assert request_arg is None

    def test_default_funcs(self):
        def t(s=String(), i=Int(), f=Float()):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert len(params) == 3

        assert params[0][0] == "s"
        assert isinstance(params[0][1], StringType)
        assert params[0][2] == 0

        assert params[1][0] == "i"
        assert isinstance(params[1][1], IntType)
        assert params[1][2] == 1

        assert params[2][0] == "f"
        assert isinstance(params[2][1], FloatType)
        assert params[2][2] == 2

        assert flags == []
        assert request_arg is None

    def test_slash_slacker_request(self):
        def t(slash_slacker_request: SlashSlackerRequest):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert params == []
        assert flags == []
        assert request_arg == ("slash_slacker_request", 0)

    def test_two_slash_slacker_request(self):
        def t(
            slash_slacker_request: SlashSlackerRequest,
            slash_slacker_request2: SlashSlackerRequest,
        ):
            pass

        with pytest.raises(MultipleSlashSlackerRequestParametersException):
            _parse_func_params(t)

    def test_bad_unknown_length_list(self):
        def t(
            items=UnknownLengthList(arg_type=String()),
            s: str = String(),
        ):
            pass

        with pytest.raises(ParamAfterUnknownLengthListException):
            _parse_func_params(t)

    def test_bad_default_value(self):
        def t(items=list[str]):
            pass

        with pytest.raises(InvalidDefaultValueException):
            _parse_func_params(t)

    def test_bool_default_value_rejected(self):
        def t_true(flag=True):
            pass

        def t_false(flag=False):
            pass

        with pytest.raises(InvalidDefaultValueException):
            _parse_func_params(t_true)
        with pytest.raises(InvalidDefaultValueException):
            _parse_func_params(t_false)

    def test_bool_annotation_rejected(self):
        def t(flag: bool):
            pass

        with pytest.raises(InvalidAnnotationException):
            _parse_func_params(t)

    def test_bad_annotation_value(self):
        def t(items: list[str]):
            pass

        with pytest.raises(InvalidAnnotationException):
            _parse_func_params(t)

    def test_flag(self):
        def t(s=String(), f=Flag(), s2=String(), f2=Flag()):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert len(params) == 2
        assert params[0][2] == 0
        assert params[0][0] == "s"
        assert params[1][2] == 2
        assert params[1][0] == "s2"

        assert len(flags) == 2
        assert flags[0][2] == 1
        assert flags[0][0] == "f"
        assert isinstance(flags[0][1], FlagType)
        assert flags[1][2] == 3
        assert flags[1][0] == "f2"
        assert isinstance(flags[1][1], FlagType)
        assert request_arg is None

    def test_only_flag(self):
        def t(f=Flag()):
            pass

        params, flags, request_arg = _parse_func_params(t)
        assert params == []
        assert len(flags) == 1
        assert flags[0][0] == "f"
        assert isinstance(flags[0][1], FlagType)
        assert request_arg is None

    def test_variadic_args_rejected(self):
        def t_args(*args: str):
            pass

        def t_kwargs(**kwargs: str):
            pass

        with pytest.raises(InvalidAnnotationException, match="variadic"):
            _parse_func_params(t_args)
        with pytest.raises(InvalidAnnotationException, match="variadic"):
            _parse_func_params(t_kwargs)
