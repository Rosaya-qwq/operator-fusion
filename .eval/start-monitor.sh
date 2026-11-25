#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
if test -r /etc/eval-monitor/monitor.env; then set -a; source /etc/eval-monitor/monitor.env; set +a; fi
export PRECHECK_STUDENT_ROOT="$ROOT"
export CHALLENGES="$ROOT/challenges.yaml"
export PYTHONPATH="$ROOT/.eval/monitor/vendor${PYTHONPATH:+:$PYTHONPATH}"
export CALLER_FILE="$ROOT/.git/eval-caller-id"
mkdir -p "$ROOT/.git/eval-monitor-log"
cd "$ROOT/.eval/monitor"
exec python3 server.py --port "${MONITOR_PORT:-8088}"
