import asyncio
import time
from typing import Any
from unittest.mock import patch
from urllib.parse import urlencode

import aiohttp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from slash_slacker import Flag, Int, Option, SlashSlacker, SlashSlackerRequest, String
from slash_slacker.exceptions import DuplicateCommandException, InvalidDefaultValueException, NoSigningSecretException
from slash_slacker.signature_verifier import SignatureVerifier
from slash_slacker.slash_slacker_command import DEFAULT_CALLBACK_TIMEOUT

BASE_FORM_DATA = {
    "token": "test",
    "team_id": "T123",
    "team_domain": "example",
    "channel_id": "C123",
    "channel_name": "general",
    "user_id": "U123",
    "user_name": "alice",
    "command": "/slash-slacker",
    "response_url": "https://hooks.slack.com/commands/T123/456/abc",
    "trigger_id": "trigger123",
    "api_app_id": "A123",
}


def _signed_headers(secret: str, body: str | bytes, timestamp: str | None = None) -> dict[str, str]:
    ts = timestamp if timestamp is not None else str(int(time.time()))
    verifier = SignatureVerifier(secret)
    sig = verifier.generate_signature(timestamp=ts, body=body)
    assert sig is not None
    return {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Slack-Request-Timestamp": ts,
        "X-Slack-Signature": sig,
    }


class _FakeResponse:
    status = 200

    async def __aenter__(self) -> "_FakeResponse":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def text(self) -> str:
        return "ok"


class _FakeSession:
    def __init__(self, captured: list[tuple[str, dict[str, Any]]], timeout: aiohttp.ClientTimeout | None = None):
        self._captured = captured
        self.timeout = timeout
        self.closed = False
        self.allow_redirects_calls: list[bool] = []

    async def close(self) -> None:
        self.closed = True

    def post(self, url: str, json: dict[str, Any], allow_redirects: bool = True) -> _FakeResponse:
        self.allow_redirects_calls.append(allow_redirects)
        self._captured.append((url, json))
        return _FakeResponse()


class TestSlashSlacker:
    def test_dev_mode(self):
        SlashSlacker(dev=True)
        with pytest.raises(NoSigningSecretException):
            SlashSlacker()
        with pytest.raises(ValueError, match="signing_secret"):
            SlashSlacker(signing_secret="")
        with pytest.raises(ValueError, match="signing_secret"):
            SlashSlacker(signing_secret="   ")
        with pytest.raises(ValueError, match="max_body_size"):
            SlashSlacker(dev=True, max_body_size=0)
        SlashSlacker(signing_secret="test")

    def test_decorator_registration(self):
        slash = SlashSlacker(dev=True)

        @slash.command("test", visible_in_channel=True)
        def a_fn(s: str):
            pass

        assert len(slash.commands) == 1
        assert "test" in slash.commands
        assert slash.commands["test"].func is a_fn
        assert len(slash.commands["test"].flags) == 0
        assert len(slash.commands["test"].args_type) == 1
        assert slash.commands["test"].request_arg is None
        assert slash.commands["test"].visible_in_channel is True

    def test_get_fast_api(self):
        slash = SlashSlacker(dev=True)
        assert isinstance(slash.get_fast_api(), FastAPI)

    def test_docs_endpoints_disabled(self):
        slash = SlashSlacker(dev=True)
        client = TestClient(slash.get_fast_api())
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404

    def test_bare_command_without_text_or_whitespace_returns_global_help(self):
        slash = SlashSlacker(dev=True)

        @slash.command("ping", summary="Ping command")
        def ping():
            return "pong"

        client = TestClient(slash.get_fast_api())
        for form_data in (
            BASE_FORM_DATA,
            {**BASE_FORM_DATA, "text": ""},
            {**BASE_FORM_DATA, "text": "   \t  "},
        ):
            resp = client.post(
                "/slash_slacker",
                content=urlencode(form_data),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["response_type"] == "ephemeral"
            assert "*Available Commands:*" in body["blocks"][0]["text"]["text"]

    def test_empty_form_fields_accepted_with_keep_blank_values(self):
        slash = SlashSlacker(dev=True)

        @slash.command("ping")
        def ping():
            return "pong"

        client = TestClient(slash.get_fast_api())
        resp = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "channel_name": "", "text": "help"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 200
        assert "*Available Commands:*" in resp.json()["blocks"][0]["text"]["text"]

    def test_ssl_check_returns_200(self):
        slash = SlashSlacker(dev=True)
        client = TestClient(slash.get_fast_api())
        resp = client.post(
            "/slash_slacker",
            content=urlencode({"ssl_check": "1"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 200

    def test_ssl_check_in_prod_mode(self):
        secret = "prod-secret"
        slash = SlashSlacker(signing_secret=secret)
        client = TestClient(slash.get_fast_api())

        # Pure unsigned ssl_check=1 (with optional token) returns 200
        for payload in ({"ssl_check": "1"}, {"ssl_check": "1", "token": "legacy-tok"}):
            resp = client.post(
                "/slash_slacker",
                content=urlencode(payload),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            assert resp.status_code == 200

        # ssl_check=1 carrying invalid signature headers must still be rejected with 403
        resp_bad_sig = client.post(
            "/slash_slacker",
            content=urlencode({"ssl_check": "1"}),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Request-Timestamp": str(int(time.time())),
                "X-Slack-Signature": "v0=invalid",
            },
        )
        assert resp_bad_sig.status_code == 403

        # ssl_check=1 combined with extra command fields without signature must be rejected with 403
        resp_extra = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "ssl_check": "1", "text": "ping"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp_extra.status_code == 403

    def test_prod_signature_verification_and_error_hardening(self):
        secret = "prod-signing-secret"
        slash = SlashSlacker(signing_secret=secret)

        @slash.command("ping")
        def ping():
            return "pong"

        client = TestClient(slash.get_fast_api())
        body = urlencode({**BASE_FORM_DATA, "text": "help"})

        # Valid signed request succeeds
        resp_ok = client.post("/slash_slacker", content=body, headers=_signed_headers(secret, body))
        assert resp_ok.status_code == 200

        # Invalid signature -> 403
        resp_bad = client.post("/slash_slacker", content=body, headers=_signed_headers("wrong-secret", body))
        assert resp_bad.status_code == 403

        # Replay (>300s old) -> 403
        stale_ts = str(int(time.time()) - 400)
        resp_stale = client.post(
            "/slash_slacker",
            content=body,
            headers=_signed_headers(secret, body, timestamp=stale_ts),
        )
        assert resp_stale.status_code == 403

        # Non-integer timestamp -> 403 (never 500)
        resp_bad_ts = client.post(
            "/slash_slacker",
            content=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Request-Timestamp": "not-an-integer",
                "X-Slack-Signature": "v0=deadbeef",
            },
        )
        assert resp_bad_ts.status_code == 403

        # Non-UTF-8 body -> 403 in prod (never 500)
        resp_bad_utf8 = client.post(
            "/slash_slacker",
            content=b"\xff\xfe\xfd",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Request-Timestamp": str(int(time.time())),
                "X-Slack-Signature": "v0=deadbeef",
            },
        )
        assert resp_bad_utf8.status_code == 403

    def test_dev_non_utf8_body_returns_400(self):
        slash = SlashSlacker(dev=True)
        client = TestClient(slash.get_fast_api())
        resp = client.post(
            "/slash_slacker",
            content=b"\xff\xfe\xfd",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 400

    def test_max_body_size_enforced_with_413(self):
        slash = SlashSlacker(dev=True, max_body_size=64)
        client = TestClient(slash.get_fast_api())

        oversized = b"x=" + b"a" * 100
        resp = client.post(
            "/slash_slacker",
            content=oversized,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 413

    def test_prod_rejects_disallowed_response_url(self):
        secret = "prod-signing-secret"
        slash = SlashSlacker(signing_secret=secret)

        @slash.command("ping")
        def ping():
            return "pong"

        client = TestClient(slash.get_fast_api())
        body = urlencode({**BASE_FORM_DATA, "response_url": "http://169.254.169.254/latest", "text": "ping"})
        resp = client.post("/slash_slacker", content=body, headers=_signed_headers(secret, body))
        assert resp.status_code == 400

    def test_before_request_exception_isolated_and_command_still_runs(self, caplog: pytest.LogCaptureFixture):
        slash = SlashSlacker(dev=True)
        events: list[str] = []
        captured: list[tuple[str, dict[str, Any]]] = []

        def failing_before(_req: SlashSlackerRequest) -> None:
            events.append("before_fail")
            raise RuntimeError("hook boom")

        async def ok_before(_req: SlashSlackerRequest) -> None:
            events.append("before_ok")

        slash.add_before_request_function(failing_before)
        slash.add_before_request_function(ok_before)

        @slash.command("ping")
        def ping():
            events.append("cmd")
            return "pong"

        created_sessions: list[_FakeSession] = []

        def session_factory(*_args: Any, **kwargs: Any) -> _FakeSession:
            session = _FakeSession(captured, timeout=kwargs.get("timeout"))
            created_sessions.append(session)
            return session

        with (
            caplog.at_level("ERROR", logger="slash_slacker"),
            patch("slash_slacker.slash_slacker.aiohttp.ClientSession", side_effect=session_factory),
            TestClient(slash.get_fast_api()) as client,
        ):
            resp = client.post(
                "/slash_slacker",
                content=urlencode({**BASE_FORM_DATA, "text": "ping"}),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            assert resp.status_code == 201
            # Second invocation reuses the same lifespan-managed session
            resp2 = client.post(
                "/slash_slacker",
                content=urlencode({**BASE_FORM_DATA, "text": "ping"}),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            assert resp2.status_code == 201

        assert events == ["before_fail", "before_ok", "cmd", "before_fail", "before_ok", "cmd"]
        assert "Unhandled error in before_request function failing_before" in caplog.text
        assert len(created_sessions) == 1
        assert created_sessions[0].timeout == DEFAULT_CALLBACK_TIMEOUT
        assert created_sessions[0].allow_redirects_calls == [False, False]
        assert created_sessions[0].closed is True
        assert len(captured) == 2

    def test_empty_acknowledge_response_returns_201(self):
        slash = SlashSlacker(dev=True)

        @slash.command("ping")
        def ping():
            return "pong"

        resp = slash.make_success_acknowledge_response("ping")
        assert resp.status_code == 201

    def test_command_and_flag_name_validation(self):
        slash = SlashSlacker(dev=True)

        for bad_name in ("", "help", "Help", "foo bar", "foo\tbar", "--flag", "—flag"):
            with pytest.raises(ValueError):
                slash.command(bad_name)(lambda: "x")

        with pytest.raises(ValueError, match="reserved as a global flag"):

            @slash.command("bad_help_flag")
            def bad_help_flag(help: bool = Flag()):
                return help

        with pytest.raises(ValueError, match="reserved as a global flag"):

            @slash.command("bad_visible_flag")
            def bad_visible_flag(visible: bool = Flag()):
                return visible

        @slash.command("dup")
        def dup_one():
            return "one"

        with pytest.raises(DuplicateCommandException):

            @slash.command("dup")
            def dup_two():
                return "two"

    def test_unknown_command_invalid_args_and_help_endpoints(self):
        slash = SlashSlacker(dev=True, description="Bot description")

        @slash.command("repeat", summary="Repeat N times", help="Repeats an integer.")
        def repeat(count: int = Int(help="How many times")):
            return str(count)

        client = TestClient(slash.get_fast_api())
        headers = {"Content-Type": "application/x-www-form-urlencoded"}

        # Unknown command sanitizes backticks and truncates long input
        long_bad = "unknown `" + ("a" * 300) + "`"
        resp_unknown = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "text": long_bad}),
            headers=headers,
        )
        assert resp_unknown.status_code == 200
        unknown_text = resp_unknown.json()["blocks"][0]["text"]["text"]
        assert "```" not in unknown_text
        assert "..." in unknown_text
        assert "did not match any known commands" in unknown_text
        assert "`a" not in unknown_text

        # Invalid args sanitizes backticks
        resp_invalid = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "text": "repeat ```boom```"}),
            headers=headers,
        )
        assert resp_invalid.status_code == 200
        invalid_text = resp_invalid.json()["blocks"][0]["text"]["text"]
        assert "'''boom'''" in invalid_text

        # Command help (ephemeral and visible)
        resp_cmd_help = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "text": "repeat --help"}),
            headers=headers,
        )
        assert resp_cmd_help.status_code == 200
        assert resp_cmd_help.json()["response_type"] == "ephemeral"
        assert "Repeats an integer." in resp_cmd_help.json()["blocks"][0]["text"]["text"]

        resp_cmd_help_vis = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "text": "repeat --help --visible"}),
            headers=headers,
        )
        assert resp_cmd_help_vis.status_code == 200
        assert resp_cmd_help_vis.json()["response_type"] == "in_channel"

        # Global help --visible
        resp_global_help_vis = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "text": "help --visible"}),
            headers=headers,
        )
        assert resp_global_help_vis.status_code == 200
        assert resp_global_help_vis.json()["response_type"] == "in_channel"
        assert "Bot description" in resp_global_help_vis.json()["blocks"][0]["text"]["text"]

    def test_acknowledge_response_global_per_command_and_empty(self):
        slash = SlashSlacker(dev=True, acknowledge_response="Global ack")

        @slash.command("uses_global")
        def uses_global():
            return "ok"

        @slash.command("uses_local", acknowledge_response="Local ack")
        def uses_local():
            return "ok"

        @slash.command("empty_ack", acknowledge_response="")
        def empty_ack():
            return "ok"

        assert slash.make_success_acknowledge_response("uses_global").status_code == 200
        assert slash.make_success_acknowledge_response("uses_local").status_code == 200
        assert slash.commands["empty_ack"].acknowledge_response is None

        slash_empty = SlashSlacker(dev=True, acknowledge_response="")
        assert slash_empty.acknowledge_response is None
        assert slash_empty.make_success_acknowledge_response("missing").status_code == 201

    def test_validation_error_and_repr_do_not_leak_token(self, caplog: pytest.LogCaptureFixture):
        req = SlashSlackerRequest(**{**BASE_FORM_DATA, "token": "super-secret-token"})
        assert "super-secret-token" not in repr(req)

        slash = SlashSlacker(dev=True)
        client = TestClient(slash.get_fast_api())
        with caplog.at_level("ERROR", logger="slash_slacker"):
            resp = client.post(
                "/slash_slacker",
                content=urlencode({"token": "super-secret-token"}),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        assert resp.status_code == 422
        assert "super-secret-token" not in caplog.text

    def test_streaming_body_limit_without_content_length(self):
        slash = SlashSlacker(dev=True, max_body_size=32)
        client = TestClient(slash.get_fast_api())

        def body_chunks():
            yield b"a" * 20
            yield b"b" * 20

        resp = client.post(
            "/slash_slacker",
            content=body_chunks(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 413

    async def test_explicit_close_closes_shared_session(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        session = _FakeSession(captured)
        slash = SlashSlacker(dev=True)
        slash._http_session = session  # type: ignore[assignment]
        await slash.close()
        assert session.closed is True
        assert slash._http_session is None

    def test_allowlists_and_guards_block_before_hooks_and_command(self, caplog: pytest.LogCaptureFixture):
        slash = SlashSlacker(
            dev=True,
            allowed_team_ids={"T123"},
            allowed_channel_ids={"C123"},
            allowed_user_ids={"U123"},
        )
        events: list[str] = []

        slash.add_before_request_function(lambda _r: events.append("before"))

        @slash.command("ping")
        def ping():
            events.append("cmd")
            return "pong"

        client = TestClient(slash.get_fast_api())
        headers = {"Content-Type": "application/x-www-form-urlencoded"}

        r_team = client.post(
            "/slash_slacker", content=urlencode({**BASE_FORM_DATA, "team_id": "T999", "text": "ping"}), headers=headers
        )
        assert r_team.status_code == 200
        assert "workspace" in r_team.json()["blocks"][0]["text"]["text"]

        r_chan = client.post(
            "/slash_slacker",
            content=urlencode({**BASE_FORM_DATA, "channel_id": "C999", "text": "ping"}),
            headers=headers,
        )
        assert "channel" in r_chan.json()["blocks"][0]["text"]["text"]

        r_user = client.post(
            "/slash_slacker", content=urlencode({**BASE_FORM_DATA, "user_id": "U999", "text": "ping"}), headers=headers
        )
        assert "not authorized" in r_user.json()["blocks"][0]["text"]["text"]
        assert events == []

        # Custom sync and async guards
        @slash.add_guard
        def block_secret(req: SlashSlackerRequest):
            if req.text and "deny" in req.text:
                return "Denied by sync guard"
            return None

        async def block_async(req: SlashSlackerRequest):
            if req.text and "boom" in req.text:
                raise RuntimeError("guard crash")
            if req.text and "async" in req.text:
                return "Denied by async guard"
            return None

        slash.add_guard(block_async)

        r_sync = client.post(
            "/slash_slacker", content=urlencode({**BASE_FORM_DATA, "text": "ping deny"}), headers=headers
        )
        assert r_sync.json()["blocks"][0]["text"]["text"] == "Denied by sync guard"

        r_async = client.post(
            "/slash_slacker", content=urlencode({**BASE_FORM_DATA, "text": "ping async"}), headers=headers
        )
        assert r_async.json()["blocks"][0]["text"]["text"] == "Denied by async guard"

        with caplog.at_level("ERROR", logger="slash_slacker"):
            r_crash = client.post(
                "/slash_slacker", content=urlencode({**BASE_FORM_DATA, "text": "ping boom"}), headers=headers
            )
        assert "internal error" in r_crash.json()["blocks"][0]["text"]["text"]
        assert "guard crash" in caplog.text
        assert events == []

    def test_options_quotes_defaults_aliases_and_case_insensitive(self):
        captured: list[tuple[str, dict[str, Any]]] = []
        slash = SlashSlacker(dev=True, case_insensitive=True)

        @slash.command("notify", aliases=["ntf"])
        def notify(
            target: str = String(),
            message: str = String(default="ping"),
            limit: int = Option(arg_type=Int(minimum=1), default=5),
            tag: str = Option(default="general"),
            loud: bool = Flag(),
        ):
            out = f"{target}|{message}|{limit}|{tag}"
            return out.upper() if loud else out

        with (
            patch(
                "slash_slacker.slash_slacker.aiohttp.ClientSession",
                side_effect=lambda *_a, **_kw: _FakeSession(captured),
            ),
            TestClient(slash.get_fast_api()) as client,
        ):
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            resp = client.post(
                "/slash_slacker",
                content=urlencode(
                    {
                        **BASE_FORM_DATA,
                        "text": 'NTF alice "deploy complete" --limit 10 --tag="ops team" --loud',
                    }
                ),
                headers=headers,
            )
            assert resp.status_code == 201
            assert captured[-1][1]["blocks"][0]["text"]["text"] == "ALICE|DEPLOY COMPLETE|10|OPS TEAM"

            # Omitted optional message + omitted options use defaults
            resp2 = client.post(
                "/slash_slacker",
                content=urlencode({**BASE_FORM_DATA, "text": "notify bob"}),
                headers=headers,
            )
            assert resp2.status_code == 201
            assert captured[-1][1]["blocks"][0]["text"]["text"] == "bob|ping|5|general"

            # Missing option value returns actionable error
            resp3 = client.post(
                "/slash_slacker",
                content=urlencode({**BASE_FORM_DATA, "text": "notify bob --limit"}),
                headers=headers,
            )
            assert resp3.status_code == 200
            assert "requires a value" in resp3.json()["blocks"][0]["text"]["text"]

        # Duplicate alias rejected
        with pytest.raises(DuplicateCommandException):
            slash.command("other", aliases=["ntf"])(lambda: "x")

        # Required parameter after optional parameter rejected
        with pytest.raises(InvalidDefaultValueException):

            @slash.command("bad_order")
            def bad_order(a: str = "x", b: int = Int()):
                return f"{a}:{b}"

    def test_get_router_health_path_allowed_hosts_and_reject_replays(self):
        with pytest.raises(ValueError, match="allowed_response_hosts"):
            SlashSlacker(dev=True, allowed_response_hosts=[])
        with pytest.raises(ValueError, match="Invalid response host"):
            SlashSlacker(dev=True, allowed_response_hosts=["https://hooks.slack.com"])
        with pytest.raises(ValueError, match="max_concurrency"):
            SlashSlacker(dev=True, max_concurrency=0)

        secret = "gov-secret"
        slash = SlashSlacker(
            signing_secret=secret,
            allowed_response_hosts={"hooks.slack-gov.com"},
            health_path="/healthz",
            reject_replays=True,
        )

        @slash.command("ping")
        def ping():
            return "pong"

        parent = FastAPI(lifespan=slash.lifespan)
        parent.include_router(slash.get_router())

        with TestClient(parent) as client:
            health = client.get("/healthz")
            assert health.status_code == 200
            assert health.json() == {"status": "ok"}

            gov_body = urlencode(
                {**BASE_FORM_DATA, "response_url": "https://hooks.slack-gov.com/commands/T1/2/3", "text": "help"}
            )
            headers = _signed_headers(secret, gov_body)
            assert client.post("/slash_slacker", content=gov_body, headers=headers).status_code == 200
            # Replaying the exact same signed request is rejected
            assert client.post("/slash_slacker", content=gov_body, headers=headers).status_code == 403

            std_body = urlencode(
                {**BASE_FORM_DATA, "response_url": "https://hooks.slack.com/commands/T1/2/3", "text": "help"}
            )
            assert (
                client.post("/slash_slacker", content=std_body, headers=_signed_headers(secret, std_body)).status_code
                == 400
            )

    async def test_max_concurrency_caps_parallel_executions(self):
        slash = SlashSlacker(dev=True, max_concurrency=1)
        active = 0
        max_active = 0
        captured: list[tuple[str, dict[str, Any]]] = []
        session = _FakeSession(captured)

        @slash.command("slow")
        async def slow():
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.05)
            active -= 1
            return "done"

        cmd = slash.commands["slow"]
        cmd._http_session_provider = lambda: session  # type: ignore[assignment, return-value]
        req = SlashSlackerRequest(**{**BASE_FORM_DATA, "text": "slow"})
        await asyncio.gather(
            cmd.execute([], set(), set(), req),
            cmd.execute([], set(), set(), req),
            cmd.execute([], set(), set(), req),
        )
        assert max_active == 1
        assert len(captured) == 3
