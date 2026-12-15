#!/usr/bin/env bash
set -eo pipefail
BENCH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Vendor environment scripts reference optional unset variables; load before -u.
source "$HOME/ascend-workspace/env.sh"
set -u
ELEMENTS="${ELEMENTS:-65536}"
ITERATIONS="${1:-500}"
ROUNDS="${2:-10}"
log="$BENCH_ROOT/results-$ELEMENTS-$(date -u +%Y%m%dT%H%M%S%N).log"
env -u ASCEND_AICPU_PATH stdbuf -oL -eL "$BENCH_ROOT/out/$ELEMENTS/benchmark" \
  "$BENCH_ROOT/out/$ELEMENTS" "$ITERATIONS" "$ROUNDS" | tee "$log"
echo "RESULT_LOG=$log"
