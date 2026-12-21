# Slash Slacker

[![PyPI](https://img.shields.io/pypi/v/slash-slacker.svg)](https://pypi.org/project/slash-slacker/)
[![Python](https://img.shields.io/pypi/pyversions/slash-slacker.svg)](https://pypi.org/project/slash-slacker/)
[![Tests](https://github.com/psaintelligence/slash-slacker/actions/workflows/project-tests.yml/badge.svg?branch=main)](https://github.com/psaintelligence/slash-slacker/actions/workflows/project-tests.yml)
[![Docs](https://github.com/psaintelligence/slash-slacker/actions/workflows/docs.yml/badge.svg?branch=main)](https://github.com/psaintelligence/slash-slacker/actions/workflows/docs.yml)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-green.svg)](https://github.com/psaintelligence/slash-slacker/blob/main/LICENSE)

A Python/FastAPI framework for building Slack slash-command bots — maintained as a fork of [`henryivesjones/slash-slack`](https://github.com/henryivesjones/slash-slack) by **[PSA Intelligence Pte Ltd](https://www.psaintelligence.com)**.

Get input parsing and validation, command routing, async responses, auto-generated help dialogs, 3-tier response visibility controls, async-safe request context access, and Slack Block Kit message formatting out of the box.

## Installation

```bash
pip install slash-slacker
# or with uv:
uv add slash-slacker
```

## Quickstart

```python
import os

from slash_slacker import Enum, Float, SlashSlacker

slash = SlashSlacker(signing_secret=os.environ["SLACK_SIGNING_SECRET"])
app = slash.get_fast_api()


@slash.command("math")
def math_fn(
    x: float = Float(),
    symbol: str = Enum(values={"*", "+", "-", "/"}),
    y: float = Float(),
):
    if symbol == "*":
        return x * y
    if symbol == "+":
        return x + y
    if symbol == "-":
        return x - y
    if symbol == "/":
        if y == 0:
            return "Cannot divide by zero."
        return x / y
```

## Key Features

- **Webhook signature verification** — validates incoming requests against your Slack signing secret (with optional replay-nonce protection via `reject_replays=True`; bypass with `dev=True` locally).
- **Pre-execution guards & allowlists** — restrict access by team, channel, user, or custom sync/async `@slash.add_guard` hooks before acknowledgement or command execution.
- **Async command execution & retries** — responds within Slack's 3-second timeout (`201` when no acknowledge payload is set, or `200` with custom `acknowledge_response`), caps concurrency with `max_concurrency`, and posts callbacks with `Retry-After` / backoff retries.
- **Args, defaults, options & flags** — declarative types, optional defaults, key-value `Option()` flags (`--limit 10` / `--tag=ops`), quote-aware tokenization, actionable per-argument parse errors, and em-dash normalization (`—help`, `—visible`).
- **Auto-generated help & aliases** — `/slash-slacker`, `/slash-slacker help`, and `/slash-slacker <command> --help`, with command `aliases` and optional `case_insensitive` routing.
- **3-tier response visibility** — ephemeral by default, overridden by `--visible`, command-level `visible_in_channel=True`, or returning `(message, bool)` from a handler.
- **FastAPI composability** — expose `get_fast_api()` directly or mount `get_router()` with `slash.lifespan` and an optional `health_path`.
- **Request context access** — inject `SlashSlackerRequest` as a handler parameter or read `slash.commands[name].slack_request` (backed by `ContextVar` for concurrent async safety).
- **Block Kit formatting** — splits long `mrkdwn` strings at Slack's 3,000-character limit, enforces the 50-block cap, passes through `{"blocks": [...]}` dicts, and adds `text` notification fallbacks.

## Complete Example

The example below demonstrates global and per-command `acknowledge_response`, `String` + `Flag`, `Float` + `Enum`, and `UnknownLengthList` (also available at [`docs/examples/example.py`](https://github.com/psaintelligence/slash-slacker/blob/main/docs/examples/example.py)):

```python
from slash_slacker import Enum, Flag, Float, SlashSlacker, String, UnknownLengthList

slash = SlashSlacker(
    dev=True,
    description="A python framework for slack slash bots.",
    acknowledge_response="Working on your request...",
)
app = slash.get_fast_api()


@slash.command(
    "echo",
    summary="Echo",
    help="Returns the provided text (made upper or lower case)",
)
def test_fn(
    content: str = String(help="The content which will be echoed"),
    upper: bool = Flag(help="Converts the input text to all UPPERCASE"),
    lower: bool = Flag(help="Converts the input text to all lowercase"),
):
    if upper:
        return content.upper()
    if lower:
        return content.lower()

    return content


@slash.command(
    "math",
    summary="Performs basic arithmetic between two numbers",
    acknowledge_response="Responding to a math request...",
)
def math_fn(
    x: float = Float(help="A number."),
    symbol: str = Enum(values={"*", "+", "-", "/"}, help="The arithmetic operation to use."),
    y: float = Float(help="A number."),
):
    if symbol == "*":
        return x * y
    if symbol == "+":
        return x + y
    if symbol == "-":
        return x - y
    if symbol == "/":
        if y == 0:
            return "Cannot divide by zero."
        return x / y


@slash.command(
    "avg",
    summary="Return the average of the given numbers",
    help="EX: `avg 90 100 110.9`",
)
def unknown(
    nums: list[float] = UnknownLengthList(arg_type=Float(), help="The numbers to average."),
):
    return f"The avg of the given numbers is {sum(nums) / len(nums)}"
```
