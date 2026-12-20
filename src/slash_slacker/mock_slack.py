#!/usr/bin/env python
import argparse
import asyncio
import contextlib
import json
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import aiohttp

_CALLBACK_SERVER_PORT = 9863
_BASE_PARAMS: dict[str, Any] = {
    "token": "gIkuvaNzQIHg97ATvDxqgjtO",
    "team_id": "T0001",
    "team_domain": "example",
    "enterprise_id": "E0001",
    "enterprise_name": "Example Corp",
    "channel_id": "C2147483705",
    "channel_name": "test",
    "user_id": "U2147483697",
    "user_name": "John Doe",
    "command": "/slash-slacker",
    "text": None,
    "response_url": f"http://localhost:{_CALLBACK_SERVER_PORT}",
    "trigger_id": "13345224609.738474920.8088930838d88f008e0",
    "api_app_id": "A123456",
}

_BASE_URL = "https://app.slack.com/block-kit-builder/#"


class CallbackHandler(BaseHTTPRequestHandler):
    def _set_response(self) -> None:
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()

    def do_POST(self) -> None:
        raw_content_length = self.headers.get("Content-Length")
        if raw_content_length is None:
            self.send_error(411, "Length Required")
            return
        try:
            content_length = int(raw_content_length)
        except ValueError:
            self.send_error(400, "Invalid Content-Length header")
            return
        if content_length < 0:
            self.send_error(400, "Invalid Content-Length header")
            return
        post_data = self.rfile.read(content_length)
        try:
            payload = json.loads(post_data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_error(400, "Invalid JSON payload")
            return
        _open_slack_block_builder(data=payload)
        self._set_response()

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        return


def _parse_args() -> tuple[int, str]:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--port",
        default=9002,
        type=int,
        help="The port which the SlashSlacker server is running.",
    )
    parser.add_argument(
        "--path",
        default="/slash_slacker",
        help="The path which the SlashSlacker server is listening.",
    )

    args = parser.parse_args()
    return args.port, args.path


def _open_slack_block_builder(data: dict[str, Any]) -> None:
    data.pop("response_type", None)
    webbrowser.open(f"{_BASE_URL}{urllib.parse.quote(json.dumps(data))}", new=0)


def _run_callback_server(server: HTTPServer) -> None:
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


async def _send_message(port: int, path: str, data: dict[str, Any]) -> None:
    async with aiohttp.ClientSession() as session, session.post(f"http://localhost:{port}{path}", data=data) as resp:
        if resp.status not in (200, 201):
            print("Receipt failed...")
            return
        if resp.content_length == 0:
            return
        receipt_content = await resp.json()
        _open_slack_block_builder(receipt_content)


def main() -> None:
    port, path = _parse_args()
    server = HTTPServer(("localhost", _CALLBACK_SERVER_PORT), CallbackHandler)
    with ThreadPoolExecutor(max_workers=1) as th:
        th.submit(_run_callback_server, server)

        t_params = {**_BASE_PARAMS}
        try:
            while True:
                msg = input("MSG: ")
                t_params["text"] = msg
                asyncio.run(_send_message(port, path, t_params))
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
