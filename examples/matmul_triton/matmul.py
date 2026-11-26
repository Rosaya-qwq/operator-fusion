"""Triton-Ascend matmul teaching source; not validated on the current 310P fleet.

Run check_env.py first. It intentionally blocks an unvalidated 310P target.
"""
import time

import torch
import torch_npu  # noqa: F401 -- registers the NPU backend
import triton
import triton.language as tl


@triton.jit
def matmul_kernel(A, B, C, M: tl.constexpr, N: tl.constexpr, K: tl.constexpr,
                  BLOCK: tl.constexpr):
    rows = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    cols = tl.program_id(1) * BLOCK + tl.arange(0, BLOCK)
    ks = tl.arange(0, BLOCK)
    acc = tl.zeros((BLOCK, BLOCK), dtype=tl.float32)
    for start in range(0, tl.cdiv(K, BLOCK)):
        k = start * BLOCK + ks
        a = tl.load(A + rows[:, None] * K + k[None, :],
                    (rows[:, None] < M) & (k[None, :] < K), other=0)
        b = tl.load(B + k[:, None] * N + cols[None, :],
                    (k[:, None] < K) & (cols[None, :] < N), other=0)
        acc += tl.dot(a, b)
    tl.store(C + rows[:, None] * N + cols[None, :], acc.to(tl.float16),
             (rows[:, None] < M) & (cols[None, :] < N))


def main():
    torch.manual_seed(7)
    m = n = k = 32
    a_cpu = torch.randn((m, k), dtype=torch.float16)
    b_cpu = torch.randn((k, n), dtype=torch.float16)
    reference = (a_cpu.float() @ b_cpu.float()).half()
    a, b = a_cpu.npu(), b_cpu.npu()
    c = torch.empty((m, n), device="npu", dtype=torch.float16)
    grid = (triton.cdiv(m, 16), triton.cdiv(n, 16))
    matmul_kernel[grid](a, b, c, m, n, k, BLOCK=16)  # JIT warmup
    torch.npu.synchronize()
    started = time.perf_counter()
    matmul_kernel[grid](a, b, c, m, n, k, BLOCK=16)
    torch.npu.synchronize()
    print("KERNEL_SYNC_US=%.3f" % ((time.perf_counter() - started) * 1e6))
    result = c.cpu()
    error = (result.float() - reference.float()).abs().max().item()
    print("MATMUL shape=32x32x32 dtype=f16 max_abs_error=%.6f" % error)
    torch.testing.assert_close(result, reference, rtol=0.02, atol=0.02)
    print("MATMUL PASS")


if __name__ == "__main__":
    main()
