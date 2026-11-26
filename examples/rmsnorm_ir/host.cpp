#include <acl/acl.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <limits>
#include <random>
#include <vector>

extern "C" {
uint32_t RegisterAscendBinary(const char *, size_t, uint32_t, void **);
uint32_t LaunchAscendKernel(void *, uint64_t, uint32_t, void **, uint32_t, const void *);
int UnregisterAscendBinary(void *);
bool AscendCheckSoCVersion(const char *, char *);
void AscendProfRegister();
}

namespace {
constexpr size_t kRows = 8, kColumns = 32, kElements = kRows * kColumns;
constexpr size_t kGuard = 16, kBytes = kElements * sizeof(float);
constexpr size_t kWeightBytes = kColumns * sizeof(float);
constexpr size_t kOutputBytes = (kElements + kGuard) * sizeof(float);
constexpr double kEpsilon = 1e-5, kAtol = 1e-4, kRtol = 1e-4;
constexpr float kCanary = 123456.0f;
bool failed(const char *name, aclError status) {
  if (status == ACL_SUCCESS) return false;
  std::fprintf(stderr, "%s failed: %d (%s)\n", name, int(status),
               aclGetRecentErrMsg() ? aclGetRecentErrMsg() : "no detail");
  return true;
}
}

int main(int argc, char **argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: %s kernel.o\n", argv[0]);
    return 2;
  }
  std::ifstream input(argv[1], std::ios::binary);
  std::vector<char> image{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
  if (image.empty()) { std::fprintf(stderr, "empty kernel binary\n"); return 2; }
  bool initialized = false, deviceSet = false;
  aclrtStream stream = nullptr;
  void *handle = nullptr, *dx = nullptr, *dw = nullptr, *dy = nullptr;
  auto cleanup = [&]() {
    if (dy) aclrtFree(dy);
    if (dw) aclrtFree(dw);
    if (dx) aclrtFree(dx);
    if (handle) UnregisterAscendBinary(handle);
    if (stream) aclrtDestroyStream(stream);
    if (deviceSet) aclrtResetDevice(0);
    if (initialized) aclFinalize();
  };
  if (failed("aclInit", aclInit(nullptr))) return 1;
  initialized = true;
  if (failed("aclrtSetDevice", aclrtSetDevice(0))) { cleanup(); return 1; }
  deviceSet = true;
  if (failed("aclrtCreateStream", aclrtCreateStream(&stream))) { cleanup(); return 1; }
  char socError[512] = {};
  if (!AscendCheckSoCVersion("ascend310b1", socError)) {
    std::fprintf(stderr, "ENV_UNSUPPORTED: expected ascend310b1: %s\n", socError);
    cleanup(); return 78;
  }
  AscendProfRegister();
  if (RegisterAscendBinary(image.data(), image.size(), 0, &handle) != 0) {
    std::fprintf(stderr, "RegisterAscendBinary failed\n"); cleanup(); return 1;
  }
  if (failed("aclrtMalloc(X)", aclrtMalloc(&dx, kBytes, ACL_MEM_MALLOC_HUGE_FIRST)) ||
      failed("aclrtMalloc(W)", aclrtMalloc(&dw, kWeightBytes, ACL_MEM_MALLOC_HUGE_FIRST)) ||
      failed("aclrtMalloc(Y)", aclrtMalloc(&dy, kOutputBytes, ACL_MEM_MALLOC_HUGE_FIRST))) {
    cleanup(); return 1;
  }
  std::vector<float> x(kElements), weight(kColumns), y(kElements + kGuard);
  std::mt19937 random(20261126);
  std::uniform_real_distribution<float> uniform(-3.0f, 3.0f);
  const char *cases[] = {"random_signed", "zeros", "epsilon_dominated", "large", "per_row_scale"};
  size_t totalMismatches = 0, guardErrors = 0;
  double totalKernelUs = 0, worstAbs = 0;
  for (size_t test = 0; test < 5; ++test) {
    for (size_t j = 0; j < kColumns; ++j)
      weight[j] = j % 11 == 0 ? 0.0f : float(int(j % 9) - 4) * 0.3f;
    for (size_t i = 0; i < kElements; ++i) {
      if (test == 0) x[i] = uniform(random);
      if (test == 1) x[i] = 0.0f;
      if (test == 2) x[i] = float(int(i % 7) - 3) * 1e-4f;
      if (test == 3) x[i] = float(int(i % 11) - 5) * 1000.0f;
      if (test == 4) x[i] = float(i / kColumns + 1) * float(int(i % 5) - 2) * 0.2f;
    }
    std::fill(y.begin(), y.begin() + kElements, std::numeric_limits<float>::quiet_NaN());
    std::fill(y.begin() + kElements, y.end(), kCanary);
    if (failed("copy X", aclrtMemcpy(dx, kBytes, x.data(), kBytes, ACL_MEMCPY_HOST_TO_DEVICE)) ||
        failed("copy W", aclrtMemcpy(dw, kWeightBytes, weight.data(), kWeightBytes, ACL_MEMCPY_HOST_TO_DEVICE)) ||
        failed("poison Y", aclrtMemcpy(dy, kOutputBytes, y.data(), kOutputBytes, ACL_MEMCPY_HOST_TO_DEVICE))) {
      cleanup(); return 1;
    }
    void *args[] = {dx, dw, dy};
    static_assert(sizeof(args) == 24, "three device pointers require 24-byte arguments");
    const auto start = std::chrono::steady_clock::now();
    const uint32_t launch = LaunchAscendKernel(handle, 0, 1, args, sizeof(args), stream);
    if (launch != 0) { std::fprintf(stderr, "NPU launch failed: %u\n", launch); cleanup(); return 1; }
    if (failed("NPU sync", aclrtSynchronizeStream(stream))) { cleanup(); return 1; }
    const double elapsed = std::chrono::duration<double, std::micro>(
        std::chrono::steady_clock::now() - start).count();
    totalKernelUs += elapsed;
    if (failed("copy Y", aclrtMemcpy(y.data(), kOutputBytes, dy, kOutputBytes, ACL_MEMCPY_DEVICE_TO_HOST))) {
      cleanup(); return 1;
    }
    // Independent double-precision CPU reference; never copied into device Y.
    size_t mismatches = 0, guards = 0;
    double maxAbs = 0;
    for (size_t row = 0; row < kRows; ++row) {
      double squares = 0;
      for (size_t col = 0; col < kColumns; ++col) {
        const double v = x[row*kColumns+col];
        squares += v*v;
      }
      const double inverse = 1.0 / std::sqrt(squares / double(kColumns) + kEpsilon);
      for (size_t col = 0; col < kColumns; ++col) {
        const size_t index = row*kColumns+col;
        const double expected = double(x[index]) * inverse * double(weight[col]);
        const double error = std::fabs(double(y[index]) - expected);
        if (!std::isfinite(y[index]) || error > kAtol + kRtol * std::fabs(expected)) {
          if (mismatches < 3)
            std::printf("MISMATCH case=%s row=%zu col=%zu actual=%.9g expected=%.9g\n",
                         cases[test], row, col, double(y[index]), expected);
          ++mismatches;
        }
        if (std::isfinite(error)) maxAbs = std::max(maxAbs, error);
      }
    }
    for (size_t i = kElements; i < y.size(); ++i) if (y[i] != kCanary) ++guards;
    totalMismatches += mismatches; guardErrors += guards; worstAbs = std::max(worstAbs, maxAbs);
    std::printf("RMSNORM CASE %s shape=8x32 dtype=f32 eps=1e-5 mismatched=%zu/256 max_abs_error=%.9g guards=%s kernel_us=%.3f\n",
                 cases[test], mismatches, maxAbs, guards ? "FAIL" : "PASS", elapsed);
  }
  std::printf("KERNEL_SYNC_US=%.3f\n", totalKernelUs / 5.0);
  std::printf("KERNEL_SYNC_SAMPLES=5 (reported value is mean launch+sync time)\n");
  std::printf("RMSNORM_CHECK: %zu/1280 mismatched; guard_errors=%zu; max_abs_error=%.9g; atol=1e-4 rtol=1e-4\n",
               totalMismatches, guardErrors, worstAbs);
  const bool pass = totalMismatches == 0 && guardErrors == 0;
  std::printf(pass ? "RMSNORM PASS\n" : "RMSNORM FAIL\n");
  cleanup();
  return pass ? 0 : 1;
}
