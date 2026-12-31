# Changelog

All notable changes to `slash-slacker` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.1] - 2027-01-01

### Fixed
- Fixed unclosed-quote escape slice index in `_read_option_value` and prevented `--opt= <next_arg>` from consuming the following positional argument as the option value.
- Handled `TimeoutError` and non-dict JSON receipts gracefully in `mock-slack` `_send_message`.
- Widened `acknowledge_response` type annotations to accept `list[Any]` (matching runtime and docs) and fixed parameter-validation diagnostic messages.
- Made `Makefile` `smoke-wheel` depend on `build`, added `concurrency:` groups to CI workflows, and updated tutorial/deployment/license docs.

## [0.4.0] - 2026-12-21

### Added
- Pre-execution guards (`add_guard`, decorator-friendly, sync or async, fail-closed) and workspace/channel/user allowlists (`allowed_team_ids`, `allowed_channel_ids`, `allowed_user_ids`).
- Optional parameter defaults (`default=` on `String`, `Int`, `Float`, `Enum`, `UnknownLengthList`, plus Python builtin defaults) and typed key-value options (`Option()` parsed from `--opt value` or `--opt=value`).
- Quote-aware tokenization (`quote_aware=True` by default) with graceful fallback on unclosed quotes and literal handling for apostrophes inside words.
- Actionable per-argument parse error diagnostics via `ParseResult` and `SlashSlackerCommand.parse_args_detailed()`.
- Bounded callback retries (`callback_max_retries=2`, `callback_retry_backoff=0.5`) honoring `Retry-After` on HTTP `429` and retrying transient `5xx`/`ClientError`/`TimeoutError` failures (never retrying `4xx` except `429`).
- Background concurrency cap (`max_concurrency`) via `asyncio.Semaphore`.
- FastAPI composability via `get_router() -> APIRouter`, public `lifespan()`, and optional `health_path` probe endpoint.
- Command `aliases` and optional `case_insensitive=True` routing.
- Configurable `allowed_response_hosts` (supporting GovSlack `hooks.slack-gov.com` or custom egress proxies without `dev=True`).
- Optional replay-nonce protection (`reject_replays=True` with bounded TTL cache in `SignatureVerifier`).
- Block Kit `text` fallback for notifications/accessibility, `{"blocks": [...]}` full-message pass-through (no double-wrapping), Slack 3,000-char `mrkdwn` section splitting, and 50-block message cap.
- `--callback-port` and `--no-browser` options, 1 MiB callback body limit (`413`), request timeout, non-object JSON rejection, and non-mutating payload formatting in `mock-slack`.
- `pytest-cov` (`make test-cov`), explicit `asyncio_default_fixture_loop_scope = "function"`, loopback HTTP callback E2E test (`tests/test_e2e_loopback.py`), and `tests/test_blocks.py`.
- `.github/workflows/security.yml` (Trivy filesystem scan, CodeQL Python, OSSF Scorecard) and upgraded split least-privilege `.github/workflows/publish.yml` with `SHA256SUMS.txt`, CycloneDX SBOM, and GitHub Artifact Attestations.

### Changed
- Promoted `basedpyright` to `strict` mode on `src/slash_slacker`, tightened `arg_functions.py` factory return types, and removed dead `_hydrate_func_args()`.
- Migrated test HTTP client dependency from `httpx` to `httpx2` (eliminating `StarletteDeprecationWarning`).
- Stored `EnumType.values` as an immutable `frozenset[str]` accepting any `Iterable[str]`.
- Updated `docs/examples/app/requirements.txt` (`slash-slacker>=0.4.0`) and `docs/docs/tutorial.md` to install from PyPI, hardened `docs/examples/app/startup.sh` with `exec` and `set -euo pipefail`, and expanded documentation.
- Pinned `softprops/action-gh-release` to its peeled commit SHA and added `persist-credentials: false` across CI checkout steps.

### Fixed
- Redacted `SlashSlackerRequest.token` from `repr()` and stopped logging raw Pydantic validation input on `422` errors.
- Disabled HTTP redirects (`allow_redirects=False`) on callback `POST` requests and rejected whitespace/control characters in `is_valid_response_url`.
- Sanitized backticks and truncated echoed user input in unknown-command and invalid-args responses.
- Rejected `bool` values and invalid/inverted bounds in `FloatType`, `IntType`, and `StringType`; rejected empty `EnumType` and `None` input; rejected invalid/nested `UnknownLengthListType` element types and non-iterable values.
- Validated command/alias names (non-empty, no whitespace, no `--`/`—` prefix, not `help`) and rejected flags/options colliding with global flags (`--help`, `--visible`).
- Rejected unsupported `*args` / `**kwargs` variadic parameters and required parameters after optional parameters.
- Handled tabs/newlines cleanly in `_parse_command_text` and multi-arg `parse_args`, skipped empty `mrkdwn` chunks/empty block lists, and ignored empty `acknowledge_response=""` strings.
- Logged full tracebacks for unexpected errors in the main route handler and fixed the `get_fast_api()` docstring (`ASGI` instead of `wsgi`).
- Handled `HTTP 201`/chunked empty bodies, non-object JSON callbacks, and `aiohttp.ClientError` gracefully in `mock-slack`.

## [0.3.0] - 2026-12-20

### Changed
- Renamed package and distribution from `slash-slack` to `slash-slacker` (`slash_slacker`, `SlashSlacker`).
- Modernized packaging (`uv`, `hatchling`, `src/` layout), Python >=3.12 baseline, `ruff`, `basedpyright`, `pytest`, and Zensical documentation.
- Hardened webhook signature verification, bounded request body reading (`max_body_size`), SSRF-safe `response_url` validation, `ssl_check=1` handling, shared lifespan-managed `aiohttp.ClientSession` with timeout, and `ContextVar`-isolated `slack_request` access.
- Added `project-tests.yml`, OIDC `publish.yml`, thin Zensical `docs.yml`, and `.github/dependabot.yml` with 14-day cooldowns.

## [0.2.3] - Upstream Fork Baseline

- Forked from [`henryivesjones/slash-slack`](https://github.com/henryivesjones/slash-slack) at `v0.2.3` (GPL-3.0-or-later).
