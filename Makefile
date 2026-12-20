.PHONY: help setup sync test test-verbose lint format lint-fix typecheck build clean docs-sync docs-build docs-serve
.DEFAULT_GOAL := help

PROJECT := slash-slack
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
	@echo "  make build       - Build sdist and wheel"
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

build:
	$(UV) build

docs-sync:
	cd docs && $(DOCS_UV) sync

docs-build:
	cd docs && $(DOCS_UV) run zensical build --clean --strict

docs-serve:
	cd docs && $(DOCS_UV) run zensical serve

clean:
	rm -rf dist build *.egg-info src/*.egg-info .pytest_cache .ruff_cache htmlcov .coverage
	find src tests -type d -name __pycache__ -prune -exec rm -rf {} +
