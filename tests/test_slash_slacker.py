import time
from typing import Any
from unittest.mock import patch
from urllib.parse import urlencode

import aiohttp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from slash_slacker import SlashSlacker, SlashSlackerRequest
from slash_slacker.exceptions import NoSigningSecretException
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

    async def close(self) -> None:
        self.closed = True

    def post(self, url: str, json: dict[str, Any]) -> _FakeResponse:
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
        assert created_sessions[0].closed is True
        assert len(captured) == 2

    def test_empty_acknowledge_response_returns_201(self):
        slash = SlashSlacker(dev=True)

        @slash.command("ping")
        def ping():
            return "pong"

        resp = slash.make_success_acknowledge_response("ping")
        assert resp.status_code == 201
