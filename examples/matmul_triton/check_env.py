"""Check the actual agent sandbox before importing or compiling the kernel."""
import importlib
import importlib.metadata
import sys

print("ENV_CHECK: backend=310p CANN=9.0.0 python=" + sys.version.split()[0])
missing = []
for name in ("torch", "torch_npu", "triton", "triton.backends.ascend"):
    try:
        importlib.import_module(name)
        print("ENV_CHECK: import " + name + " OK")
    except (ImportError, OSError) as exc:
        missing.append(name)
        print(type(exc).__name__ + ": " + str(exc))
if missing:
    print("ENV_MISSING: " + ", ".join(missing))
    print("Contact teaching assistant: install compatible software in the agent sandbox image.")
    sys.exit(78)

import torch
try:
    version = importlib.metadata.version("triton-ascend")
except importlib.metadata.PackageNotFoundError:
    print("ENV_MISSING: triton-ascend distribution; generic GPU Triton is insufficient")
    sys.exit(78)
print("ENV_CHECK: triton-ascend=" + version)
if not torch.npu.is_available():
    print("ENV_UNSUPPORTED: torch_npu cannot access NPU; contact teaching assistant")
    sys.exit(78)
name = torch.npu.get_device_name(0)
print("ENV_CHECK: NPU=" + name)
if "310P" in name.upper():
    print("ENV_UNSUPPORTED: upstream Triton-Ascend does not list 310P as a supported product.")
    print("Contact teaching assistant: validate a 310P port and the CANN9 compatibility matrix first.")
    sys.exit(78)
print("ENV_READY: imports and device probe passed; kernel execution still requires validation")
