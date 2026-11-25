#!/usr/bin/env bash
set -euo pipefail
export FRONTEND_BIN=/opt/ascendnpuir/out/bin/bishengir-compile
export HIVMC_BIN=/opt/ascendnpuir/out/bin/hivmc
export DEVICE_BITCODE=/opt/ascendnpuir/out/a5-templates/regbaseM300.bc
export HOST_BITCODE=/opt/ascendnpuir/out/a5-templates/host.bc
export ASCEND_GLOBAL_LOG_LEVEL=3
export ASCEND_GLOBAL_EVENT_ENABLE=0
bash scripts/20_build_vecadd.sh
bash scripts/21_run_vecadd.sh
