import asyncio
import inspect
import logging
import math
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Coroutine, Iterable
from contextlib import asynccontextmanager
from typing import Any, get_type_hints
from urllib.parse import parse_qsl

import aiohttp
from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .arg_types import (
    BaseArgType,
    FlagType,
    FloatType,
    IntType,
    OptionType,
    StringType,
    UnknownLengthListType,
)
from .blocks import _make_block_message  # pyright: ignore[reportPrivateUsage]
from .exceptions import (
    DuplicateCommandException,
    InvalidAnnotationException,
    InvalidDefaultValueException,
    MultipleSlashSlackerRequestParametersException,
    NoSigningSecretException,
    ParamAfterUnknownLengthListException,
)
from .signature_verifier import SignatureVerifier
from .slash_slacker_command import (
    DEFAULT_CALLBACK_MAX_RETRIES,
    DEFAULT_CALLBACK_RETRY_BACKOFF,
    DEFAULT_CALLBACK_TIMEOUT,
    SlashSlackerCommand,
    _tokenize_args,  # pyright: ignore[reportPrivateUsage]
    is_valid_response_url,
)
from .slash_slacker_request import SlashSlackerRequest

DEFAULT_MAX_BODY_SIZE = 1024 * 1024  # 1 MiB
_SSL_CHECK_ALLOWED_KEYS = frozenset({"ssl_check", "token"})

GuardResult = None | str | dict[str, Any] | list[Any]
GuardFunction = Callable[[SlashSlackerRequest], GuardResult | Awaitable[GuardResult]]

logger = logging.getLogger("slash_slacker")


async def _read_bounded_body(request: Request, max_body_size: int) -> bytes:
    """Read request body up to ``max_body_size`` bytes, raising HTTP 413 if exceeded."""
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > max_body_size:
                raise HTTPException(status_code=413, detail="Request body too large.")
        except ValueError:
            pass

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > max_body_size:
            raise HTTPException(status_code=413, detail="Request body too large.")
    return bytes(body)


def _is_pure_ssl_check_body(request_body: bytes) -> bool:
    """Return True iff the body is a UTF-8 form payload containing only ``ssl_check=1`` (and optional ``token``)."""
    try:
        decoded = request_body.decode("utf-8")
    except UnicodeDecodeError:
        return False
    form_data = dict(parse_qsl(decoded, keep_blank_values=True))
    return form_data.get("ssl_check") == "1" and set(form_data.keys()).issubset(_SSL_CHECK_ALLOWED_KEYS)


def _normalize_allowed_hosts(hosts: Iterable[str] | None) -> frozenset[str] | None:
    if hosts is None:
        return None
    normalized: set[str] = set()
    for host in hosts:
        cleaned = host.strip().lower()
        if not cleaned or any(c.isspace() for c in cleaned) or "://" in cleaned or "/" in cleaned:
            raise ValueError(f"Invalid response host {host!r}.")
        normalized.add(cleaned)
    if not normalized:
        raise ValueError("allowed_response_hosts must not be empty.")
    return frozenset(normalized)


def _validate_command_token(name: str, *, kind: str = "Command") -> None:
    if not name or any(c.isspace() for c in name):
        raise ValueError(f"{kind} name {name!r} must be a non-empty string without whitespace.")
    if name.startswith(("--", "—")):
        raise ValueError(f"{kind} name {name!r} must not start with '--' or '—'.")
    if name.lower() == "help":
        raise ValueError(f"{kind} name {name!r} is reserved for global help.")


class SlashSlacker:
    """A framework for building Python response servers for Slack slash-command bots."""

    global_flags = {"visible", "help"}
    url_path: str
    description: str
    contact: str | None = None
    app: FastAPI
    router: APIRouter
    commands: dict[str, SlashSlackerCommand]
    _command_lookup: dict[str, str]
    dev: bool
    case_insensitive: bool
    quote_aware: bool
    max_body_size: int
    signature_verifier: SignatureVerifier | None = None
    before_request_functions: list[Callable[..., Any]]
    guards: list[GuardFunction]
    allowed_team_ids: frozenset[str] | None
    allowed_channel_ids: frozenset[str] | None
    allowed_user_ids: frozenset[str] | None
    allowed_response_hosts: frozenset[str] | None
    acknowledge_response: dict[str, Any] | None = None
    _callback_timeout: aiohttp.ClientTimeout
    _callback_max_retries: int
    _callback_retry_backoff: float
    _concurrency_semaphore: asyncio.Semaphore | None
    _http_session: aiohttp.ClientSession | None = None

    def __init__(
        self,
        dev: bool = False,
        signing_secret: str | None = None,
        url_path: str = "/slash_slacker",
        description: str = "",
        contact: str | None = None,
        acknowledge_response: None | str | dict[str, Any] | list[Any] = None,
        max_body_size: int = DEFAULT_MAX_BODY_SIZE,
        callback_timeout: aiohttp.ClientTimeout = DEFAULT_CALLBACK_TIMEOUT,
        *,
        allowed_team_ids: Iterable[str] | None = None,
        allowed_channel_ids: Iterable[str] | None = None,
        allowed_user_ids: Iterable[str] | None = None,
        allowed_response_hosts: Iterable[str] | None = None,
        health_path: str | None = None,
        case_insensitive: bool = False,
        quote_aware: bool = True,
        max_concurrency: int | None = None,
        callback_max_retries: int = DEFAULT_CALLBACK_MAX_RETRIES,
        callback_retry_backoff: float = DEFAULT_CALLBACK_RETRY_BACKOFF,
        reject_replays: bool = False,
    ):
        """Create a Slash Slacker app.

        To disable signature verification set ``dev=True``.
        """
        if isinstance(max_body_size, bool) or max_body_size <= 0:
            raise ValueError("max_body_size must be a positive integer.")
        if max_concurrency is not None and (isinstance(max_concurrency, bool) or max_concurrency <= 0):
            raise ValueError("max_concurrency must be a positive integer.")
        if isinstance(callback_max_retries, bool) or callback_max_retries < 0:
            raise ValueError("callback_max_retries must be a non-negative integer.")
        if (
            isinstance(callback_retry_backoff, bool)
            or not math.isfinite(callback_retry_backoff)
            or callback_retry_backoff < 0
        ):
            raise ValueError("callback_retry_backoff must be a finite non-negative number.")

        self.url_path = url_path
        self.description = description
        self.max_body_size = max_body_size
        self._callback_timeout = callback_timeout
        self._callback_max_retries = callback_max_retries
        self._callback_retry_backoff = callback_retry_backoff
        self._concurrency_semaphore = asyncio.Semaphore(max_concurrency) if max_concurrency is not None else None
        self._http_session = None
        self.commands = {}
        self._command_lookup = {}
        self.dev = dev
        self.case_insensitive = case_insensitive
        self.quote_aware = quote_aware
        self.contact = contact
        self.allowed_team_ids = None if allowed_team_ids is None else frozenset(allowed_team_ids)
        self.allowed_channel_ids = None if allowed_channel_ids is None else frozenset(allowed_channel_ids)
        self.allowed_user_ids = None if allowed_user_ids is None else frozenset(allowed_user_ids)
        self.allowed_response_hosts = _normalize_allowed_hosts(allowed_response_hosts)
        if acknowledge_response is not None:
            ack_block = _make_block_message(acknowledge_response, visible_in_channel=False)
            if ack_block:
                self.acknowledge_response = ack_block

        self.before_request_functions = []
        self.guards = []

        if self.dev:
            logger.info("Running in DEV MODE. Signature verification is disabled.")
        else:
            if signing_secret is None:
                raise NoSigningSecretException(
                    "No signing secret provided. Either disable signature verification "
                    "by running in dev mode, or provide the signing secret."
                )
            if not signing_secret or not signing_secret.strip():
                raise ValueError("signing_secret must be a non-empty, non-whitespace string.")
            self.signature_verifier = SignatureVerifier(signing_secret, reject_replays=reject_replays)

        self.router = APIRouter()

        if health_path is not None:

            @self.router.get(health_path)
            async def health_check() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
                return {"status": "ok"}

        @self.router.post(self.url_path)
        async def slash_slacker(  # pyright: ignore[reportUnusedFunction]
            request: Request,
            background_tasks: BackgroundTasks,
        ) -> Any:
            request_body = await _read_bounded_body(request, self.max_body_size)
            if not self.dev:
                if self.signature_verifier is None:
                    raise HTTPException(status_code=500, detail="Internal Service Error")
                headers_dict = dict(request.headers.items())
                normalized_header_keys = {k.lower() for k in headers_dict}
                has_signature_headers = (
                    "x-slack-signature" in normalized_header_keys
                    or "x-slack-request-timestamp" in normalized_header_keys
                )
                if not has_signature_headers and _is_pure_ssl_check_body(request_body):
                    return Response(status_code=200)
                if not self.signature_verifier.is_valid_request(request_body, headers_dict):
                    raise HTTPException(
                        status_code=403,
                        detail="Unable to verify request signature.",
                    )
            try:
                try:
                    decoded_body = request_body.decode("utf-8")
                except UnicodeDecodeError as e:
                    raise HTTPException(status_code=400, detail="Invalid UTF-8 request body.") from e
                request_form_data = dict(parse_qsl(decoded_body, keep_blank_values=True))
                if request_form_data.get("ssl_check") == "1":
                    return Response(status_code=200)
                try:
                    slash_slacker_request = SlashSlackerRequest(**request_form_data)
                except ValidationError as e:
                    logger.error("Validation of request body failed: %s", e.errors(include_input=False))
                    raise HTTPException(status_code=422, detail="Validation of request body failed.") from e
                if not is_valid_response_url(
                    slash_slacker_request.response_url,
                    dev=self.dev,
                    allowed_hosts=self.allowed_response_hosts,
                ):
                    logger.error("Rejected disallowed response_url: %r", slash_slacker_request.response_url)
                    raise HTTPException(status_code=400, detail="Invalid response_url.")

                denial = await self._check_guards(slash_slacker_request)
                if denial is not None:
                    return denial

                for fn in self.before_request_functions:
                    background_tasks.add_task(self._run_before_request_function, fn, slash_slacker_request)

                peek_command, _, peek_flags = _parse_command_text(slash_slacker_request.text)
                if peek_command == "" or peek_command.lower() == "help":
                    return self._global_help(slash_slacker_request, visible_in_channel="visible" in peek_flags)

                canonical_command = self._resolve_command(peek_command)
                if canonical_command is None:
                    return _make_block_message(
                        _command_not_found(slash_slacker_request),
                        visible_in_channel=False,
                    )

                cmd = self.commands[canonical_command]
                _, args, flags, raw_options, option_error = _parse_command_invocation(
                    slash_slacker_request.text,
                    value_options=cmd.option_names,
                    quote_aware=self.quote_aware,
                )
                global_flags = flags.intersection(self.global_flags)
                if "help" in global_flags:
                    return cmd._help(  # pyright: ignore[reportPrivateUsage]
                        slash_slacker_request=slash_slacker_request,
                        visible_in_channel="visible" in global_flags,
                    )

                parse_result = cmd.parse_args_detailed(args, raw_options, option_error=option_error)
                if parse_result.args is None:
                    return _make_block_message(
                        _invalid_args(
                            slash_slacker_request=slash_slacker_request,
                            command=canonical_command,
                            reason=parse_result.error,
                        ),
                        visible_in_channel=False,
                    )

                background_tasks.add_task(
                    cmd.execute,
                    parse_result.args,
                    flags.difference(self.global_flags),
                    global_flags,
                    slash_slacker_request,
                    parse_result.options,
                )

                return self.make_success_acknowledge_response(canonical_command)
            except HTTPException:
                raise
            except Exception:
                logger.exception("Unhandled error processing slash command request")
                return _make_block_message(self._unable_to_respond(), visible_in_channel=False)

        self.app = FastAPI(
            title="SlashSlacker",
            openapi_url=None,
            redoc_url=None,
            docs_url=None,
            lifespan=self._lifespan,
        )
        self.app.include_router(self.router)

    def _lookup_key(self, name: str) -> str:
        return name.lower() if self.case_insensitive else name

    def _resolve_command(self, name: str) -> str | None:
        return self._command_lookup.get(self._lookup_key(name))

    @asynccontextmanager
    async def _lifespan(self, _app: FastAPI) -> AsyncGenerator[None, None]:
        self._http_session = aiohttp.ClientSession(timeout=self._callback_timeout)
        try:
            yield
        finally:
            await self.close()

    @asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncGenerator[None, None]:
        """Public lifespan context manager for mounting ``get_router()`` into a parent FastAPI app."""
        async with self._lifespan(app):
            yield

    def _get_http_session(self) -> aiohttp.ClientSession:
        if self._http_session is None or self._http_session.closed:
            self._http_session = aiohttp.ClientSession(timeout=self._callback_timeout)
        return self._http_session

    async def close(self) -> None:
        """Close the shared callback HTTP session if open."""
        if self._http_session is not None and not self._http_session.closed:
            await self._http_session.close()
        self._http_session = None

    async def _check_guards(self, slash_slacker_request: SlashSlackerRequest) -> dict[str, Any] | None:
        if self.allowed_team_ids is not None and slash_slacker_request.team_id not in self.allowed_team_ids:
            return _make_block_message("This command is not enabled for your workspace.", visible_in_channel=False)
        if self.allowed_channel_ids is not None and slash_slacker_request.channel_id not in self.allowed_channel_ids:
            return _make_block_message("This command is not enabled in this channel.", visible_in_channel=False)
        if self.allowed_user_ids is not None and slash_slacker_request.user_id not in self.allowed_user_ids:
            return _make_block_message("You are not authorized to run this command.", visible_in_channel=False)

        for guard in self.guards:
            try:
                if inspect.iscoroutinefunction(guard):
                    result: GuardResult = await guard(slash_slacker_request)
                else:
                    raw_result: Any = await asyncio.to_thread(guard, slash_slacker_request)
                    if inspect.isawaitable(raw_result):
                        result = await raw_result
                    else:
                        result = raw_result
            except Exception:
                logger.exception(
                    "Unhandled error in guard function %s",
                    getattr(guard, "__name__", repr(guard)),
                )
                return _make_block_message(self._unable_to_respond(), visible_in_channel=False)
            if result is not None:
                return _make_block_message(result, visible_in_channel=False)
        return None

    async def _run_before_request_function(
        self,
        fn: Callable[[SlashSlackerRequest], Any],
        slash_slacker_request: SlashSlackerRequest,
    ) -> None:
        try:
            if inspect.iscoroutinefunction(fn):
                await fn(slash_slacker_request)
            else:
                result: Any = await asyncio.to_thread(fn, slash_slacker_request)
                if inspect.isawaitable(result):
                    await result
        except Exception:
            logger.exception(
                "Unhandled error in before_request function %s",
                getattr(fn, "__name__", repr(fn)),
            )

    def make_success_acknowledge_response(self, command: str) -> Response:
        kwargs: dict[str, Any] = {"status_code": 200}
        if self.acknowledge_response is not None:
            kwargs["content"] = self.acknowledge_response
        if command in self.commands and self.commands[command].acknowledge_response is not None:
            kwargs["content"] = self.commands[command].acknowledge_response

        if "content" not in kwargs:
            return Response(status_code=201)
        return JSONResponse(**kwargs)

    def get_fast_api(self) -> FastAPI:
        """Get the underlying FastAPI app which should be exported to be run by an ASGI server (e.g., uvicorn)."""
        return self.app

    def get_router(self) -> APIRouter:
        """Get the FastAPI ``APIRouter`` for mounting into an existing FastAPI application."""
        return self.router

    def add_guard(self, func: GuardFunction) -> GuardFunction:
        """Register a pre-execution guard invoked synchronously before routing or command execution.

        Return ``None`` to allow the request, or a Slack message (``str``/``dict``/``list``) to deny it
        with an immediate ephemeral reply. May also be used as a decorator.
        """
        self.guards.append(func)
        return func

    def add_before_request_function(
        self,
        func: Callable[[SlashSlackerRequest], None | Coroutine[Any, Any, None]],
    ) -> None:
        """Register a background hook called after acknowledgement for every valid, allowed request."""
        self.before_request_functions.append(func)

    def command(
        self,
        command: str,
        help: str | None = None,
        summary: str | None = None,
        acknowledge_response: None | str | dict[str, Any] | list[Any] = None,
        visible_in_channel: bool | None = False,
        aliases: Iterable[str] | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator for defining a command within a SlashSlacker app."""
        alias_tuple = tuple(aliases) if aliases is not None else ()

        def decorator_command(func: Callable[..., Any]) -> Callable[..., Any]:
            _validate_command_token(command, kind="Command")
            lookup_key = self._lookup_key(command)
            if command in self.commands or lookup_key in self._command_lookup:
                raise DuplicateCommandException(f"The command {command} has already been registered.")

            seen_alias_keys: set[str] = {lookup_key}
            for alias in alias_tuple:
                _validate_command_token(alias, kind="Alias")
                alias_key = self._lookup_key(alias)
                if alias_key in self._command_lookup or alias_key in seen_alias_keys:
                    raise DuplicateCommandException(f"The command alias {alias} has already been registered.")
                seen_alias_keys.add(alias_key)

            params, flags_and_options, request_arg = _parse_func_params(func)
            flags: list[tuple[str, FlagType, int]] = []
            options: list[tuple[str, OptionType, int]] = []
            for entry_name, entry_type, entry_idx in flags_and_options:
                if entry_name in self.global_flags:
                    raise ValueError(f"Flag '--{entry_name}' is reserved as a global flag.")
                if isinstance(entry_type, OptionType):
                    options.append((entry_name, entry_type, entry_idx))
                else:
                    flags.append((entry_name, entry_type, entry_idx))

            is_async = inspect.iscoroutinefunction(func)
            self.commands[command] = SlashSlackerCommand(
                command=command,
                func=func,
                flags=flags,
                options=options,
                args_type=params,
                request_arg=request_arg,
                help=help,
                summary=summary,
                is_async=is_async,
                acknowledge_response=acknowledge_response,
                visible_in_channel=visible_in_channel,
                dev=self.dev,
                aliases=alias_tuple,
                quote_aware=self.quote_aware,
                allowed_response_hosts=self.allowed_response_hosts,
                http_session_provider=self._get_http_session,
                error_message_provider=self._unable_to_respond,
                callback_timeout=self._callback_timeout,
                callback_max_retries=self._callback_max_retries,
                callback_retry_backoff=self._callback_retry_backoff,
                concurrency_semaphore=self._concurrency_semaphore,
            )
            self._command_lookup[lookup_key] = command
            for alias in alias_tuple:
                self._command_lookup[self._lookup_key(alias)] = command
            return func

        return decorator_command

    def _global_help(
        self, slash_slacker_request: SlashSlackerRequest, visible_in_channel: bool = False
    ) -> dict[str, Any]:
        """Generate the global help for this SlashSlacker bot."""
        _GLOBAL_HELP = f"""
*Help:*
> To view help for a specific command use the `--help` flag
> example: `{slash_slacker_request.command} <command> --help`

> To make a reply visible in the channel use the `--visible` flag
> example: `{slash_slacker_request.command} <command> --visible`

{self.description if self.description else ""}

*Available Commands:*
{self._generate_command_signatures(slash_slacker_request)}
        """.strip()
        return _make_block_message(_GLOBAL_HELP, visible_in_channel=visible_in_channel)

    def _generate_command_signatures(self, slash_slacker_request: SlashSlackerRequest) -> str:
        signature_help_contents: list[str] = []
        for _command_text, command in self.commands.items():
            alias_suffix = f" (aliases: {', '.join(command.aliases)})" if command.aliases else ""
            summary_line = f"> {command.summary}{alias_suffix}" if command.summary else ""
            sig = command._generate_command_signature()  # pyright: ignore[reportPrivateUsage]
            if not summary_line and alias_suffix:
                summary_line = f"> {alias_suffix.strip()}"
            signature_help_contents.append(
                f"""
{summary_line}
> `{slash_slacker_request.command}` {sig}
            """.strip()
            )
        return "\n\n".join(signature_help_contents)

    def _unable_to_respond(self) -> str:
        return f"""
I was unable to respond to your request due to an internal error. Please contact the bot administrator.
{self.contact if self.contact is not None else ""}
    """.strip()


# Some clients auto-convert leading "--" flags into an em-dash "—".
_EM_DASH_FLAG_REGEXP = re.compile(r"""(?:^|(?<=\s))—(?=\S)""")
_FLAG_REGEXP = re.compile(r"""(?:^|(?<=\s))--(?P<flag>\S+?)(?=\s|$)""")


def _parse_command_text(text: str | None) -> tuple[str, str, set[str]]:
    if text is None:
        return "help", "", set()
    text = text.strip()
    text = _EM_DASH_FLAG_REGEXP.sub("--", text)
    flags = set(_FLAG_REGEXP.findall(text))
    text = _FLAG_REGEXP.sub("", text).strip()
    if not text:
        return "", "", flags
    parts = re.split(r"\s+", text, maxsplit=1)
    command = parts[0]
    raw_args = parts[1] if len(parts) > 1 else ""
    args = " ".join(arg for arg in raw_args.split(" ") if arg != "")
    return command, args, flags


def _read_option_value(text: str, pos: int, *, quote_aware: bool) -> tuple[str | None, int]:
    """Read a single (optionally quoted) option value starting at ``pos`` in ``text``."""
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n:
        return None, pos
    if text[pos : pos + 2] == "--" or text[pos] == "—":
        return None, pos

    if quote_aware and text[pos] in ('"', "'"):
        quote = text[pos]
        quote_start = pos
        pos += 1
        buf: list[str] = []
        while pos < n:
            cur = text[pos]
            if cur == "\\" and pos + 1 < n and text[pos + 1] in (quote, "\\"):
                buf.append(text[pos + 1])
                pos += 2
                continue
            if cur == quote and (pos + 1 == n or text[pos + 1].isspace()):
                return "".join(buf), pos + 1
            buf.append(cur)
            pos += 1
        # Unclosed quote: consume first whitespace-delimited token as fallback.
        tokens = _tokenize_args(text[quote_start:pos], quote_aware=False)
        if not tokens:
            return None, pos
        return tokens[0], quote_start + len(tokens[0])

    start = pos
    while pos < n and not text[pos].isspace():
        pos += 1
    return text[start:pos], pos


def _parse_command_invocation(
    text: str | None,
    *,
    value_options: Collection[str] = (),
    quote_aware: bool = True,
) -> tuple[str, str, set[str], dict[str, str], str | None]:
    """Parse command text into ``(command, args, flags, raw_options, option_error)``."""
    if text is None:
        return "help", "", set(), {}, None
    normalized = _EM_DASH_FLAG_REGEXP.sub("--", text.strip())
    if not normalized:
        return "", "", set(), {}, None
    if not value_options:
        command, args, flags = _parse_command_text(text)
        return command, args, flags, {}, None

    option_set = set(value_options)
    flags: set[str] = set()
    raw_options: dict[str, str] = {}
    remaining_segments: list[str] = []
    n = len(normalized)
    i = 0

    while i < n:
        while i < n and normalized[i].isspace():
            if remaining_segments:
                remaining_segments.append(normalized[i])
            i += 1
        if i >= n:
            break

        if normalized[i : i + 2] == "--" and i + 2 < n and not normalized[i + 2].isspace():
            tok_start = i + 2
            eq_pos = -1
            tok_end = tok_start
            while tok_end < n and not normalized[tok_end].isspace():
                if normalized[tok_end] == "=" and eq_pos == -1:
                    eq_pos = tok_end
                    break
                tok_end += 1

            if eq_pos != -1:
                opt_name = normalized[tok_start:eq_pos]
                if opt_name in option_set:
                    if eq_pos + 1 >= n or normalized[eq_pos + 1].isspace():
                        return "", "", flags, raw_options, f"Option '--{opt_name}' requires a value."
                    opt_val, next_pos = _read_option_value(normalized, eq_pos + 1, quote_aware=quote_aware)
                    if opt_val is None:
                        return "", "", flags, raw_options, f"Option '--{opt_name}' requires a value."
                    raw_options[opt_name] = opt_val
                    i = next_pos
                    continue
                while tok_end < n and not normalized[tok_end].isspace():
                    tok_end += 1

            raw_token = normalized[tok_start:tok_end]
            i = tok_end

            if raw_token in option_set:
                opt_val, next_pos = _read_option_value(normalized, i, quote_aware=quote_aware)
                if opt_val is None:
                    return "", "", flags, raw_options, f"Option '--{raw_token}' requires a value."
                raw_options[raw_token] = opt_val
                i = next_pos
                continue

            flags.add(raw_token)
            continue

        # Preserve quoted tokens intact while scanning remaining args.
        if quote_aware and normalized[i] in ('"', "'"):
            quote = normalized[i]
            tok_start = i
            i += 1
            while i < n:
                if normalized[i] == "\\" and i + 1 < n and normalized[i + 1] in (quote, "\\"):
                    i += 2
                    continue
                if normalized[i] == quote and (i + 1 == n or normalized[i + 1].isspace()):
                    i += 1
                    break
                i += 1
            remaining_segments.append(normalized[tok_start:i])
        else:
            tok_start = i
            while i < n and not normalized[i].isspace():
                i += 1
            remaining_segments.append(normalized[tok_start:i])

    cleaned = "".join(remaining_segments).strip()
    if not cleaned:
        return "", "", flags, raw_options, None
    parts = re.split(r"\s+", cleaned, maxsplit=1)
    command = parts[0]
    raw_args = parts[1] if len(parts) > 1 else ""
    args = " ".join(arg for arg in raw_args.split(" ") if arg != "")
    return command, args, flags, raw_options, None


def _parse_func_params(
    func: Callable[..., Any],
) -> tuple[list[tuple[str, BaseArgType, int]], list[tuple[str, FlagType | OptionType, int]], tuple[str, int] | None]:
    has_encountered_unknown_length_list = False
    has_encountered_default = False
    sig = inspect.signature(func)
    try:
        type_hints = get_type_hints(func)
    except Exception:
        type_hints = {}
    params: list[tuple[str, BaseArgType, int]] = []
    flags: list[tuple[str, FlagType | OptionType, int]] = []
    request_arg: tuple[str, int] | None = None
    for index, param in enumerate(sig.parameters.values()):
        name = param.name
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            raise InvalidAnnotationException(f"Function {func.__name__} uses unsupported variadic parameter '{name}'.")
        annotation: Any = type_hints.get(name, None if param.annotation is param.empty else param.annotation)
        default: Any = None if param.default is param.empty else param.default

        if annotation is SlashSlackerRequest:
            if request_arg is not None:
                raise MultipleSlashSlackerRequestParametersException(
                    f"Function {func.__name__} has two SlashSlackerRequest parameters. This is not allowed."
                )
            request_arg = (name, index)
            continue

        if isinstance(default, (FlagType, OptionType)):
            flags.append((name, default, index))
            continue

        if has_encountered_unknown_length_list:
            raise ParamAfterUnknownLengthListException(
                f"Function {func.__name__} has parameter '{name}' "
                "after an UnknownLengthListType param. This is not allowed."
            )

        if default is not None:
            if isinstance(default, BaseArgType):
                if has_encountered_default and not default.has_default:
                    raise InvalidDefaultValueException(
                        f"Function {func.__name__} has required parameter '{name}' after an optional parameter."
                    )
                if default.has_default:
                    has_encountered_default = True
                params.append((name, default, index))
                if isinstance(default, UnknownLengthListType):
                    has_encountered_unknown_length_list = True
                continue
            if isinstance(default, bool):
                raise InvalidDefaultValueException(
                    f"Function {func.__name__} has an invalid default value of ({type(default)})"
                )
            if isinstance(default, str):
                has_encountered_default = True
                params.append((name, StringType(default=default), index))
                continue
            if isinstance(default, float):
                has_encountered_default = True
                params.append((name, FloatType(default=default), index))
                continue
            if isinstance(default, int):
                has_encountered_default = True
                params.append((name, IntType(default=default), index))
                continue
            raise InvalidDefaultValueException(
                f"Function {func.__name__} has an invalid default value of ({type(default)})"
            )

        if has_encountered_default:
            raise InvalidDefaultValueException(
                f"Function {func.__name__} has required parameter '{name}' after an optional parameter."
            )

        if annotation is not None:
            if annotation is str:
                params.append((name, StringType(), index))
                continue
            if annotation is float:
                params.append((name, FloatType(), index))
                continue
            if annotation is int:
                params.append((name, IntType(), index))
                continue

            raise InvalidAnnotationException(
                f"Function {func.__name__} has an invalid annotation of ({annotation}) for {name}"
            )
        params.append((name, StringType(), index))
    return params, flags, request_arg


def _sanitize_echoed_text(text: str | None, max_len: int = 200) -> str:
    if not text:
        return ""
    sanitized = text.replace("`", "'")
    if len(sanitized) > max_len:
        return f"{sanitized[:max_len]}..."
    return sanitized


def _command_not_found(slash_slacker_request: SlashSlackerRequest) -> str:
    safe_text = _sanitize_echoed_text(slash_slacker_request.text)
    return f"""
The command `{slash_slacker_request.command} {safe_text}` did not match any known commands.
To view help run the command `{slash_slacker_request.command} help`
    """.strip()


def _invalid_args(
    slash_slacker_request: SlashSlackerRequest,
    command: str,
    reason: str | None = None,
) -> str:
    safe_text = _sanitize_echoed_text(slash_slacker_request.text)
    reason_block = f"\n{reason}\n" if reason else "\n"
    return f"""
The command run was unable to be processed:{reason_block}```
{slash_slacker_request.command} {safe_text}
```
To view help use the command:
```
{slash_slacker_request.command} {command} --help
```
    """.strip()
