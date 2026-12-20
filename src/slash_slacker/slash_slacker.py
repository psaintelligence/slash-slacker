import asyncio
import inspect
import logging
import re
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from typing import Any, get_type_hints
from urllib.parse import parse_qsl

import aiohttp
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .arg_types import (
    BaseArgType,
    FlagType,
    FloatType,
    IntType,
    StringType,
    UnknownLengthListType,
)
from .blocks import _make_block_message
from .exceptions import (
    DuplicateCommandException,
    InvalidAnnotationException,
    InvalidDefaultValueException,
    MultipleSlashSlackerRequestParametersException,
    NoSigningSecretException,
    ParamAfterUnknownLengthListException,
)
from .signature_verifier import SignatureVerifier
from .slash_slacker_command import DEFAULT_CALLBACK_TIMEOUT, SlashSlackerCommand, is_valid_response_url
from .slash_slacker_request import SlashSlackerRequest

DEFAULT_MAX_BODY_SIZE = 1024 * 1024  # 1 MiB
_SSL_CHECK_ALLOWED_KEYS = frozenset({"ssl_check", "token"})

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


class SlashSlacker:
    """
    A framework for building python response servers for Slack slash bot.
    """

    global_flags = {"visible", "help"}
    url_path: str
    description: str
    contact: str | None = None
    app: FastAPI
    commands: dict[str, SlashSlackerCommand]
    dev: bool
    max_body_size: int
    signature_verifier: SignatureVerifier | None = None
    before_request_functions: list[Callable[..., Any]]
    acknowledge_response: dict[str, Any] | None = None
    _callback_timeout: aiohttp.ClientTimeout
    _http_session: aiohttp.ClientSession | None = None

    def __init__(
        self,
        dev: bool = False,
        signing_secret: str | None = None,
        url_path: str = "/slash_slacker",
        description: str = "",
        contact: str | None = None,
        acknowledge_response: None | str | dict[str, Any] = None,
        max_body_size: int = DEFAULT_MAX_BODY_SIZE,
        callback_timeout: aiohttp.ClientTimeout = DEFAULT_CALLBACK_TIMEOUT,
    ):
        """
        Create a Slash Slacker app.
        To disable signature verification set dev=True.

        To respond to the initial request with a non-blank response pass in a value for `acknowledge_response`.
        The value will be passed into `blocks._make_block_message` and should be formatted as such.

        Notes on ``ssl_check=1``:
            Slack periodically sends ``ssl_check=1`` probes (sometimes without signature headers)
            to verify TLS connectivity. When ``dev=False``, an unsigned request whose body contains
            strictly ``ssl_check=1`` (and optionally ``token``) receives an immediate empty ``200 OK``
            without running commands or ``before_request_functions``. Requests carrying signature
            headers are always verified, and any payload with extra fields must pass signature
            verification.
        """
        if max_body_size <= 0:
            raise ValueError("max_body_size must be a positive integer.")

        self.url_path = url_path
        self.description = description
        self.max_body_size = max_body_size
        self._callback_timeout = callback_timeout
        self._http_session = None
        self.app = FastAPI(
            title="SlashSlacker",
            openapi_url=None,
            redoc_url=None,
            docs_url=None,
            lifespan=self._lifespan,
        )
        self.commands = {}
        self.dev = dev
        self.contact = contact
        if acknowledge_response is not None:
            self.acknowledge_response = _make_block_message(acknowledge_response, visible_in_channel=False)

        self.before_request_functions = []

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
            self.signature_verifier = SignatureVerifier(signing_secret)

        @self.app.post(self.url_path)
        async def slash_slacker(request: Request, background_tasks: BackgroundTasks):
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
                    logger.error(e)
                    raise HTTPException(status_code=422, detail="Validation of request body failed.") from e
                if not is_valid_response_url(slash_slacker_request.response_url, dev=self.dev):
                    logger.error("Rejected disallowed response_url: %r", slash_slacker_request.response_url)
                    raise HTTPException(status_code=400, detail="Invalid response_url.")
                for fn in self.before_request_functions:
                    background_tasks.add_task(self._run_before_request_function, fn, slash_slacker_request)
                command, args, flags = _parse_command_text(slash_slacker_request.text)
                if command == "" or command.lower() == "help":
                    return self._global_help(slash_slacker_request, visible_in_channel="visible" in flags)

                if command not in self.commands:
                    return _make_block_message(
                        _command_not_found(slash_slacker_request),
                        visible_in_channel=False,
                    )
                global_flags = flags.intersection(self.global_flags)
                if "help" in global_flags:
                    return self.commands[command]._help(
                        slash_slacker_request=slash_slacker_request,
                        visible_in_channel="visible" in global_flags,
                    )
                parsed_args = self.commands[command].parse_args(args)
                if parsed_args is None:
                    return _make_block_message(
                        _invalid_args(slash_slacker_request=slash_slacker_request, command=command),
                        visible_in_channel=False,
                    )

                background_tasks.add_task(
                    self.commands[command].execute,
                    parsed_args,
                    flags.difference(self.global_flags),
                    global_flags,
                    slash_slacker_request,
                )

                return self.make_success_acknowledge_response(command)
            except HTTPException:
                raise
            except Exception as e:
                logger.error(e)
                return _make_block_message(self._unable_to_respond(), visible_in_channel=False)

    @asynccontextmanager
    async def _lifespan(self, _app: FastAPI) -> AsyncIterator[None]:
        self._http_session = aiohttp.ClientSession(timeout=self._callback_timeout)
        try:
            yield
        finally:
            await self.close()

    def _get_http_session(self) -> aiohttp.ClientSession:
        if self._http_session is None or self._http_session.closed:
            self._http_session = aiohttp.ClientSession(timeout=self._callback_timeout)
        return self._http_session

    async def close(self) -> None:
        """Close the shared callback HTTP session if open."""
        if self._http_session is not None and not self._http_session.closed:
            await self._http_session.close()
        self._http_session = None

    async def _run_before_request_function(
        self,
        fn: Callable[[SlashSlackerRequest], Any],
        slash_slacker_request: SlashSlackerRequest,
    ) -> None:
        try:
            if inspect.iscoroutinefunction(fn):
                await fn(slash_slacker_request)
            else:
                result = await asyncio.to_thread(fn, slash_slacker_request)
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
        """
        Get the underlying fast_api app which should be exported to be run by a wsgi worker (uvicorn).
        """
        return self.app

    def add_before_request_function(
        self,
        func: Callable[[SlashSlackerRequest], None | Coroutine[Any, Any, None]],
    ) -> None:
        """
        Register a function that will be called for every valid request.

        This function should take one argument of the type `SlashSlackerRequest` and return None.

        """
        self.before_request_functions.append(func)

    def command(
        self,
        command: str,
        help: str | None = None,
        summary: str | None = None,
        acknowledge_response: None | str | dict[str, Any] = None,
        visible_in_channel: bool | None = False,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """
        Decorator for defining a command within a SlashSlacker app.

        command (str): The first word used for routing between commands within a SlashSlacker app.
        help    (str): The help content for this command.
        summary (str): The summary/title for this command.

        /slash-slacker command
        """

        def decorator_command(func: Callable[..., Any]) -> Callable[..., Any]:
            if command in self.commands:
                raise DuplicateCommandException(f"The command {command} has already been registered.")
            params, flags, request_arg = _parse_func_params(func)
            is_async = inspect.iscoroutinefunction(func)
            self.commands[command] = SlashSlackerCommand(
                command=command,
                func=func,
                flags=flags,
                args_type=params,
                request_arg=request_arg,
                help=help,
                summary=summary,
                is_async=is_async,
                acknowledge_response=acknowledge_response,
                visible_in_channel=visible_in_channel,
                dev=self.dev,
                http_session_provider=self._get_http_session,
                error_message_provider=self._unable_to_respond,
                callback_timeout=self._callback_timeout,
            )
            return func

        return decorator_command

    def _global_help(
        self, slash_slacker_request: SlashSlackerRequest, visible_in_channel: bool = False
    ) -> dict[str, Any]:
        """
        Generates the global help for this SlashSlacker bot.
        """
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
        signature_help_contents = []
        for _command_text, command in self.commands.items():
            signature_help_contents.append(
                f"""
{f"> {command.summary}" if command.summary else ""}
> `{slash_slacker_request.command}` {command._generate_command_signature()}
            """.strip()
            )
        return "\n\n".join(signature_help_contents)

    def _unable_to_respond(self) -> str:
        return f"""
I was unable to respond to your request due to an internal error. Please contact the bot administrator.
{self.contact if self.contact is not None else ""}
    """.strip()


# Some clients auto-convert leading "--" flags into an em-dash "—".
_EM_DASH_FLAG_REGEXP = re.compile(r"""(?:^|(?<= ))—(?=\S)""")
_FLAG_REGEXP = re.compile(r"""(?:^|(?<= ))--(?P<flag>\S+?)(?:$| )""")


def _parse_command_text(text: str | None) -> tuple[str, str, set[str]]:
    if text is None:
        return "help", "", set()
    text = text.strip()
    text = _EM_DASH_FLAG_REGEXP.sub("--", text)
    flags = set(_FLAG_REGEXP.findall(text))
    text = _FLAG_REGEXP.sub("", text).strip()
    split_text = text.split(" ")
    command = split_text[0]
    args = " ".join([arg for arg in split_text[1:] if arg != ""])
    return command, args, flags


def _parse_func_params(
    func: Callable[..., Any],
) -> tuple[list[tuple[str, BaseArgType, int]], list[tuple[str, FlagType, int]], tuple[str, int] | None]:
    has_encountered_unknown_length_list = False
    sig = inspect.signature(func)
    try:
        type_hints = get_type_hints(func)
    except Exception:
        type_hints = {}
    params: list[tuple[str, BaseArgType, int]] = []
    flags: list[tuple[str, FlagType, int]] = []
    request_arg: tuple[str, int] | None = None
    for index, param in enumerate(sig.parameters.values()):
        name = param.name
        annotation = type_hints.get(name, None if param.annotation is param.empty else param.annotation)
        default = None if param.default is param.empty else param.default

        if annotation is SlashSlackerRequest:
            if request_arg is not None:
                raise MultipleSlashSlackerRequestParametersException(
                    f"Function {func.__name__} has a two SlashSlackerRequest parameters. This is not allowed."
                )
            request_arg = (name, index)
            continue

        if isinstance(default, FlagType):
            flags.append((name, default, index))
            continue

        if has_encountered_unknown_length_list:
            raise ParamAfterUnknownLengthListException(
                f"Function {func.__name__} has a ({type(default)}) param "
                "after an UnknownListType param. This is not allowed."
            )
        if default is not None:
            if isinstance(default, BaseArgType):
                params.append((name, default, index))
                if isinstance(default, UnknownLengthListType):
                    has_encountered_unknown_length_list = True
                continue
            if isinstance(default, bool):
                raise InvalidDefaultValueException(
                    f"Function {func.__name__} has an invalid default value of ({type(default)})"
                )
            if isinstance(default, str):
                params.append((name, StringType(), index))
                continue
            if isinstance(default, float):
                params.append((name, FloatType(), index))
                continue
            if isinstance(default, int):
                params.append((name, IntType(), index))
                continue
            raise InvalidDefaultValueException(
                f"Function {func.__name__} has an invalid default value of ({type(default)})"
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


def _command_not_found(slash_slacker_request: SlashSlackerRequest) -> str:
    return f"""
The command `{slash_slacker_request.command} {slash_slacker_request.text}` did not match any known commands.
To view help run the command `{slash_slacker_request.command} help`
    """.strip()


def _invalid_args(slash_slacker_request: SlashSlackerRequest, command: str) -> str:
    return f"""
The command run was unable to be processed:
```
{slash_slacker_request.command} {slash_slacker_request.text}
```
To view help use the command:
```
{slash_slacker_request.command} {command} --help
```
    """.strip()
