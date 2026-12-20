# Deployment & Testing

## Deploying with Uvicorn

`slash-slacker` exposes a FastAPI application via `get_fast_api()` that you can serve with `uvicorn` (OpenAPI `/docs`, `/redoc`, and `/openapi.json` are disabled by default):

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

## Response Visibility & Request Context

### 3-Tier Response Visibility

Visibility is resolved in increasing order of precedence:

1. **Global `--visible` flag** — replies are ephemeral by default unless the user passes `--visible` (auto-converted em-dash `—visible` flags are also recognized).
2. **Command-level default** — set `@slash.command("name", visible_in_channel=True)` to make a command's responses visible in the channel by default.
3. **Per-response tuple override** — return `(message, True)` or `(message, False)` from a command handler to override visibility dynamically for that specific response.

### Accessing `SlashSlackerRequest`

You can access the incoming Slack payload in two ways:

- **Parameter injection:** add a parameter annotated as `SlashSlackerRequest` to your command handler.
- **Context property:** read `slash.commands["<name>"].slack_request` inside a sync or async handler (backed by a `contextvars.ContextVar`, so concurrent async requests remain isolated).

## Local Webhook Mocking (`mock-slack`)

`slash-slacker` bundles a `mock-slack` CLI client to simulate incoming Slack webhook requests during development:

```bash
mock-slack
```

!!! note
    Pass `dev=True` to `SlashSlacker(dev=True)` when using `mock-slack` to disable Slack webhook signature verification.

## Development, Testing & Docs

All `Makefile` targets use isolated `uv` virtual environments outside the repository (`~/.local/venvs/slash-slacker` and `~/.local/venvs/slash-slacker-docs`):

```bash
make setup       # create isolated venv and sync dev dependencies
make lint        # run ruff check and ruff format --check
make typecheck   # run basedpyright
make test        # run offline pytest suite
make build       # build sdist and wheel
make docs-build  # build this Zensical site with --clean --strict
make docs-serve  # serve docs locally
```
