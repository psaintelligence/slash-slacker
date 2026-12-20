from urllib.parse import urlencode

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from slash_slack import SlashSlack
from slash_slack.exceptions import NoSigningSecretException

BASE_FORM_DATA = {
    "token": "test",
    "team_id": "T123",
    "team_domain": "example",
    "channel_id": "C123",
    "channel_name": "general",
    "user_id": "U123",
    "user_name": "alice",
    "command": "/slash-slack",
    "response_url": "https://example.invalid/callback",
    "trigger_id": "trigger123",
    "api_app_id": "A123",
}


class TestSlashSlack:
    def test_dev_mode(self):
        SlashSlack(dev=True)
        with pytest.raises(NoSigningSecretException):
            SlashSlack()
        SlashSlack(signing_secret="test")

    def test_decorator_registration(self):
        slash = SlashSlack(dev=True)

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
        slash = SlashSlack(dev=True)
        assert isinstance(slash.get_fast_api(), FastAPI)

    def test_docs_endpoints_disabled(self):
        slash = SlashSlack(dev=True)
        client = TestClient(slash.get_fast_api())
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404

    def test_bare_command_without_text_returns_global_help(self):
        slash = SlashSlack(dev=True)

        @slash.command("ping", summary="Ping command")
        def ping():
            return "pong"

        client = TestClient(slash.get_fast_api())
        resp = client.post(
            "/slash_slack",
            content=urlencode(BASE_FORM_DATA),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["response_type"] == "ephemeral"
        assert "*Available Commands:*" in body["blocks"][0]["text"]["text"]

        resp_empty = client.post(
            "/slash_slack",
            content=urlencode({**BASE_FORM_DATA, "text": ""}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp_empty.status_code == 200
        assert "*Available Commands:*" in resp_empty.json()["blocks"][0]["text"]["text"]

    def test_ssl_check_returns_200(self):
        slash = SlashSlack(dev=True)
        client = TestClient(slash.get_fast_api())
        resp = client.post(
            "/slash_slack",
            content=urlencode({"ssl_check": "1"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 200

    def test_empty_acknowledge_response_returns_201(self):
        slash = SlashSlack(dev=True)

        @slash.command("ping")
        def ping():
            return "pong"

        resp = slash.make_success_acknowledge_response("ping")
        assert resp.status_code == 201
