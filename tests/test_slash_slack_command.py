import asyncio
from typing import Any
from unittest.mock import patch

import pytest

from slash_slack import Flag, Float, Int, SlashSlackRequest, String, UnknownLengthList
from slash_slack.slash_slack_command import SlashSlackCommand


def a(s: str) -> None:
    pass


def b(s: str, i: int, f: float) -> None:
    pass


def c(s: str, fl=Flag()) -> None:
    pass


def d(s: str, u=UnknownLengthList(arg_type=String())) -> None:
    pass


def e() -> None:
    pass


def f(s: str, slash_slack_request: SlashSlackRequest) -> None:
    pass


def g(s: str, fl=Flag(), i=Int()) -> None:
    pass


def make_request(user_name: str = "John Doe", text: str | None = "a text") -> SlashSlackRequest:
    return SlashSlackRequest(
        token="test",
        team_id="123",
        team_domain="123",
        enterprise_id="123",
        enterprise_name="1234",
        channel_id="1234",
        channel_name="test",
        user_id="1234",
        user_name=user_name,
        command="/command",
        text=text,
        response_url="https://example.invalid/callback",
        trigger_id="1239873",
        api_app_id="2134",
    )


SLASH_SLACK_REQUEST = make_request()


class _FakeResponse:
    status = 200

    async def __aenter__(self) -> "_FakeResponse":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def text(self) -> str:
        return "ok"


class _FakeSession:
    def __init__(self, captured: list[tuple[str, dict[str, Any]]]):
        self._captured = captured

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def post(self, url: str, json: dict[str, Any]) -> _FakeResponse:
        self._captured.append((url, json))
        return _FakeResponse()


class TestSlashSlackCommand:
    def test_parse_args_no_args(self):
        command = SlashSlackCommand(command="test", func=e, flags=[], args_type=[], request_arg=None)
        assert command.parse_args("") == []

    def test_parse_args_one_string(self):
        command = SlashSlackCommand(
            command="test",
            func=a,
            flags=[],
            args_type=[("s", String(), 0)],
            request_arg=None,
        )
        assert command.parse_args("test") == ["test"]
        assert command.parse_args("test me multiple words one arg") == ["test me multiple words one arg"]

    def test_parse_args_multiple_types(self):
        command = SlashSlackCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command.parse_args("test 1 1.0 0") is None
        assert command.parse_args("test") is None
        assert command.parse_args("test 1 1.0") == ["test", 1, 1.0]

    def test_parse_args_unknown_length_list(self):
        command = SlashSlackCommand(
            command="test",
            func=d,
            flags=[],
            args_type=[
                ("s", String(), 0),
                ("u", UnknownLengthList(arg_type=String()), 1),
            ],
            request_arg=None,
        )
        assert command.parse_args("test a b c") == ["test", ["a", "b", "c"]]
        assert command.parse_args("test") is None
        assert command.parse_args("a b") == ["a", ["b"]]

    def test_parse_args_empty(self):
        command = SlashSlackCommand(
            command="test",
            func=a,
            flags=[],
            args_type=[("s", String(), 0)],
            request_arg=None,
        )
        assert command.parse_args("") == [""]

    def test_parse_args_too_few(self):
        command = SlashSlackCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command.parse_args("test 1") is None

    def test_parse_args_too_many(self):
        command = SlashSlackCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command.parse_args("test 1 2.0 3.0") is None

    def test_parse_args_wrong_type(self):
        command = SlashSlackCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command.parse_args("test 1.0 abc") is None

    def test_hydrate_func_args(self):
        command = SlashSlackCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command._hydrate_func_args(["test", 123, 10.0], set(), SLASH_SLACK_REQUEST) == ["test", 123, 10.0]

    def test_hydrate_func_args_flags(self):
        command = SlashSlackCommand(
            command="test",
            func=g,
            flags=[("fl", Flag(), 1)],
            args_type=[("s", String(), 0), ("i", Int(), 2)],
            request_arg=None,
        )
        assert command._hydrate_func_args(["test", 123], set(), SLASH_SLACK_REQUEST) == ["test", False, 123]
        assert command._hydrate_func_args(["test", 123], {"fl"}, SLASH_SLACK_REQUEST) == ["test", True, 123]

    def test_hydrate_func_args_request_arg(self):
        command = SlashSlackCommand(
            command="test",
            func=f,
            flags=[],
            args_type=[("s", String(), 0)],
            request_arg=("slash_slack_request", 1),
        )
        assert command._hydrate_func_args(["test"], set(), SLASH_SLACK_REQUEST) == ["test", SLASH_SLACK_REQUEST]

    async def test_execute_visibility_precedence(self):
        captured: list[tuple[str, dict[str, Any]]] = []

        def session_factory() -> _FakeSession:
            return _FakeSession(captured)

        with patch("slash_slack.slash_slack_command.aiohttp.ClientSession", side_effect=session_factory):
            # Default: ephemeral
            cmd_default = SlashSlackCommand(
                command="plain",
                func=lambda: "hello",
                flags=[],
                args_type=[],
                request_arg=None,
            )
            await cmd_default.execute([], set(), set(), SLASH_SLACK_REQUEST)
            assert captured[-1][1]["response_type"] == "ephemeral"

            # Global --visible flag
            await cmd_default.execute([], set(), {"visible"}, SLASH_SLACK_REQUEST)
            assert captured[-1][1]["response_type"] == "in_channel"

            # Command-level visible_in_channel=True
            cmd_visible = SlashSlackCommand(
                command="vis",
                func=lambda: "hello",
                flags=[],
                args_type=[],
                request_arg=None,
                visible_in_channel=True,
            )
            await cmd_visible.execute([], set(), set(), SLASH_SLACK_REQUEST)
            assert captured[-1][1]["response_type"] == "in_channel"

            # Response-level tuple override to True
            cmd_override_true = SlashSlackCommand(
                command="ovr_true",
                func=lambda: ("override visible", True),
                flags=[],
                args_type=[],
                request_arg=None,
            )
            await cmd_override_true.execute([], set(), set(), SLASH_SLACK_REQUEST)
            assert captured[-1][1]["response_type"] == "in_channel"
            assert captured[-1][1]["blocks"][0]["text"]["text"] == "override visible"

            # Response-level tuple override to False beats --visible and visible_in_channel=True
            cmd_override_false = SlashSlackCommand(
                command="ovr_false",
                func=lambda: ("override private", False),
                flags=[],
                args_type=[],
                request_arg=None,
                visible_in_channel=True,
            )
            await cmd_override_false.execute([], set(), {"visible"}, SLASH_SLACK_REQUEST)
            assert captured[-1][1]["response_type"] == "ephemeral"
            assert captured[-1][1]["blocks"][0]["text"]["text"] == "override private"

            # Non-(payload, bool) tuple is NOT unwrapped
            cmd_tuple = SlashSlackCommand(
                command="tup",
                func=lambda: ("a", "b"),
                flags=[],
                args_type=[],
                request_arg=None,
            )
            await cmd_tuple.execute([], set(), set(), SLASH_SLACK_REQUEST)
            assert captured[-1][1]["blocks"][0]["text"]["text"] == "('a', 'b')"

    async def test_slack_request_context_sync_and_exception_cleanup(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        seen_users: list[str | None] = []

        def session_factory() -> _FakeSession:
            return _FakeSession(captured)

        cmd_holder: dict[str, SlashSlackCommand] = {}

        def sync_handler() -> str:
            req = cmd_holder["cmd"].slack_request
            seen_users.append(req.user_name if req else None)
            return "ok"

        cmd = SlashSlackCommand(
            command="ctx_sync",
            func=sync_handler,
            flags=[],
            args_type=[],
            request_arg=None,
        )
        cmd_holder["cmd"] = cmd

        assert cmd.slack_request is None
        with patch("slash_slack.slash_slack_command.aiohttp.ClientSession", side_effect=session_factory):
            await cmd.execute([], set(), set(), make_request(user_name="alice"))
        assert seen_users == ["alice"]
        assert cmd.slack_request is None

        def failing_handler() -> str:
            req = cmd_holder["fail"].slack_request
            assert req is not None
            assert req.user_name == "bob"
            raise RuntimeError("boom")

        fail_cmd = SlashSlackCommand(
            command="ctx_fail",
            func=failing_handler,
            flags=[],
            args_type=[],
            request_arg=None,
        )
        cmd_holder["fail"] = fail_cmd

        with pytest.raises(RuntimeError, match="boom"):
            await fail_cmd.execute([], set(), set(), make_request(user_name="bob"))
        assert fail_cmd.slack_request is None

    async def test_slack_request_context_concurrent_async_isolation(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        first_entered = asyncio.Event()
        second_entered = asyncio.Event()
        observed: dict[str, tuple[str | None, str | None]] = {}

        def session_factory() -> _FakeSession:
            return _FakeSession(captured)

        cmd_holder: dict[str, SlashSlackCommand] = {}

        async def async_handler() -> str:
            cmd = cmd_holder["cmd"]
            req_before = cmd.slack_request
            name_before = req_before.user_name if req_before else None
            if name_before == "alice":
                first_entered.set()
                await second_entered.wait()
            else:
                await first_entered.wait()
                second_entered.set()
            await asyncio.sleep(0)
            req_after = cmd.slack_request
            name_after = req_after.user_name if req_after else None
            assert name_before is not None
            observed[name_before] = (name_before, name_after)
            return f"done {name_after}"

        cmd = SlashSlackCommand(
            command="ctx_async",
            func=async_handler,
            flags=[],
            args_type=[],
            request_arg=None,
            is_async=True,
        )
        cmd_holder["cmd"] = cmd

        with patch("slash_slack.slash_slack_command.aiohttp.ClientSession", side_effect=session_factory):
            await asyncio.gather(
                cmd.execute([], set(), set(), make_request(user_name="alice")),
                cmd.execute([], set(), set(), make_request(user_name="bob")),
            )

        assert observed == {
            "alice": ("alice", "alice"),
            "bob": ("bob", "bob"),
        }
        assert cmd.slack_request is None
