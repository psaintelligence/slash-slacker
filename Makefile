SHELL := /usr/bin/env bash
.PHONY: help setup sync test test-verbose test-cov lint format lint-fix typecheck build smoke-wheel clean docs-sync docs-build docs-serve
.DEFAULT_GOAL := help

PROJECT := slash-slacker
VENV := $(HOME)/.local/venvs/$(PROJECT)
CACHE := /tmp/.uv-cache-$(PROJECT)
UV := UV_PROJECT_ENVIRONMENT=$(VENV) UV_CACHE_DIR=$(CACHE) UV_LINK_MODE=copy uv

DOCS_VENV := $(HOME)/.local/venvs/$(PROJECT)-docs
DOCS_CACHE := /tmp/.uv-cache-$(PROJECT)-docs
DOCS_UV := UV_PROJECT_ENVIRONMENT=$(DOCS_VENV) UV_CACHE_DIR=$(DOCS_CACHE) UV_LINK_MODE=copy uv

help:
	@echo "  make setup       - Create isolated venv and sync dev dependencies"
	@echo "  make sync        - Sync dev dependencies"
	@echo "  make lint        - Run ruff lint & format checks"
	@echo "  make format      - Format code with ruff"
	@echo "  make lint-fix    - Auto-fix ruff issues and format"
	@echo "  make typecheck   - Run basedpyright"
	@echo "  make test        - Run offline pytest suite"
	@echo "  make test-verbose - Run offline pytest suite (verbose)"
	@echo "  make test-cov    - Run offline pytest suite with coverage"
	@echo "  make build       - Build sdist and wheel"
	@echo "  make smoke-wheel - Install built wheel into temp venv and verify imports"
	@echo "  make docs-sync   - Sync documentation dependencies"
	@echo "  make docs-build  - Build Zensical site (--clean --strict)"
	@echo "  make docs-serve  - Serve documentation locally"
	@echo "  make clean       - Remove build & cache artifacts"

setup:
	$(UV) venv --clear $(VENV)
	$(UV) sync --group dev

sync:
	$(UV) sync --group dev

lint:
	$(UV) run --group dev ruff check src tests
	$(UV) run --group dev ruff format --check src tests

format:
	$(UV) run --group dev ruff format src tests

lint-fix:
	$(UV) run --group dev ruff check --fix src tests
	$(UV) run --group dev ruff format src tests

typecheck:
	$(UV) run --group dev basedpyright

test:
	$(UV) run --group dev pytest

test-verbose:
	$(UV) run --group dev pytest -v

test-cov:
	$(UV) run --group dev pytest --cov=slash_slacker --cov-report=term-missing

build:
	$(UV) build

smoke-wheel: build
	@set -euo pipefail; \
	smoke_venv=$$(mktemp -d /tmp/slash-slacker-smoke-venv.XXXXXX); \
	trap 'rm -rf "$$smoke_venv"' EXIT; \
	wheel=$$(ls -1 dist/slash_slacker-*.whl | sort -V | tail -n 1); \
	UV_PROJECT_ENVIRONMENT="$$smoke_venv" UV_CACHE_DIR=$(CACHE) UV_LINK_MODE=copy uv venv --clear "$$smoke_venv"; \
	UV_PROJECT_ENVIRONMENT="$$smoke_venv" UV_CACHE_DIR=$(CACHE) UV_LINK_MODE=copy uv pip install --python "$$smoke_venv/bin/python" --find-links dist "$$wheel"; \
	"$$smoke_venv/bin/python" -c "import slash_slacker; from slash_slacker import SlashSlacker, SlashSlackerRequest; assert slash_slacker.__version__; print('smoke-wheel ok:', slash_slacker.__version__)"

docs-sync:
	cd docs && $(DOCS_UV) sync

docs-build:
	cd docs && $(DOCS_UV) run zensical build --clean --strict

docs-serve:
	cd docs && $(DOCS_UV) run zensical serve

clean:
	rm -rf dist build *.egg-info src/*.egg-info .pytest_cache .ruff_cache htmlcov .coverage docs/site docs/.cache
	find src tests -type d -name __pycache__ -prune -exec rm -rf {} +
