import logging
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

import aiohttp

from .arg_types import (
    BaseArgType,
    FlagType,
    StringType,
    UnknownLengthListType,
)
from .blocks import _make_block_message
from .slash_slack_request import SlashSlackRequest

_NL = "\n"

logger = logging.getLogger("slash_slack")


class SlashSlackCommand:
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
    _slash_slack_request_var: ContextVar[SlashSlackRequest | None]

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
        self._slash_slack_request_var = ContextVar(f"slash_slack_request_{command}_{id(self)}", default=None)

    @property
    def slack_request(self) -> SlashSlackRequest | None:
        return self._slash_slack_request_var.get()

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
        slash_slack_request: SlashSlackRequest,
    ) -> list[Any]:
        f_args: list[Any] = [None for _ in range(self.func.__code__.co_argcount)]
        if self.request_arg is not None:
            _, i = self.request_arg
            f_args[i] = slash_slack_request

        for i, value in enumerate(args):
            f_args[self.args_type[i][2]] = value
        for name, _, i in self.flags:
            f_args[i] = name in flags
        return f_args

    async def execute(
        self,
        args: list[Any],
        flags: set[str],
        global_flags: set[str],
        slash_slack_request: SlashSlackRequest,
    ) -> None:
        """
        Executes this command given already parsed args, flags, and global_flags.
        """
        token = self._slash_slack_request_var.set(slash_slack_request)
        try:
            f_args = self._hydrate_func_args(args, flags, slash_slack_request)
            response = await self.func(*f_args) if self.is_async else self.func(*f_args)
        finally:
            self._slash_slack_request_var.reset(token)

        # Visibility precedence: global --visible -> command visible_in_channel -> response (payload, bool) override.
        visible_in_channel = "visible" in global_flags
        if self.visible_in_channel:
            visible_in_channel = True
        if isinstance(response, tuple) and len(response) == 2 and isinstance(response[1], bool):
            response, visible_in_channel = response

        async with (
            aiohttp.ClientSession() as session,
            session.post(
                slash_slack_request.response_url,
                json=_make_block_message(response, visible_in_channel=visible_in_channel),
            ) as resp,
        ):
            if resp.status != 200:
                logger.error(f"Received an error when sending request to callback ({resp.status}): {await resp.text()}")

    def _help(self, slash_slack_request: SlashSlackRequest, visible_in_channel: bool = False) -> dict[str, Any]:
        """
        Generates the help text response for this command. Returns Slack Block Kit.
        """
        _HELP = f"""
{f"*{self.summary}*" if self.summary else ""}
{f"> {self.help}" if self.help else ""}
`{slash_slack_request.command}` {self._generate_command_signature()}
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
