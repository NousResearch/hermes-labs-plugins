#!/usr/bin/env bash
# Build the worker's locked environment and check the worker against its real libraries. No market data is fetched.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
UV_PROJECT_ENVIRONMENT=$(mktemp -d)/venv
export UV_PROJECT_ENVIRONMENT HAYSTACK_TELEMETRY_ENABLED=False
python -m uv sync --quiet --frozen --project "$here/runtime"
"$UV_PROJECT_ENVIRONMENT/bin/python" "$here/evals/worker_check.py"
