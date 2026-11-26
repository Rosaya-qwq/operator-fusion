#!/usr/bin/env bash
set -euo pipefail
cd examples/vecadd310p
CANN=${CANN_PATH:?}
CCEC=$CANN/tools/ccec_compiler/bin
INC=$CANN/aarch64-linux/tikcpp/tikcfw
"$CCEC/ccec" -xcce -O2 -std=c++17 --cce-aicore-only --cce-aicore-arch=dav-m200 -I"$INC" -I"$INC/interface" -I"$INC/impl" -c kernel.cpp -o kernel.reloc.o
"$CCEC/ld.lld" -m aicorelinux -Ttext=0 kernel.reloc.o -static -o kernel.linked.o
python3 -c "import struct;open('argsz.bin','wb').write(struct.pack('<I',24))"
"$CCEC/llvm-objcopy" --add-section __CCE_KernelArgSize=argsz.bin --redefine-sym add=add_0 --add-symbol add_0__=__CCE_KernelArgSize:0,object,weak kernel.linked.o kernel.o
g++ -O2 -std=c++17 host.cpp -o run_add -I"$CANN/aarch64-linux/include" -L"$CANN/lib64" -L"$CANN/aarch64-linux/lib64" -L/usr/local/Ascend/driver/lib64 -L/usr/local/Ascend/driver/lib64/common -L/usr/local/Ascend/driver/lib64/driver -Wl,-rpath-link,"$CANN/lib64" -Wl,-rpath-link,/usr/local/Ascend/driver/lib64 -Wl,-rpath-link,/usr/local/Ascend/driver/lib64/common -Wl,-rpath-link,/usr/local/Ascend/driver/lib64/driver "$CANN/aarch64-linux/lib64/libascendc_runtime.a" -lruntime -lascendcl -lmmpa -lc_sec -lascendalog -lunified_dlog -lprofapi -ldl -lpthread
env -u ASCEND_AICPU_PATH ./run_add kernel.o
