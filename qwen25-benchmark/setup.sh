#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")"
# Network/proxy comes from caller. Never switch proxy routes during downloads.
if [[ ! -x .venv/bin/pip ]]; then
  if ! python3 -m venv .venv; then
    python3 -m pip install --target .bootstrap virtualenv==21.17.5
    PYTHONPATH="$PWD/.bootstrap" python3 -m virtualenv .venv
  fi
fi
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python download_model.py
