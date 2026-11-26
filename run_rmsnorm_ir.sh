#!/usr/bin/env bash
set -euo pipefail
export FRONTEND_BIN=/opt/ascendnpuir/out/bin/bishengir-compile
export HIVMC_BIN=/opt/ascendnpuir/out/bin/hivmc
export DEVICE_BITCODE=/opt/ascendnpuir/out/a5-templates/regbaseM300.bc
export HOST_BITCODE=/opt/ascendnpuir/out/a5-templates/host.bc
export ASCEND_GLOBAL_LOG_LEVEL=3
export ASCEND_GLOBAL_EVENT_ENABLE=0
for tool in "$FRONTEND_BIN" "$HIVMC_BIN"; do
  if [[ ! -x "$tool" ]]; then
    echo "ENV_MISSING: BiShengIR compiler missing: $tool; contact teaching assistant" >&2
    exit 78
  fi
done
bash scripts/31_build_rmsnorm_ir.sh || {
  tail -n 60 out/rmsnorm_ir/pipeline.log 2>/dev/null || true
  exit 1
}
source scripts/00_env.sh
run_on_device ./out/rmsnorm_ir/run_rmsnorm out/rmsnorm_ir/kernel.o
