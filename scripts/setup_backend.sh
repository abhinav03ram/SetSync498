#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m backend.database
if [[ "${1:-}" == "--seed" ]]; then .venv/bin/python -m backend.seed; fi
