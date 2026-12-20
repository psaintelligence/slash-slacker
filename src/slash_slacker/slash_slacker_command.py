import asyncio
import inspect
import logging
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .arg_types import (
    BaseArgType,
    FlagType,
    StringType,
    UnknownLengthListType,
)
from .blocks import _make_block_message
from .slash_slacker_request import SlashSlackerRequest

_NL = "\n"

DEFAULT_CALLBACK_TIMEOUT = aiohttp.ClientTimeout(total=10)
_DEFAULT_ERROR_MESSAGE = (
    "I was unable to respond to your request due to an internal error. Please contact the bot administrator."
)

logger = logging.getLogger("slash_slacker")


def is_valid_response_url(url: str, *, dev: bool = False) -> bool:
    """Validate that a Slack callback response_url is safe to POST to.

    When ``dev=False``, only ``https://hooks.slack.com/<path>`` (with no credentials
    and standard HTTPS port) is permitted to prevent SSRF.
    When ``dev=True``, any valid ``http://`` or ``https://`` URL with a hostname
    (such as ``http://localhost:9863`` for ``mock-slack``) is allowed.
    """
    if not url or not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    if parsed.username is not None or parsed.password is not None:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False

    hostname = parsed.hostname
    if not hostname:
        return False

    if dev:
        return parsed.scheme in ("http", "https")

    return (
        parsed.scheme == "https"
        and hostname == "hooks.slack.com"
        and port in (None, 443)
        and parsed.path.startswith("/")
        and len(parsed.path) > 1
    )


class SlashSlackerCommand:
    """
    Abstraction for running command functions. Input parsing, command execution, and command help live here.
    """

    command: str
    help: str | None = None
    summary: str | None = None
    func: Callable[..., Any]
    flags: list[tuple[str, FlagType, int]]
    args_type: list[tuple[str, BaseArgType, int]]
    request_arg: tuple[str, int] | None = None
    is_async: bool
    acknowledge_response: dict[str, Any] | None = None
    visible_in_channel: bool = False
    dev: bool = False
    _slash_slacker_request_var: ContextVar[SlashSlackerRequest | None]
    _http_session_provider: Callable[[], aiohttp.ClientSession] | None
    _error_message_provider: Callable[[], str]
    _callback_timeout: aiohttp.ClientTimeout

    def __init__(
        self,
        command: str,
        func: Callable[..., Any],
        flags: list[tuple[str, FlagType, int]],
        args_type: list[tuple[str, BaseArgType, int]],
        request_arg: tuple[str, int] | None,
        help: str | None = None,
        summary: str | None = None,
        is_async: bool = False,
        acknowledge_response: None | str | dict[str, Any] = None,
        visible_in_channel: bool | None = False,
        dev: bool = False,
        http_session_provider: Callable[[], aiohttp.ClientSession] | None = None,
        error_message_provider: Callable[[], str] | None = None,
        callback_timeout: aiohttp.ClientTimeout = DEFAULT_CALLBACK_TIMEOUT,
    ):
        self.command = command
        self.func = func
        self.flags = flags
        self.args_type = args_type
        self.request_arg = request_arg
        self.help = help
        self.summary = summary
        self.is_async = is_async
        if acknowledge_response is not None:
            self.acknowledge_response = _make_block_message(acknowledge_response, visible_in_channel=False)
        self.visible_in_channel = bool(visible_in_channel)
        self.dev = dev
        self._http_session_provider = http_session_provider
        self._error_message_provider = error_message_provider or (lambda: _DEFAULT_ERROR_MESSAGE)
        self._callback_timeout = callback_timeout
        self._slash_slacker_request_var = ContextVar(f"slash_slacker_request_{command}_{id(self)}", default=None)

    @property
    def slack_request(self) -> SlashSlackerRequest | None:
        return self._slash_slacker_request_var.get()

    def parse_args(self, args: str) -> list[Any] | None:
        """
        Parse input text for this command utilizing this commands flag and arg schema.
        """
        if len(self.args_type) == 1 and isinstance(self.args_type[0][1], StringType):
            p = self.args_type[0][1].parse(args)
            if p is None:
                return None
            return [p]

        split_args = [arg for arg in args.split(" ") if arg != ""]

        parsed_args: list[Any] = []
        for i, value in enumerate(split_args):
            if i >= len(self.args_type):
                return None
            if isinstance(self.args_type[i][1], UnknownLengthListType):
                parsed_args.append(self.args_type[i][1].parse(split_args[i:]))
                break
            parsed_args.append(self.args_type[i][1].parse(value))

        if len(self.args_type) != len(parsed_args):
            return None
        if None in parsed_args:
            return None
        return parsed_args

    def _hydrate_func_args(
        self,
        args: list[Any],
        flags: set[str],
        slash_slacker_request: SlashSlackerRequest,
    ) -> list[Any]:
        sig = inspect.signature(self.func)
        f_args: list[Any] = [None for _ in range(len(sig.parameters))]
        if self.request_arg is not None:
            _, i = self.request_arg
            f_args[i] = slash_slacker_request

        for i, value in enumerate(args):
            f_args[self.args_type[i][2]] = value
        for name, _, i in self.flags:
            f_args[i] = name in flags
        return f_args

    def _bind_func_args(
        self,
        args: list[Any],
        flags: set[str],
        slash_slacker_request: SlashSlackerRequest,
    ) -> inspect.BoundArguments:
        sig = inspect.signature(self.func)
        values: dict[str, Any] = {}
        if self.request_arg is not None:
            req_name, _ = self.request_arg
            values[req_name] = slash_slacker_request
        for i, value in enumerate(args):
            values[self.args_type[i][0]] = value
        for name, _, _ in self.flags:
            values[name] = name in flags

        pos_args: list[Any] = []
        kw_args: dict[str, Any] = {}
        for param in sig.parameters.values():
            if param.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ):
                pos_args.append(values[param.name])
            elif param.kind == inspect.Parameter.KEYWORD_ONLY:
                kw_args[param.name] = values[param.name]
        return sig.bind(*pos_args, **kw_args)

    async def _post_callback(self, response_url: str, payload: dict[str, Any]) -> None:
        if not is_valid_response_url(response_url, dev=self.dev):
            logger.error("Refusing to POST callback to disallowed response_url: %r", response_url)
            return

        try:
            if self._http_session_provider is not None:
                session = self._http_session_provider()
                async with session.post(response_url, json=payload) as resp:
                    if resp.status != 200:
                        logger.error(
                            "Received an error when sending request to callback (%s): %s",
                            resp.status,
                            await resp.text(),
                        )
            else:
                async with (
                    aiohttp.ClientSession(timeout=self._callback_timeout) as session,
                    session.post(response_url, json=payload) as resp,
                ):
                    if resp.status != 200:
                        logger.error(
                            "Received an error when sending request to callback (%s): %s",
                            resp.status,
                            await resp.text(),
                        )
        except Exception:
            logger.exception("Failed to send callback response for command '%s'", self.command)

    async def execute(
        self,
        args: list[Any],
        flags: set[str],
        global_flags: set[str],
        slash_slacker_request: SlashSlackerRequest,
    ) -> None:
        """
        Executes this command given already parsed args, flags, and global_flags.
        """
        if not is_valid_response_url(slash_slacker_request.response_url, dev=self.dev):
            logger.error(
                "Refusing to execute command '%s' with disallowed response_url: %r",
                self.command,
                slash_slacker_request.response_url,
            )
            return

        had_error = False
        token = self._slash_slacker_request_var.set(slash_slacker_request)
        try:
            bound = self._bind_func_args(args, flags, slash_slacker_request)
            if self.is_async:
                response = await self.func(*bound.args, **bound.kwargs)
            else:
                response = await asyncio.to_thread(self.func, *bound.args, **bound.kwargs)
                if inspect.isawaitable(response):
                    response = await response
        except Exception:
            logger.exception("Unhandled error executing command '%s'", self.command)
            response = self._error_message_provider()
            had_error = True
        finally:
            self._slash_slacker_request_var.reset(token)

        if had_error:
            visible_in_channel = False
        else:
            # Visibility precedence: --visible -> command visible_in_channel -> response (payload, bool) override.
            visible_in_channel = "visible" in global_flags
            if self.visible_in_channel:
                visible_in_channel = True
            if isinstance(response, tuple) and len(response) == 2 and isinstance(response[1], bool):
                response, visible_in_channel = response

        payload = _make_block_message(response, visible_in_channel=visible_in_channel)
        if not payload:
            return

        await self._post_callback(slash_slacker_request.response_url, payload)

    def _help(self, slash_slacker_request: SlashSlackerRequest, visible_in_channel: bool = False) -> dict[str, Any]:
        """
        Generates the help text response for this command. Returns Slack Block Kit.
        """
        _HELP = f"""
{f"*{self.summary}*" if self.summary else ""}
{f"> {self.help}" if self.help else ""}
`{slash_slacker_request.command}` {self._generate_command_signature()}
Parameters:
{self._generate_parameter_help()}
{"Flags:" if len(self.flags) > 0 else ""}
{self._generate_flag_help()}
        """.strip()

        return _make_block_message(
            _HELP,
            visible_in_channel=visible_in_channel,
        )

    def _generate_command_signature(self) -> str:
        return f"""
`{self.command}` {" ".join(f"`{t.global_help_repr(name)}`" for name, t, _ in self.args_type + self.flags)}
        """.strip()

    def _generate_parameter_help(self) -> str:
        parameter_help_contents = []
        for name, arg, _index in self.args_type:
            parameter_help_contents.append(
                f"""
{f"> {arg.help}" if arg.help else ""}
> `{name}`   `{arg.help_repr()}`
            """.strip()
            )
        return (_NL * 2).join(parameter_help_contents)

    def _generate_flag_help(self) -> str:
        flag_help_contents = []
        for name, flag, _index in self.flags:
            flag_help_contents.append(
                f"""
> `--{name}` {flag.help if flag.help else ""}
            """.strip()
            )

        return _NL.join(flag_help_contents)
