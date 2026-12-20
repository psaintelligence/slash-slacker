import http.client
import threading
from http.server import HTTPServer
from unittest.mock import MagicMock, patch

from slash_slacker import mock_slack


class TestMockSlackCallbackHandler:
    def _run_server(self) -> tuple[HTTPServer, threading.Thread, int]:
        server = HTTPServer(("127.0.0.1", 0), mock_slack.CallbackHandler)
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


def test_main_shuts_down_server_on_keyboard_interrupt():
    fake_server = MagicMock(spec=HTTPServer)

    with (
        patch.object(mock_slack, "_parse_args", return_value=(9002, "/slash_slacker")),
        patch.object(mock_slack, "HTTPServer", return_value=fake_server),
        patch("builtins.input", side_effect=KeyboardInterrupt),
    ):
        mock_slack.main()

    fake_server.shutdown.assert_called_once()
    fake_server.server_close.assert_called_once()
