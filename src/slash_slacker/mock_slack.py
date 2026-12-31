#!/usr/bin/env python
import argparse
import asyncio
import contextlib
import json
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, cast

import aiohttp

_CALLBACK_SERVER_PORT = 9863
MAX_CALLBACK_BODY_SIZE = 1024 * 1024  # 1 MiB
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)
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
    open_browser: bool = True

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
        if content_length > MAX_CALLBACK_BODY_SIZE:
            self.send_error(413, "Payload Too Large")
            return
        post_data = self.rfile.read(content_length)
        try:
            payload = json.loads(post_data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_error(400, "Invalid JSON payload")
            return
        if not isinstance(payload, dict):
            self.send_error(400, "JSON payload must be an object")
            return
        _display_response(cast(dict[str, Any], payload), open_browser=self.open_browser)
        self._set_response()

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        return


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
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
    parser.add_argument(
        "--callback-port",
        default=_CALLBACK_SERVER_PORT,
        type=int,
        help="The local port to listen on for async Slack callback payloads.",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Print JSON payloads to stdout instead of opening the Slack Block Kit Builder in a browser.",
    )

    return parser.parse_args(argv)


def _display_response(data: dict[str, Any], *, open_browser: bool = True) -> None:
    if open_browser:
        _open_slack_block_builder(data=data)
    else:
        print(json.dumps(data, indent=2))


def _open_slack_block_builder(data: dict[str, Any]) -> None:
    payload = {k: v for k, v in data.items() if k != "response_type"}
    webbrowser.open(f"{_BASE_URL}{urllib.parse.quote(json.dumps(payload))}", new=0)


def _run_callback_server(server: HTTPServer) -> None:
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


async def _send_message(
    port: int,
    path: str,
    data: dict[str, Any],
    *,
    open_browser: bool = True,
) -> None:
    try:
        async with (
            aiohttp.ClientSession(timeout=_REQUEST_TIMEOUT) as session,
            session.post(f"http://localhost:{port}{path}", data=data) as resp,
        ):
            if resp.status not in (200, 201):
                print(f"Receipt failed (HTTP {resp.status})...")
                return
            raw = await resp.read()
            if not raw:
                return
            receipt_content = json.loads(raw.decode("utf-8"))
            if not isinstance(receipt_content, dict):
                print("Receipt failed: expected JSON object.")
                return
            _display_response(cast(dict[str, Any], receipt_content), open_browser=open_browser)
    except (aiohttp.ClientError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"Request failed: {exc}")


def main() -> None:
    args = _parse_args()
    open_browser = not args.no_browser

    class _ConfiguredCallbackHandler(CallbackHandler):
        pass

    _ConfiguredCallbackHandler.open_browser = open_browser
    server = HTTPServer(("localhost", args.callback_port), _ConfiguredCallbackHandler)
    with ThreadPoolExecutor(max_workers=1) as th:
        th.submit(_run_callback_server, server)

        t_params = {**_BASE_PARAMS, "response_url": f"http://localhost:{args.callback_port}"}
        try:
            while True:
                msg = input("MSG: ")
                t_params["text"] = msg
                asyncio.run(_send_message(args.port, args.path, t_params, open_browser=open_browser))
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
