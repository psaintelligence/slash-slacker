import asyncio
import inspect
import logging
import math
from collections.abc import Callable, Collection, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, cast
from urllib.parse import urlsplit

import aiohttp

from .arg_types import (
    BaseArgType,
    FlagType,
    OptionType,
    StringType,
    UnknownLengthListType,
)
from .blocks import _make_block_message  # pyright: ignore[reportPrivateUsage]
from .slash_slacker_request import SlashSlackerRequest

_NL = "\n"

DEFAULT_CALLBACK_TIMEOUT = aiohttp.ClientTimeout(total=10)
DEFAULT_ALLOWED_RESPONSE_HOSTS: frozenset[str] = frozenset({"hooks.slack.com"})
DEFAULT_CALLBACK_MAX_RETRIES = 2
DEFAULT_CALLBACK_RETRY_BACKOFF = 0.5
_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
_MAX_RETRY_AFTER_SECONDS = 30.0

_DEFAULT_ERROR_MESSAGE = (
    "I was unable to respond to your request due to an internal error. Please contact the bot administrator."
)

logger = logging.getLogger("slash_slacker")


@dataclass(frozen=True)
class ParseResult:
    """Structured result of parsing command arguments and key-value options."""

    args: list[Any] | None
    options: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


def is_valid_response_url(
    url: str,
    *,
    dev: bool = False,
    allowed_hosts: Collection[str] | None = None,
) -> bool:
    """Validate that a Slack callback response_url is safe to POST to.

    When ``dev=False``, only ``https://<allowed-host>/<path>`` (with no credentials
    and standard HTTPS port) is permitted to prevent SSRF. By default only
    ``hooks.slack.com`` is allowed.
    When ``dev=True``, any valid ``http://`` or ``https://`` URL with a hostname
    (such as ``http://localhost:9863`` for ``mock-slack``) is allowed.
    """
    url_obj: Any = url
    if not url or not isinstance(url_obj, str):
        return False
    if any(c.isspace() or ord(c) < 0x20 for c in url):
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

    hosts = DEFAULT_ALLOWED_RESPONSE_HOSTS if allowed_hosts is None else frozenset(h.lower() for h in allowed_hosts)
    return (
        parsed.scheme == "https"
        and hostname.lower() in hosts
        and port in (None, 443)
        and parsed.path.startswith("/")
        and len(parsed.path) > 1
    )


def _tokenize_args(text: str, *, quote_aware: bool = True) -> list[str]:
    """Split argument text into tokens, optionally honoring matching quotes around tokens.

    - Quotes only open a quoted token at the start of a token, so apostrophes
      inside words (e.g. ``don't``) stay intact.
    - Inside a quoted token, ``\\"``, ``\\'``, and ``\\\\`` are unescaped.
    - Backslashes outside quotes are preserved literally.
    - If a quote is unclosed, falls back gracefully to ``text.split()``.
    """
    if not quote_aware:
        return text.split()

    tokens: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break

        ch = text[i]
        if ch in ('"', "'"):
            quote = ch
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                cur = text[i]
                if cur == "\\" and i + 1 < n and text[i + 1] in (quote, "\\"):
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if cur == quote:
                    if i + 1 == n or text[i + 1].isspace():
                        closed = True
                        i += 1
                        break
                    # Quote followed immediately by non-whitespace: treat as unclosed fallback.
                    return text.split()
                buf.append(cur)
                i += 1
            if not closed:
                return text.split()
            tokens.append("".join(buf))
        else:
            start = i
            while i < n and not text[i].isspace():
                i += 1
            tokens.append(text[start:i])
    return tokens


def _parse_retry_after(header_value: str | None, fallback: float) -> float:
    if header_value is None:
        return fallback
    try:
        delay = float(header_value.strip())
    except (ValueError, TypeError):
        return fallback
    if not math.isfinite(delay) or delay < 0:
        return fallback
    return min(delay, _MAX_RETRY_AFTER_SECONDS)


class SlashSlackerCommand:
    """Abstraction for running command functions: input parsing, execution, and help."""

    command: str
    help: str | None = None
    summary: str | None = None
    func: Callable[..., Any]
    flags: list[tuple[str, FlagType, int]]
    options: list[tuple[str, OptionType, int]]
    args_type: list[tuple[str, BaseArgType, int]]
    request_arg: tuple[str, int] | None = None
    is_async: bool
    acknowledge_response: dict[str, Any] | None = None
    visible_in_channel: bool = False
    dev: bool = False
    aliases: tuple[str, ...]
    quote_aware: bool
    allowed_response_hosts: frozenset[str] | None
    _slash_slacker_request_var: ContextVar[SlashSlackerRequest | None]
    _http_session_provider: Callable[[], aiohttp.ClientSession] | None
    _error_message_provider: Callable[[], str]
    _callback_timeout: aiohttp.ClientTimeout
    _callback_max_retries: int
    _callback_retry_backoff: float
    _concurrency_semaphore: asyncio.Semaphore | None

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
        acknowledge_response: None | str | dict[str, Any] | list[Any] = None,
        visible_in_channel: bool | None = False,
        dev: bool = False,
        http_session_provider: Callable[[], aiohttp.ClientSession] | None = None,
        error_message_provider: Callable[[], str] | None = None,
        callback_timeout: aiohttp.ClientTimeout = DEFAULT_CALLBACK_TIMEOUT,
        options: list[tuple[str, OptionType, int]] | None = None,
        aliases: Iterable[str] = (),
        quote_aware: bool = True,
        allowed_response_hosts: Collection[str] | None = None,
        callback_max_retries: int = DEFAULT_CALLBACK_MAX_RETRIES,
        callback_retry_backoff: float = DEFAULT_CALLBACK_RETRY_BACKOFF,
        concurrency_semaphore: asyncio.Semaphore | None = None,
    ):
        if isinstance(callback_max_retries, bool) or callback_max_retries < 0:
            raise ValueError("callback_max_retries must be a non-negative integer.")
        if (
            isinstance(callback_retry_backoff, bool)
            or not math.isfinite(callback_retry_backoff)
            or callback_retry_backoff < 0
        ):
            raise ValueError("callback_retry_backoff must be a finite non-negative number.")

        self.command = command
        self.func = func
        self.flags = flags
        self.options = list(options) if options is not None else []
        self.args_type = args_type
        self.request_arg = request_arg
        self.help = help
        self.summary = summary
        self.is_async = is_async
        if acknowledge_response is not None:
            ack_block = _make_block_message(acknowledge_response, visible_in_channel=False)
            if ack_block:
                self.acknowledge_response = ack_block
        self.visible_in_channel = bool(visible_in_channel)
        self.dev = dev
        self.aliases = tuple(aliases)
        self.quote_aware = quote_aware
        self.allowed_response_hosts = (
            None if allowed_response_hosts is None else frozenset(h.lower() for h in allowed_response_hosts)
        )
        self._http_session_provider = http_session_provider
        self._error_message_provider = error_message_provider or (lambda: _DEFAULT_ERROR_MESSAGE)
        self._callback_timeout = callback_timeout
        self._callback_max_retries = callback_max_retries
        self._callback_retry_backoff = callback_retry_backoff
        self._concurrency_semaphore = concurrency_semaphore
        self._slash_slacker_request_var = ContextVar(f"slash_slacker_request_{command}_{id(self)}", default=None)

    @property
    def slack_request(self) -> SlashSlackerRequest | None:
        return self._slash_slacker_request_var.get()

    @property
    def option_names(self) -> frozenset[str]:
        return frozenset(name for name, _, _ in self.options)

    def parse_args_detailed(
        self,
        args: str,
        raw_options: Mapping[str, str] | None = None,
        *,
        option_error: str | None = None,
    ) -> ParseResult:
        """Parse positional arguments and key-value options, returning actionable errors on failure."""
        if option_error is not None:
            return ParseResult(args=None, error=option_error)

        parsed_options: dict[str, Any] = {}
        supplied_options = raw_options or {}
        for opt_name, opt_type, _ in self.options:
            if opt_name in supplied_options:
                parsed_val = opt_type.parse(supplied_options[opt_name])
                if parsed_val is None:
                    return ParseResult(
                        args=None,
                        error=f"Invalid value for option '--{opt_name}': expected {opt_type.arg_type.help_repr()}.",
                    )
                parsed_options[opt_name] = parsed_val
            else:
                parsed_options[opt_name] = opt_type.default

        if len(self.args_type) == 1 and isinstance(self.args_type[0][1], StringType):
            arg_name, arg_type, _ = self.args_type[0]
            if args == "" and arg_type.has_default:
                return ParseResult(args=[arg_type.default_value()], options=parsed_options)
            parsed_single = arg_type.parse(args)
            if parsed_single is None:
                return ParseResult(
                    args=None,
                    error=f"Invalid value for argument '{arg_name}': expected {arg_type.help_repr()}.",
                )
            return ParseResult(args=[parsed_single], options=parsed_options)

        split_args = _tokenize_args(args, quote_aware=self.quote_aware)

        parsed_args: list[Any] = []
        for i, value in enumerate(split_args):
            if i >= len(self.args_type):
                return ParseResult(
                    args=None,
                    error=f"Too many arguments: expected at most {len(self.args_type)}, got {len(split_args)}.",
                )
            arg_name, arg_type, _ = self.args_type[i]
            if isinstance(arg_type, UnknownLengthListType):
                parsed_list = arg_type.parse(split_args[i:])
                if parsed_list is None:
                    return ParseResult(
                        args=None,
                        error=f"Invalid value for argument '{arg_name}': expected {arg_type.help_repr()}.",
                    )
                parsed_args.append(parsed_list)
                break
            parsed_item = arg_type.parse(value)
            if parsed_item is None:
                return ParseResult(
                    args=None,
                    error=f"Invalid value for argument '{arg_name}': expected {arg_type.help_repr()}.",
                )
            parsed_args.append(parsed_item)

        for j in range(len(parsed_args), len(self.args_type)):
            arg_name, arg_type, _ = self.args_type[j]
            if arg_type.has_default:
                parsed_args.append(arg_type.default_value())
            else:
                return ParseResult(
                    args=None,
                    error=f"Missing required argument '{arg_name}' (expected {arg_type.help_repr()}).",
                )

        return ParseResult(args=parsed_args, options=parsed_options)

    def parse_args(self, args: str) -> list[Any] | None:
        """Parse input text for this command utilizing this command's arg schema."""
        return self.parse_args_detailed(args).args

    def _bind_func_args(
        self,
        args: list[Any],
        flags: set[str],
        slash_slacker_request: SlashSlackerRequest,
        options: Mapping[str, Any] | None = None,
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
        for name, opt_type, _ in self.options:
            if options is not None and name in options:
                values[name] = options[name]
            else:
                values[name] = opt_type.default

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

    async def _attempt_post(
        self,
        session: aiohttp.ClientSession,
        response_url: str,
        payload: dict[str, Any],
        *,
        is_final_attempt: bool,
    ) -> tuple[bool, float | None]:
        """Attempt one callback POST. Returns ``(done, retry_delay_override)``."""
        async with session.post(response_url, json=payload, allow_redirects=False) as resp:
            if resp.status == 200:
                return True, None
            body = await resp.text()
            if resp.status in _RETRYABLE_STATUS_CODES and not is_final_attempt:
                retry_after = _parse_retry_after(resp.headers.get("Retry-After"), -1.0) if resp.status == 429 else -1.0
                logger.warning(
                    "Retryable callback error for command '%s' (%s): %s",
                    self.command,
                    resp.status,
                    body,
                )
                return False, retry_after if retry_after >= 0 else None
            logger.error(
                "Received an error when sending request to callback (%s): %s",
                resp.status,
                body,
            )
            return True, None

    async def _post_callback(self, response_url: str, payload: dict[str, Any]) -> None:
        if not is_valid_response_url(response_url, dev=self.dev, allowed_hosts=self.allowed_response_hosts):
            logger.error("Refusing to POST callback to disallowed response_url: %r", response_url)
            return

        total_attempts = 1 + self._callback_max_retries
        for attempt in range(total_attempts):
            is_final_attempt = attempt + 1 >= total_attempts
            retry_override: float | None = None
            try:
                if self._http_session_provider is not None:
                    session = self._http_session_provider()
                    done, retry_override = await self._attempt_post(
                        session,
                        response_url,
                        payload,
                        is_final_attempt=is_final_attempt,
                    )
                else:
                    async with aiohttp.ClientSession(timeout=self._callback_timeout) as session:
                        done, retry_override = await self._attempt_post(
                            session,
                            response_url,
                            payload,
                            is_final_attempt=is_final_attempt,
                        )
                if done:
                    return
            except (aiohttp.ClientError, TimeoutError):
                if is_final_attempt:
                    logger.exception("Failed to send callback response for command '%s'", self.command)
                    return
                logger.warning(
                    "Transient callback error for command '%s' (attempt %d/%d)",
                    self.command,
                    attempt + 1,
                    total_attempts,
                )
            except Exception:
                logger.exception("Failed to send callback response for command '%s'", self.command)
                return

            if not is_final_attempt:
                delay = retry_override if retry_override is not None else self._callback_retry_backoff * (2**attempt)
                if delay > 0:
                    await asyncio.sleep(delay)

    async def _execute_inner(
        self,
        args: list[Any],
        flags: set[str],
        global_flags: set[str],
        slash_slacker_request: SlashSlackerRequest,
        options: Mapping[str, Any] | None = None,
    ) -> None:
        had_error = False
        token = self._slash_slacker_request_var.set(slash_slacker_request)
        try:
            bound = self._bind_func_args(args, flags, slash_slacker_request, options=options)
            if self.is_async:
                response: Any = await self.func(*bound.args, **bound.kwargs)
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
            if isinstance(response, tuple):
                resp_tuple = cast(tuple[Any, ...], response)
                if len(resp_tuple) == 2 and isinstance(resp_tuple[1], bool):
                    response = resp_tuple[0]
                    visible_in_channel = resp_tuple[1]

        payload = _make_block_message(response, visible_in_channel=visible_in_channel)
        if not payload:
            return

        await self._post_callback(slash_slacker_request.response_url, payload)

    async def execute(
        self,
        args: list[Any],
        flags: set[str],
        global_flags: set[str],
        slash_slacker_request: SlashSlackerRequest,
        options: Mapping[str, Any] | None = None,
    ) -> None:
        """Execute this command given already parsed args, flags, global_flags, and options."""
        if not is_valid_response_url(
            slash_slacker_request.response_url,
            dev=self.dev,
            allowed_hosts=self.allowed_response_hosts,
        ):
            logger.error(
                "Refusing to execute command '%s' with disallowed response_url: %r",
                self.command,
                slash_slacker_request.response_url,
            )
            return

        if self._concurrency_semaphore is not None:
            async with self._concurrency_semaphore:
                await self._execute_inner(args, flags, global_flags, slash_slacker_request, options=options)
        else:
            await self._execute_inner(args, flags, global_flags, slash_slacker_request, options=options)

    def _help(self, slash_slacker_request: SlashSlackerRequest, visible_in_channel: bool = False) -> dict[str, Any]:
        """Generate the help text response for this command as Slack Block Kit."""
        alias_line = f"> Aliases: {', '.join(f'`{a}`' for a in self.aliases)}" if self.aliases else ""
        sections: list[str] = []
        if self.summary:
            sections.append(f"*{self.summary}*")
        if self.help:
            sections.append(f"> {self.help}")
        if alias_line:
            sections.append(alias_line)
        sections.append(f"`{slash_slacker_request.command}` {self._generate_command_signature()}")
        if self.args_type:
            sections.append(f"Parameters:\n{self._generate_parameter_help()}")
        if self.options:
            sections.append(f"Options:\n{self._generate_option_help()}")
        if self.flags:
            sections.append(f"Flags:\n{self._generate_flag_help()}")

        return _make_block_message(
            "\n".join(sections).strip(),
            visible_in_channel=visible_in_channel,
        )

    def _generate_command_signature(self) -> str:
        parts = [
            *(f"`{t.global_help_repr(name)}`" for name, t, _ in self.args_type),
            *(f"`{t.global_help_repr(name)}`" for name, t, _ in self.options),
            *(f"`{t.global_help_repr(name)}`" for name, t, _ in self.flags),
        ]
        if not parts:
            return f"`{self.command}`"
        return f"`{self.command}` {' '.join(parts)}"

    def _generate_parameter_help(self) -> str:
        parameter_help_contents: list[str] = []
        for name, arg, _index in self.args_type:
            parameter_help_contents.append(
                f"""
{f"> {arg.help}" if arg.help else ""}
> `{name}`   `{arg.help_repr()}`
            """.strip()
            )
        return (_NL * 2).join(parameter_help_contents)

    def _generate_option_help(self) -> str:
        option_help_contents: list[str] = []
        for name, opt, _index in self.options:
            help_part = f" {opt.help}" if opt.help else ""
            option_help_contents.append(f"> `--{name}`   `{opt.help_repr()}`{help_part}")
        return _NL.join(option_help_contents)

    def _generate_flag_help(self) -> str:
        flag_help_contents: list[str] = []
        for name, flag, _index in self.flags:
            flag_help_contents.append(
                f"""
> `--{name}` {flag.help if flag.help else ""}
            """.strip()
            )
        return _NL.join(flag_help_contents)
