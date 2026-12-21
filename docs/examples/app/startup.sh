#!/usr/bin/env bash
set -euo pipefail
exec uvicorn main:app --port "${PORT:-9002}" --host 0.0.0.0
