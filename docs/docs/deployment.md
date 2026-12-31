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

## Configuration Options

`SlashSlacker` accepts the following configuration parameters:

| Parameter | Default | Description |
| --- | --- | --- |
| `dev` | `False` | Disable Slack request signature verification and allow non-Slack callback URLs (for local development only). |
| `signing_secret` | `None` | Slack App signing secret (required when `dev=False`). |
| `url_path` | `"/slash_slacker"` | HTTP `POST` route registered on the FastAPI app/router. |
| `description` | `""` | Description shown in the auto-generated global help message. |
| `contact` | `None` | Administrator contact text appended to internal error replies. |
| `acknowledge_response` | `None` | Optional immediate acknowledgement message (`str`, `dict`, `list[str]`, or `list[dict]`). When omitted or empty, returns HTTP `201` with no body. |
| `max_body_size` | `1048576` (1 MiB) | Maximum incoming request body size in bytes; larger payloads receive HTTP `413`. |
| `callback_timeout` | `aiohttp.ClientTimeout(total=10)` | Timeout applied to asynchronous callback `POST` requests to `response_url`. |
| `callback_max_retries` | `2` | Maximum retries on transient callback errors (`429` honoring `Retry-After`, `5xx`, `ClientError`, `TimeoutError`). |
| `callback_retry_backoff` | `0.5` | Base exponential backoff delay in seconds between callback retries. |
| `max_concurrency` | `None` | Optional `asyncio.Semaphore` cap on concurrent background command executions. |
| `allowed_team_ids` | `None` | Optional allowlist of Slack `team_id` values checked before execution. |
| `allowed_channel_ids` | `None` | Optional allowlist of Slack `channel_id` values checked before execution. |
| `allowed_user_ids` | `None` | Optional allowlist of Slack `user_id` values checked before execution. |
| `allowed_response_hosts` | `None` *(defaults to `{"hooks.slack.com"}`)* | Allowed HTTPS callback hostnames when `dev=False` (e.g., `{"hooks.slack-gov.com"}` for GovSlack). |
| `reject_replays` | `False` | Enable bounded in-memory replay-nonce rejection of duplicate `(timestamp, signature)` pairs within the 5-minute window. |
| `case_insensitive` | `False` | Match command names and aliases case-insensitively. |
| `quote_aware` | `True` | Parse matching single/double-quoted tokens as single arguments (falls back to whitespace split on unclosed quotes). |
| `health_path` | `None` | Optional HTTP `GET` health check route (e.g., `"/healthz"`) returning `{"status": "ok"}`. |

### Mounting into an Existing FastAPI App

Use `get_router()` together with `slash.lifespan` to share the managed `aiohttp.ClientSession` inside a parent application:

```python
from fastapi import FastAPI
from slash_slacker import SlashSlacker

slash = SlashSlacker(signing_secret="...", health_path="/healthz")
app = FastAPI(lifespan=slash.lifespan)
app.include_router(slash.get_router())
```

### Guards, Async Handlers & Before-Request Hooks

Command handlers may be synchronous (`def`, executed via `asyncio.to_thread`) or asynchronous (`async def`, awaited directly on the event loop).

- **Pre-execution guards (`@slash.add_guard`):** Run *before* routing, acknowledgement, and background hooks. Return `None` to allow or a Slack message (`str`/`dict`/`list`) to reject immediately with an ephemeral reply. Guard exceptions fail closed.
- **Background hooks (`slash.add_before_request_function(fn)`):** Run as FastAPI background tasks **after** the initial acknowledgement response is returned — use for logging or metrics, not authorization.

### Slack `ssl_check=1` Probes

When `dev=False`, an unsigned `POST` whose body contains strictly `ssl_check=1` (and an optional `token`) receives an immediate empty `200 OK` without executing commands or hooks. Requests carrying signature headers are always verified, and payloads containing extra fields must pass signature verification.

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
mock-slack --port 9002 --path /slash_slacker --callback-port 9863
# Headless mode (prints JSON to stdout instead of opening a browser):
mock-slack --no-browser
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
make test-cov    # run offline pytest suite with coverage
make build       # build sdist and wheel
make smoke-wheel # install built wheel into temp venv and verify imports
make docs-build  # build this Zensical site with --clean --strict
make docs-serve  # serve docs locally
```
