import argparse
import http.client
import threading
from http.server import HTTPServer
from unittest.mock import MagicMock, patch

import aiohttp
import pytest

from slash_slacker import mock_slack


class TestMockSlackCallbackHandler:
    def _run_server(self, *, open_browser: bool = True) -> tuple[HTTPServer, threading.Thread, int]:
        class _Handler(mock_slack.CallbackHandler):
            pass

        _Handler.open_browser = open_browser
        server = HTTPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, port

    def test_valid_json_post_opens_block_builder(self):
        server, thread, port = self._run_server()
        try:
            with patch.object(mock_slack, "_open_slack_block_builder") as mock_open:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    "/",
                    body=b'{"blocks": []}',
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                resp.read()
                conn.close()
                assert resp.status == 200
                mock_open.assert_called_once_with(data={"blocks": []})
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_no_browser_prints_json(self, capsys: pytest.CaptureFixture[str]):
        server, thread, port = self._run_server(open_browser=False)
        try:
            with patch.object(mock_slack, "_open_slack_block_builder") as mock_open:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    "/",
                    body=b'{"blocks": [{"type": "divider"}]}',
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                resp.read()
                conn.close()
                assert resp.status == 200
                mock_open.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        out = capsys.readouterr().out
        assert '"type": "divider"' in out

    def test_missing_content_length_returns_411(self):
        server, thread, port = self._run_server()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("POST", "/")
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            conn.close()
            assert resp.status == 411
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_invalid_content_length_returns_400(self):
        server, thread, port = self._run_server()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("POST", "/")
            conn.putheader("Content-Length", "not-a-number")
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            conn.close()
            assert resp.status == 400
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_negative_content_length_returns_400(self):
        server, thread, port = self._run_server()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("POST", "/")
            conn.putheader("Content-Length", "-1")
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            conn.close()
            assert resp.status == 400
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_oversized_body_returns_413(self):
        server, thread, port = self._run_server()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("POST", "/")
            conn.putheader("Content-Length", str(mock_slack.MAX_CALLBACK_BODY_SIZE + 1))
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            conn.close()
            assert resp.status == 413
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_non_dict_json_returns_400(self):
        server, thread, port = self._run_server()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/",
                body=b'["not", "an", "object"]',
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            resp.read()
            conn.close()
            assert resp.status == 400
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_invalid_json_returns_400(self):
        server, thread, port = self._run_server()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/",
                body=b"{not-json",
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            resp.read()
            conn.close()
            assert resp.status == 400
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def test_open_slack_block_builder_does_not_mutate_input():
    data = {"blocks": [{"type": "divider"}], "response_type": "ephemeral"}
    with patch.object(mock_slack.webbrowser, "open") as mock_browser:
        mock_slack._open_slack_block_builder(data)
    assert data == {"blocks": [{"type": "divider"}], "response_type": "ephemeral"}
    mock_browser.assert_called_once()
    assert "response_type" not in mock_browser.call_args.args[0]


def test_parse_args_defaults_and_options():
    defaults = mock_slack._parse_args([])
    assert defaults.port == 9002
    assert defaults.path == "/slash_slacker"
    assert defaults.callback_port == mock_slack._CALLBACK_SERVER_PORT
    assert defaults.no_browser is False

    custom = mock_slack._parse_args(["--port", "8080", "--path", "/hook", "--callback-port", "9999", "--no-browser"])
    assert custom.port == 8080
    assert custom.path == "/hook"
    assert custom.callback_port == 9999
    assert custom.no_browser is True


class _FakeAioResponse:
    def __init__(self, status: int, raw: bytes):
        self.status = status
        self._raw = raw

    async def __aenter__(self) -> "_FakeAioResponse":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def read(self) -> bytes:
        return self._raw


class _FakeAioSession:
    def __init__(self, resp: _FakeAioResponse | None = None, error: Exception | None = None):
        self._resp = resp
        self._error = error

    async def __aenter__(self) -> "_FakeAioSession":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def post(self, _url: str, data: dict[str, object]) -> _FakeAioResponse:
        del data
        if self._error is not None:
            raise self._error
        assert self._resp is not None
        return self._resp


async def test_send_message_statuses_and_errors(capsys: pytest.CaptureFixture[str]):
    # 200 JSON prints when open_browser=False
    with patch.object(
        mock_slack.aiohttp,
        "ClientSession",
        return_value=_FakeAioSession(_FakeAioResponse(200, b'{"blocks": []}')),
    ):
        await mock_slack._send_message(9002, "/slash_slacker", {"text": "ping"}, open_browser=False)
    assert '"blocks": []' in capsys.readouterr().out

    # 201 empty body returns silently
    with patch.object(
        mock_slack.aiohttp,
        "ClientSession",
        return_value=_FakeAioSession(_FakeAioResponse(201, b"")),
    ):
        await mock_slack._send_message(9002, "/slash_slacker", {"text": "ping"}, open_browser=False)
    assert capsys.readouterr().out == ""

    # Non-200/201 prints failure message
    with patch.object(
        mock_slack.aiohttp,
        "ClientSession",
        return_value=_FakeAioSession(_FakeAioResponse(500, b"boom")),
    ):
        await mock_slack._send_message(9002, "/slash_slacker", {"text": "ping"}, open_browser=False)
    assert "HTTP 500" in capsys.readouterr().out

    # ClientError prints failure message instead of crashing
    with patch.object(
        mock_slack.aiohttp,
        "ClientSession",
        return_value=_FakeAioSession(error=aiohttp.ClientError("refused")),
    ):
        await mock_slack._send_message(9002, "/slash_slacker", {"text": "ping"}, open_browser=False)
    assert "Request failed:" in capsys.readouterr().out

    # TimeoutError prints failure message instead of crashing
    with patch.object(
        mock_slack.aiohttp,
        "ClientSession",
        return_value=_FakeAioSession(error=TimeoutError("timed out")),
    ):
        await mock_slack._send_message(9002, "/slash_slacker", {"text": "ping"}, open_browser=False)
    assert "Request failed:" in capsys.readouterr().out

    # Non-dict JSON receipt fails gracefully without crashing
    with patch.object(
        mock_slack.aiohttp,
        "ClientSession",
        return_value=_FakeAioSession(_FakeAioResponse(200, b'["not", "a", "dict"]')),
    ):
        await mock_slack._send_message(9002, "/slash_slacker", {"text": "ping"}, open_browser=False)
    assert "expected JSON object" in capsys.readouterr().out


def test_main_shuts_down_server_on_keyboard_interrupt():
    fake_server = MagicMock(spec=HTTPServer)
    fake_args = argparse.Namespace(port=9002, path="/slash_slacker", callback_port=9863, no_browser=True)

    with (
        patch.object(mock_slack, "_parse_args", return_value=fake_args),
        patch.object(mock_slack, "HTTPServer", return_value=fake_server),
        patch("builtins.input", side_effect=KeyboardInterrupt),
    ):
        mock_slack.main()

    fake_server.shutdown.assert_called_once()
    fake_server.server_close.assert_called_once()
