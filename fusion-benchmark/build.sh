#!/usr/bin/env bash
set -euo pipefail
BENCH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${REPO:-$HOME/ascend-workspace/ascend310b1-vecadd}"
source "$REPO/scripts/00_env.sh"
ELEMENTS="${ELEMENTS:-65536}"
BUILD="$BENCH_ROOT/out/$ELEMENTS"
mkdir -p "$BUILD"
python3 "$BENCH_ROOT/generate.py" "$ELEMENTS" "$BUILD"
for symbol in add2 add3; do
  kernel_dir="$BUILD/$symbol"
  mkdir -p "$kernel_dir/capture" "$kernel_dir/fakebin"
  for tool in "$CCEC_DIR"/*; do
    name="$(basename "$tool")"
    [[ "$name" == bisheng ]] && continue
    ln -sf "$tool" "$kernel_dir/fakebin/$name"
  done
  ln -sf "$HIVMC_BIN" "$kernel_dir/fakebin/hivmc-a5"
  install -m 755 "$REPO/examples/vecadd/tools/capture_bisheng_310b1.sh" "$kernel_dir/fakebin/bisheng"
  echo "Building $symbol for $ELEMENTS i16 elements"
  CAPTURE_DIR="$kernel_dir/capture" REAL_BISHENG="$CCEC_DIR/bisheng" \
    BISHENG_INSTALL_PATH="$kernel_dir/fakebin" \
    PATH="$kernel_dir/fakebin:$ASCEND_HOME_PATH/bin:$CCEC_DIR:$PATH" \
    "$FRONTEND_BIN" --target=Ascend310B1 -enable-hfusion-compile=true -block-dim=1 \
    --link-aicore-bitcode="$DEVICE_BITCODE" --hivmc-args=--link-host-bitcode="$HOST_BITCODE" \
    "$BUILD/$symbol.mlir" -o "$kernel_dir/pipeline.o" >"$kernel_dir/pipeline.log" 2>&1
  device_ir=""
  for candidate in "$kernel_dir"/capture/module-*.ll; do
    if grep -qE "^define .*@$symbol\\(" "$candidate"; then device_ir="$candidate"; fi
  done
  [[ -n "$device_ir" ]] || { echo "No captured IR for $symbol" >&2; exit 1; }
  python3 "$REPO/examples/vecadd/tools/patch_310b1_annotation.py" \
    "$device_ir" "$kernel_dir/kernel.annotated.ll" --symbol "$symbol"
  "$CCEC_DIR/ccec" --cce-aicore-arch=dav-m300 --cce-aicore-only -O2 \
    -Wno-override-module -cce-bitcode-is-aicore -cce-link-aicore-ll-module "$DEVICE_BITCODE" \
    -mllvm --cce-vf-auto-sync=global -mllvm -cce-aicore-dcci-insert-for-scalar=false \
    --cce-aicore-input-parameter-size=1536 \
    -o "$kernel_dir/kernel.reloc.o" "$kernel_dir/kernel.annotated.ll" >"$kernel_dir/ccec.log" 2>&1
  "$CCEC_DIR/ld.lld" -m aicorelinux -Ttext=0 "$kernel_dir/kernel.reloc.o" -static -o "$kernel_dir/kernel.linked.o"
  args_size=24
  [[ "$symbol" != add3 ]] || args_size=32
  python3 - "$kernel_dir/argsz.bin" "$args_size" <<'PY'
import struct,sys
with open(sys.argv[1], 'wb') as target:
    target.write(struct.pack('<I', int(sys.argv[2])))
PY
  "$CCEC_DIR/llvm-objcopy" --add-section __CCE_KernelArgSize="$kernel_dir/argsz.bin" \
    --redefine-sym "${symbol}=${symbol}_0" \
    --add-symbol "${symbol}_0__=__CCE_KernelArgSize:0,object,weak" \
    "$kernel_dir/kernel.linked.o" "$kernel_dir/kernel.o"
done
"${CXX:-g++}" -O2 -std=c++17 -DELEMENTS="$ELEMENTS" "$BENCH_ROOT/benchmark.cpp" -o "$BUILD/benchmark" \
  -I"$ASCEND_HOME_PATH/aarch64-linux/include" \
  -L"$ASCEND_HOME_PATH/lib64" -L"$ASCEND_HOME_PATH/aarch64-linux/lib64" -L"$ASCEND_DRIVER_DIR/lib64" \
  -Wl,-rpath-link,"$ASCEND_HOME_PATH/lib64" -Wl,-rpath-link,"$ASCEND_HOME_PATH/aarch64-linux/lib64" \
  -Wl,-rpath-link,"$ASCEND_DRIVER_DIR/lib64" \
  "$ASCEND_HOME_PATH/aarch64-linux/lib64/libascendc_runtime.a" \
  -lruntime -lascendcl -lmmpa -lc_sec -lslog -lprofapi -ldl -lpthread
echo "Build complete: $BUILD/benchmark"
