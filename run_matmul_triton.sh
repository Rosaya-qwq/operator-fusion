#!/usr/bin/env bash
set -euo pipefail
# No pip install here: each evaluation runs in a fresh network-isolated sandbox.
export TRITON_CACHE_DIR=/tmp/triton-cache
export TORCHINDUCTOR_CACHE_DIR=/tmp/torchinductor
export PYTHONDONTWRITEBYTECODE=1
python3 examples/matmul_triton/check_env.py
python3 examples/matmul_triton/matmul.py
