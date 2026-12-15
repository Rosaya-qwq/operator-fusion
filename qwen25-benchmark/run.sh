#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")"
source "$HOME/ascend-workspace/env.sh"
set -u
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4
export PATH="$PWD/.venv/bin:$PATH"
mkdir -p "$WORK_ROOT/.locks"
if [[ "${QWEN_LOCK_HELD:-0}" != 1 ]]; then
  exec flock "$WORK_ROOT/.locks/npu0.lock" env QWEN_LOCK_HELD=1 bash "$0" "$@"
fi
mode="${1:-profile}"
shift || true
out="runs/$(date -u +%Y%m%dT%H%M%S%N)-$mode"
mkdir -p "$out"
.venv/bin/pip freeze > "$out/packages.txt"
case "$mode" in
  profile) .venv/bin/python profile_ops.py --out "$out" "$@" 2>&1 | tee "$out/run.log" ;;
  compile) .venv/bin/python compile_bench.py --out "$out" "$@" 2>&1 | tee "$out/run.log" ;;
  npu) env -u ASCEND_AICPU_PATH .venv/bin/python acl_bench.py --out "$out" "$@" 2>&1 | tee "$out/run.log" ;;
  profile-npu) env -u ASCEND_AICPU_PATH .venv/bin/python profile_npu.py --out "$out" "$@" 2>&1 | tee "$out/run.log" ;;
  compile-npuir) .venv/bin/python bench_npuir.py --out "$out" "$@" 2>&1 | tee "$out/run.log" ;;
  inspect-om) .venv/bin/python inspect_om.py --out "$out" "$@" 2>&1 | tee "$out/run.log" ;;
  validate) env -u ASCEND_AICPU_PATH .venv/bin/python validate_cases.py --out "$out" "$@" 2>&1 | tee "$out/run.log" ;;
  *) echo 'Usage: ./run.sh profile|compile|npu|profile-npu|compile-npuir|inspect-om|validate [arguments]' >&2; exit 2 ;;
esac
