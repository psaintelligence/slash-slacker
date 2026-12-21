# PSA Intelligence Slash Slacker

[![PyPI](https://img.shields.io/pypi/v/slash-slacker.svg)](https://pypi.org/project/slash-slacker/)
[![Python](https://img.shields.io/pypi/pyversions/slash-slacker.svg)](https://pypi.org/project/slash-slacker/)
[![Tests](https://github.com/psaintelligence/slash-slacker/actions/workflows/project-tests.yml/badge.svg?branch=main)](https://github.com/psaintelligence/slash-slacker/actions/workflows/project-tests.yml)
[![Docs](https://github.com/psaintelligence/slash-slacker/actions/workflows/docs.yml/badge.svg?branch=main)](https://github.com/psaintelligence/slash-slacker/actions/workflows/docs.yml)
[![License](https://img.shields.io/github/license/psaintelligence/slash-slacker.svg)](https://github.com/psaintelligence/slash-slacker/blob/main/LICENSE)

A Python/FastAPI framework for building Slack slash-command bots — maintained by **[PSA Intelligence](https://github.com/psaintelligence)** as a fork of [`henryivesjones/slash-slack`](https://github.com/henryivesjones/slash-slack).

Get input parsing and validation, command routing, async responses, auto-generated help dialogs, 3-tier response visibility, async-safe request context access, and Slack Block Kit message formatting out of the box.

Documentation: **[https://psaintelligence.github.io/slash-slacker/](https://psaintelligence.github.io/slash-slacker/)**

`slash-slacker` is a web server with a single endpoint (by default `/slash_slacker`). In order to connect the Slack Slash command with the `slash-slacker` server, the server must be publicly accessible and configured with Slack. See the [Slack slash command documentation](https://api.slack.com/interactivity/slash-commands).

```python
# EX: /slash-slacker math 10 * 10
# Response: 100.0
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
        return x / y
```

View the step-by-step tutorial on the [documentation site](https://psaintelligence.github.io/slash-slacker/tutorial/) (source: [`docs/docs/tutorial.md`](docs/docs/tutorial.md), example app: [`docs/examples/app/`](docs/examples/app/)).

## Why use `slash-slacker`?

Building a Slack slash bot can seem straightforward at first, but several complexities add friction. `slash-slacker` handles them so you can focus on your command handlers.

### Webhook signature verification

`slash-slacker` verifies incoming requests were sent by Slack by validating the request signature. To disable signature verification during local development, pass `dev=True` when creating `SlashSlacker`. OpenAPI schema/docs endpoints (`/docs`, `/redoc`, `/openapi.json`) are disabled by default.

### Command Response Timeout / Async responses

Slack requires the slash-command webhook to respond within 3 seconds. `slash-slacker` responds immediately (`201` when no acknowledge content is configured, or `200` with your custom `acknowledge_response`) and runs the command handler in a background task, posting the final result to `response_url`.

A global default can be set via `acknowledge_response` on `SlashSlacker`, or per command via `@slash.command(..., acknowledge_response=...)`. Values are passed to `blocks._make_block_message` and can be a `str`, `dict` block, `list[str]`, or `list[dict]`. See [`docs/examples/example.py`](docs/examples/example.py) for an example.

### Input Arg / Flag parsing

`slash-slacker` parses command input into pre-defined arguments and flags. Leading em-dash flags (`—help`, `—visible`) created by client auto-formatting are normalized to `--` automatically without altering spaced prose em-dashes (`foo — bar`).

### Auto-generated help

Help dialogs are auto-generated from your commands, arguments, and flags:

- Global help: `/slash-slacker`, `/slash-slacker help`, or `/slash-slacker --help`
- Command help: `/slash-slacker <command> --help`

### 3-tier response visibility

Visibility is resolved in increasing order of precedence:

1. **Global `--visible` flag** — responses are ephemeral by default unless `--visible` is passed.
2. **Command-level default** — `@slash.command("name", visible_in_channel=True)`.
3. **Per-response tuple override** — return `(message, True)` or `(message, False)` from a command handler to override visibility dynamically.

### Request context access

Access the incoming `SlashSlackerRequest` either by:

- Adding a parameter annotated as `SlashSlackerRequest` to your command handler, or
- Reading `slash.commands["<name>"].slack_request` inside a sync or async handler (backed by a `contextvars.ContextVar` so concurrent async invocations stay isolated).

### Response formatting

Strings are automatically wrapped in Slack Block Kit `mrkdwn` sections.

## Deployment

`slash-slacker` exposes a FastAPI ASGI app. Serve it with `uvicorn`:

```python
# main.py
import os

from slash_slacker import SlashSlacker

slash = SlashSlacker(signing_secret=os.environ["SLACK_SIGNING_SECRET"])
app = slash.get_fast_api()
```

```bash
uvicorn main:app --port 9002 --reload
```

## Development / Webhook Mocking

A mock Slack webhook client (`mock-slack`) is bundled with `slash-slacker`. Pass `dev=True` to disable signature verification while testing locally:

```bash
mock-slack
MSG: echo test
```

## Command Inputs

Command inputs are inferred from the decorated function's parameters:

### Flags

Boolean options that may appear anywhere in the command text (`--flag` or `—flag`). Global flags are `--visible` and `--help`.

### Args

- **`String()`** — when the only non-flag parameter is `String()`, it receives the entire remaining command text.
- **`UnknownLengthList(arg_type=...)`** — collects remaining space-delimited arguments into a typed list (must be the last non-flag parameter).
- **`SlashSlackerRequest`** — injects the full request payload.

## Screenshots

### Global Help

![Global Help Example](docs/docs/assets/img/examples/global_help.png)

### Command Help

![Math Command Help Example](docs/docs/assets/img/examples/math_command_help.png)

### Command Invocation

![Math Command Usage Example](docs/docs/assets/img/examples/math_command_usage.png)

### Command Parsing Error

![Math Command Parse Error Example](docs/docs/assets/img/examples/math_command_parse_error.png)

## Development & Testing

All `Makefile` targets use isolated `uv` virtual environments outside the repository:

```bash
make setup       # Create isolated venv and sync dev dependencies
make lint        # Run ruff check and ruff format --check
make typecheck   # Run basedpyright
make test        # Run offline pytest suite
make build       # Build sdist and wheel
make smoke-wheel # Smoke-test built wheel in temp venv
make docs-build  # Build Zensical site (--clean --strict)
```

## License

Licensed under the **GPL-3.0-or-later** license — see [`LICENSE`](LICENSE). Originally authored by Henry Jones ([`henryivesjones/slash-slack`](https://github.com/henryivesjones/slash-slack)) and maintained as a fork by [PSA Intelligence](https://github.com/psaintelligence).
