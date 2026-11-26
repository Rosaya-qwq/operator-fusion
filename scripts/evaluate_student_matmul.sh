#!/usr/bin/env bash
set -euo pipefail
# Executed from the checked-out repository root inside the agent sandbox.
echo "SCRIPT_SOURCE=repo"
bash run_matmul_ir.sh
