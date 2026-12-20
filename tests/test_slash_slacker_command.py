import asyncio
import functools
import threading
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest

from slash_slacker import Flag, Float, Int, SlashSlackerRequest, String, UnknownLengthList
from slash_slacker.slash_slacker_command import (
    DEFAULT_CALLBACK_TIMEOUT,
    SlashSlackerCommand,
    is_valid_response_url,
)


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


def f(s: str, slash_slacker_request: SlashSlackerRequest) -> None:
    pass


def g(s: str, fl=Flag(), i=Int()) -> None:
    pass


def make_request(
    user_name: str = "John Doe",
    text: str | None = "a text",
    response_url: str = "https://hooks.slack.com/commands/T123/456/abc",
) -> SlashSlackerRequest:
    return SlashSlackerRequest(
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
        response_url=response_url,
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
    def __init__(
        self,
        captured: list[tuple[str, dict[str, Any]]],
        timeout: aiohttp.ClientTimeout | None = None,
    ):
        self._captured = captured
        self.timeout = timeout
        self.closed = False

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *args: object) -> None:
        self.closed = True
        return None

    async def close(self) -> None:
        self.closed = True

    def post(self, url: str, json: dict[str, Any]) -> _FakeResponse:
        self._captured.append((url, json))
        return _FakeResponse()


class TestSlashSlackerCommand:
    def test_parse_args_no_args(self):
        command = SlashSlackerCommand(command="test", func=e, flags=[], args_type=[], request_arg=None)
        assert command.parse_args("") == []

    def test_parse_args_one_string(self):
        command = SlashSlackerCommand(
            command="test",
            func=a,
            flags=[],
            args_type=[("s", String(), 0)],
            request_arg=None,
        )
        assert command.parse_args("test") == ["test"]
        assert command.parse_args("test me multiple words one arg") == ["test me multiple words one arg"]

    def test_parse_args_multiple_types(self):
        command = SlashSlackerCommand(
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
        command = SlashSlackerCommand(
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
        command = SlashSlackerCommand(
            command="test",
            func=a,
            flags=[],
            args_type=[("s", String(), 0)],
            request_arg=None,
        )
        assert command.parse_args("") == [""]

    def test_parse_args_too_few(self):
        command = SlashSlackerCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command.parse_args("test 1") is None

    def test_parse_args_too_many(self):
        command = SlashSlackerCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command.parse_args("test 1 2.0 3.0") is None

    def test_parse_args_wrong_type(self):
        command = SlashSlackerCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command.parse_args("test 1.0 abc") is None

    def test_hydrate_func_args(self):
        command = SlashSlackerCommand(
            command="test",
            func=b,
            flags=[],
            args_type=[("s", String(), 0), ("i", Int(), 1), ("f", Float(), 2)],
            request_arg=None,
        )
        assert command._hydrate_func_args(["test", 123, 10.0], set(), SLASH_SLACK_REQUEST) == ["test", 123, 10.0]

    def test_hydrate_func_args_flags(self):
        command = SlashSlackerCommand(
            command="test",
            func=g,
            flags=[("fl", Flag(), 1)],
            args_type=[("s", String(), 0), ("i", Int(), 2)],
            request_arg=None,
        )
        assert command._hydrate_func_args(["test", 123], set(), SLASH_SLACK_REQUEST) == ["test", False, 123]
        assert command._hydrate_func_args(["test", 123], {"fl"}, SLASH_SLACK_REQUEST) == ["test", True, 123]

    def test_hydrate_func_args_request_arg(self):
        command = SlashSlackerCommand(
            command="test",
            func=f,
            flags=[],
            args_type=[("s", String(), 0)],
            request_arg=("slash_slacker_request", 1),
        )
        assert command._hydrate_func_args(["test"], set(), SLASH_SLACK_REQUEST) == ["test", SLASH_SLACK_REQUEST]

    async def test_execute_visibility_precedence(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        created_sessions: list[_FakeSession] = []

        def session_factory(*_args: Any, **kwargs: Any) -> _FakeSession:
            session = _FakeSession(captured, timeout=kwargs.get("timeout"))
            created_sessions.append(session)
            return session

        with patch("slash_slacker.slash_slacker_command.aiohttp.ClientSession", side_effect=session_factory):
            # Default: ephemeral
            cmd_default = SlashSlackerCommand(
                command="plain",
                func=lambda: "hello",
                flags=[],
                args_type=[],
                request_arg=None,
            )
            await cmd_default.execute([], set(), set(), SLASH_SLACK_REQUEST)
            assert captured[-1][1]["response_type"] == "ephemeral"
            assert created_sessions[-1].timeout == DEFAULT_CALLBACK_TIMEOUT

            # Global --visible flag
            await cmd_default.execute([], set(), {"visible"}, SLASH_SLACK_REQUEST)
            assert captured[-1][1]["response_type"] == "in_channel"

            # Command-level visible_in_channel=True
            cmd_visible = SlashSlackerCommand(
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
            cmd_override_true = SlashSlackerCommand(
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
            cmd_override_false = SlashSlackerCommand(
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
            cmd_tuple = SlashSlackerCommand(
                command="tup",
                func=lambda: ("a", "b"),
                flags=[],
                args_type=[],
                request_arg=None,
            )
            await cmd_tuple.execute([], set(), set(), SLASH_SLACK_REQUEST)
            assert captured[-1][1]["blocks"][0]["text"]["text"] == "('a', 'b')"

    async def test_slack_request_context_sync_and_exception_cleanup(self, caplog: pytest.LogCaptureFixture):
        captured: list[tuple[str, dict[str, Any]]] = []
        seen_users: list[str | None] = []
        seen_threads: list[int] = []
        loop_thread_id = threading.get_ident()

        def session_factory(*_args: Any, **kwargs: Any) -> _FakeSession:
            return _FakeSession(captured, timeout=kwargs.get("timeout"))

        cmd_holder: dict[str, SlashSlackerCommand] = {}

        def sync_handler() -> str:
            seen_threads.append(threading.get_ident())
            req = cmd_holder["cmd"].slack_request
            seen_users.append(req.user_name if req else None)
            return "ok"

        cmd = SlashSlackerCommand(
            command="ctx_sync",
            func=sync_handler,
            flags=[],
            args_type=[],
            request_arg=None,
        )
        cmd_holder["cmd"] = cmd

        assert cmd.slack_request is None
        with patch("slash_slacker.slash_slacker_command.aiohttp.ClientSession", side_effect=session_factory):
            await cmd.execute([], set(), set(), make_request(user_name="alice"))
        assert seen_users == ["alice"]
        assert seen_threads != [loop_thread_id]
        assert cmd.slack_request is None

        def failing_handler() -> str:
            req = cmd_holder["fail"].slack_request
            assert req is not None
            assert req.user_name == "bob"
            raise RuntimeError("boom")

        fail_cmd = SlashSlackerCommand(
            command="ctx_fail",
            func=failing_handler,
            flags=[],
            args_type=[],
            request_arg=None,
            visible_in_channel=True,
            error_message_provider=lambda: "Unable to respond. Contact admin@example.com",
        )
        cmd_holder["fail"] = fail_cmd

        with (
            caplog.at_level("ERROR", logger="slash_slacker"),
            patch("slash_slacker.slash_slacker_command.aiohttp.ClientSession", side_effect=session_factory),
        ):
            await fail_cmd.execute([], set(), {"visible"}, make_request(user_name="bob"))

        assert fail_cmd.slack_request is None
        assert "Unhandled error executing command 'ctx_fail'" in caplog.text
        assert captured[-1][1]["response_type"] == "ephemeral"
        assert "Unable to respond. Contact admin@example.com" in captured[-1][1]["blocks"][0]["text"]["text"]

    async def test_slack_request_context_concurrent_async_isolation(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        first_entered = asyncio.Event()
        second_entered = asyncio.Event()
        observed: dict[str, tuple[str | None, str | None]] = {}

        def session_factory(*_args: Any, **kwargs: Any) -> _FakeSession:
            return _FakeSession(captured, timeout=kwargs.get("timeout"))

        cmd_holder: dict[str, SlashSlackerCommand] = {}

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

        cmd = SlashSlackerCommand(
            command="ctx_async",
            func=async_handler,
            flags=[],
            args_type=[],
            request_arg=None,
            is_async=True,
        )
        cmd_holder["cmd"] = cmd

        with patch("slash_slacker.slash_slacker_command.aiohttp.ClientSession", side_effect=session_factory):
            await asyncio.gather(
                cmd.execute([], set(), set(), make_request(user_name="alice")),
                cmd.execute([], set(), set(), make_request(user_name="bob")),
            )

        assert observed == {
            "alice": ("alice", "alice"),
            "bob": ("bob", "bob"),
        }
        assert cmd.slack_request is None

    async def test_execute_skips_empty_payload(self):
        captured: list[tuple[str, dict[str, Any]]] = []

        def session_factory(*_args: Any, **kwargs: Any) -> _FakeSession:
            return _FakeSession(captured, timeout=kwargs.get("timeout"))

        with patch("slash_slacker.slash_slacker_command.aiohttp.ClientSession", side_effect=session_factory):
            for return_val in (None, "", (None, True), ("", False)):

                def _make_handler(val: Any = return_val) -> Any:
                    return lambda: val

                cmd = SlashSlackerCommand(
                    command="silent",
                    func=_make_handler(),
                    flags=[],
                    args_type=[],
                    request_arg=None,
                )
                await cmd.execute([], set(), set(), SLASH_SLACK_REQUEST)
        assert captured == []

    async def test_execute_rejects_disallowed_response_url_when_not_dev(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        called = False

        def handler() -> str:
            nonlocal called
            called = True
            return "should not send"

        cmd = SlashSlackerCommand(
            command="ssrf",
            func=handler,
            flags=[],
            args_type=[],
            request_arg=None,
            dev=False,
        )
        with patch(
            "slash_slacker.slash_slacker_command.aiohttp.ClientSession",
            side_effect=lambda *_a, **_kw: _FakeSession(captured),
        ):
            await cmd.execute(
                [],
                set(),
                set(),
                make_request(response_url="http://169.254.169.254/latest/meta-data/"),
            )
        assert called is False
        assert captured == []

    async def test_execute_wrapped_function_with_functools_wraps(self):
        captured: list[tuple[str, dict[str, Any]]] = []

        def wrap_sync(fn: Any) -> Any:
            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                return fn(*args, **kwargs)

            return wrapper

        @wrap_sync
        def decorated(name: str, count: int, loud: bool = Flag()) -> str:
            text = f"{name}:{count}"
            return text.upper() if loud else text

        cmd = SlashSlackerCommand(
            command="dec",
            func=decorated,
            flags=[("loud", Flag(), 2)],
            args_type=[("name", String(), 0), ("count", Int(), 1)],
            request_arg=None,
        )
        assert cmd._hydrate_func_args(["alice", 3], {"loud"}, SLASH_SLACK_REQUEST) == ["alice", 3, True]
        with patch(
            "slash_slacker.slash_slacker_command.aiohttp.ClientSession",
            side_effect=lambda *_a, **_kw: _FakeSession(captured),
        ):
            await cmd.execute(["alice", 3], {"loud"}, set(), SLASH_SLACK_REQUEST)
        assert captured[-1][1]["blocks"][0]["text"]["text"] == "ALICE:3"

    async def test_execute_reuses_shared_http_session_provider(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        shared_session = _FakeSession(captured, timeout=DEFAULT_CALLBACK_TIMEOUT)

        cmd = SlashSlackerCommand(
            command="shared",
            func=lambda: "hi",
            flags=[],
            args_type=[],
            request_arg=None,
            http_session_provider=lambda: shared_session,  # type: ignore[arg-type, return-value]
        )
        await cmd.execute([], set(), set(), SLASH_SLACK_REQUEST)
        await cmd.execute([], set(), set(), SLASH_SLACK_REQUEST)
        assert len(captured) == 2
        assert shared_session.closed is False


class TestResponseUrlValidation:
    @pytest.mark.parametrize(
        "url",
        [
            "https://hooks.slack.com/commands/T123/456/abc",
            "https://hooks.slack.com:443/actions/T123/456/abc",
            "https://HOOKS.SLACK.COM/commands/T123/456/abc",
        ],
    )
    def test_valid_slack_urls_in_prod(self, url: str):
        assert is_valid_response_url(url, dev=False) is True

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "http://hooks.slack.com/commands/T123/456/abc",
            "https://hooks.slack.com/",
            "https://hooks.slack.com",
            "https://hooks.slack.com.evil.com/commands/T123",
            "https://user:pass@hooks.slack.com/commands/T123",
            "https://hooks.slack.com:8443/commands/T123",
            "https://hooks.slack.com:notaport/commands/T123",
            "http://169.254.169.254/latest/meta-data/",
            "http://localhost:9863",
            "https://example.invalid/callback",
        ],
    )
    def test_disallowed_urls_in_prod(self, url: str):
        assert is_valid_response_url(url, dev=False) is False

    def test_dev_allows_localhost_and_http(self):
        assert is_valid_response_url("http://localhost:9863", dev=True) is True
        assert is_valid_response_url("https://example.invalid/callback", dev=True) is True
        assert is_valid_response_url("file:///etc/passwd", dev=True) is False
        assert is_valid_response_url("http://user:pass@localhost:9863", dev=True) is False
