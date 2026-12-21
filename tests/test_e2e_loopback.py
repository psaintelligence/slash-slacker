import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from slash_slacker import Int, Option, SlashSlacker, String

BASE_FORM_DATA = {
    "token": "test",
    "team_id": "T123",
    "team_domain": "example",
    "channel_id": "C123",
    "channel_name": "general",
    "user_id": "U123",
    "user_name": "alice",
    "command": "/slash-slacker",
    "trigger_id": "trigger123",
    "api_app_id": "A123",
}


def test_end_to_end_loopback_callback_with_retries_options_and_quotes():
    received_payloads: list[dict[str, Any]] = []
    attempt_counter = {"count": 0}
    done_event = threading.Event()

    class _LoopbackHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            attempt_counter["count"] += 1
            if attempt_counter["count"] == 1:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"temporary outage")
                return
            if attempt_counter["count"] == 2:
                self.send_response(429)
                self.send_header("Retry-After", "0")
                self.end_headers()
                self.wfile.write(b"rate limited")
                return
            received_payloads.append(json.loads(raw.decode("utf-8")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
            done_event.set()

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), _LoopbackHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        slash = SlashSlacker(
            dev=True,
            callback_max_retries=2,
            callback_retry_backoff=0.0,
        )

        @slash.command("deploy")
        async def deploy(
            service: str = String(),
            note: str = String(default="routine"),
            replicas: int = Option(arg_type=Int(minimum=1), default=1),
        ) -> str:
            return f"deployed {service} x{replicas}: {note}"

        with TestClient(slash.get_fast_api()) as client:
            resp = client.post(
                "/slash_slacker",
                content=urlencode(
                    {
                        **BASE_FORM_DATA,
                        "response_url": f"http://127.0.0.1:{port}/callback",
                        "text": 'deploy api "hotfix rollout" --replicas=3',
                    }
                ),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            assert resp.status_code == 201

        assert done_event.wait(timeout=5)
        deadline = time.monotonic() + 2
        while attempt_counter["count"] < 3 and time.monotonic() < deadline:
            time.sleep(0.05)

        assert attempt_counter["count"] == 3
        assert len(received_payloads) == 1
        assert received_payloads[0]["text"] == "deployed api x3: hotfix rollout"
        assert received_payloads[0]["blocks"][0]["text"]["text"] == "deployed api x3: hotfix rollout"
        assert received_payloads[0]["response_type"] == "ephemeral"
        assert slash._http_session is None
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
