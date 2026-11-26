// Minimal Ascend310B1 matmul runner using the AscendC runtime ABI.
#include <acl/acl.h>

#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

extern "C" {
uint32_t RegisterAscendBinary(const char *data, size_t size, uint32_t type,
                              void **handle);
uint32_t LaunchAscendKernel(void *handle, uint64_t tilingKey,
                            uint32_t numBlocks, void **args,
                            uint32_t argsSize, const void *stream);
int UnregisterAscendBinary(void *handle);
bool AscendCheckSoCVersion(const char *socVersion, char *errorMessage);
void AscendProfRegister();
}

namespace {
constexpr size_t kSide = 16;
constexpr size_t kElements = kSide * kSide;
constexpr size_t kBytes = kElements * sizeof(float);

std::vector<char> readBinary(const char *path) {
  std::ifstream input(path, std::ios::binary);
  if (!input)
    return {};
  return std::vector<char>(std::istreambuf_iterator<char>(input),
                           std::istreambuf_iterator<char>());
}

bool aclFailed(const char *operation, aclError error) {
  if (error == ACL_SUCCESS)
    return false;
  std::fprintf(stderr, "%s failed: %d", operation, static_cast<int>(error));
  const char *message = aclGetRecentErrMsg();
  if (message != nullptr)
    std::fprintf(stderr, " (%s)", message);
  std::fputc('\n', stderr);
  return true;
}
} // namespace

int main(int argc, char **argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: %s <kernel.o>\n", argv[0]);
    return 2;
  }

  static_assert(sizeof(void *) == 8,
                "the example requires a 64-bit AArch64 host");

  std::vector<char> image = readBinary(argv[1]);
  if (image.empty()) {
    std::fprintf(stderr, "cannot read kernel binary: %s\n", argv[1]);
    return 2;
  }

  bool aclInitialized = false;
  bool deviceSet = false;
  aclrtStream stream = nullptr;
  void *binaryHandle = nullptr;
  void *deviceA = nullptr;
  void *deviceB = nullptr;
  void *deviceC = nullptr;

  auto cleanup = [&]() {
    if (deviceC != nullptr)
      aclrtFree(deviceC);
    if (deviceB != nullptr)
      aclrtFree(deviceB);
    if (deviceA != nullptr)
      aclrtFree(deviceA);
    if (binaryHandle != nullptr)
      UnregisterAscendBinary(binaryHandle);
    if (stream != nullptr)
      aclrtDestroyStream(stream);
    if (deviceSet)
      aclrtResetDevice(0);
    if (aclInitialized)
      aclFinalize();
  };

  aclError aclStatus = aclInit(nullptr);
  if (aclFailed("aclInit", aclStatus))
    return 1;
  aclInitialized = true;

  aclStatus = aclrtSetDevice(0);
  if (aclFailed("aclrtSetDevice", aclStatus)) {
    cleanup();
    return 1;
  }
  deviceSet = true;

  aclStatus = aclrtCreateStream(&stream);
  if (aclFailed("aclrtCreateStream", aclStatus)) {
    cleanup();
    return 1;
  }

  char socError[512] = {};
  const bool socMatches = AscendCheckSoCVersion("ascend310b1", socError);
  std::printf("AscendCheckSoCVersion=%d msg=%s\n",
              static_cast<int>(socMatches), socError);
  if (!socMatches) {
    cleanup();
    return 1;
  }

  AscendProfRegister();
  std::printf("RegisterAscendBinary(size=%zu, type=0)\n", image.size());
  uint32_t runtimeStatus = RegisterAscendBinary(
      image.data(), image.size(), 0, &binaryHandle);
  std::printf("RegisterAscendBinary ret=%u handle=%p\n", runtimeStatus,
              binaryHandle);
  if (runtimeStatus != 0) {
    cleanup();
    return 1;
  }

  std::vector<float> hostA(kElements), hostB(kElements), hostC(kElements, -1.0f);
  for (size_t i = 0; i < kElements; ++i) {
    hostA[i] = float(int(i % 7) - 3);
    hostB[i] = float(int(i % 5) - 2);
  }

  if (aclFailed("aclrtMalloc(A)",
                aclrtMalloc(&deviceA, kBytes, ACL_MEM_MALLOC_HUGE_FIRST)) ||
      aclFailed("aclrtMalloc(B)",
                aclrtMalloc(&deviceB, kBytes, ACL_MEM_MALLOC_HUGE_FIRST)) ||
      aclFailed("aclrtMalloc(C)",
                aclrtMalloc(&deviceC, kBytes, ACL_MEM_MALLOC_HUGE_FIRST)) ||
      aclFailed("aclrtMemcpy(A)",
                aclrtMemcpy(deviceA, kBytes, hostA.data(), kBytes,
                            ACL_MEMCPY_HOST_TO_DEVICE)) ||
      aclFailed("aclrtMemcpy(B)",
                aclrtMemcpy(deviceB, kBytes, hostB.data(), kBytes,
                            ACL_MEMCPY_HOST_TO_DEVICE))) {
    cleanup();
    return 1;
  }

  void *args[] = {deviceA, deviceB, deviceC};
  static_assert(sizeof(args) == 24,
                "three 64-bit device addresses must occupy 24 bytes");

  std::printf("LaunchAscendKernel(key=0, blocks=1, argsSize=%zu)\n",
              sizeof(args));
  const auto kernelStart = std::chrono::steady_clock::now();
  runtimeStatus = LaunchAscendKernel(binaryHandle, 0, 1, args,
                                     static_cast<uint32_t>(sizeof(args)),
                                     stream);
  std::printf("LaunchAscendKernel ret=%u\n", runtimeStatus);
  if (runtimeStatus != 0) {
    cleanup();
    return 1;
  }

  aclStatus = aclrtSynchronizeStream(stream);
  const auto kernelUs = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - kernelStart).count();
  std::printf("KERNEL_SYNC_US=%.3f\n", kernelUs);
  std::printf("sync ret=%d\n", static_cast<int>(aclStatus));
  if (aclFailed("aclrtSynchronizeStream", aclStatus) ||
      aclFailed("aclrtMemcpy(C)",
                aclrtMemcpy(hostC.data(), kBytes, deviceC, kBytes,
                            ACL_MEMCPY_DEVICE_TO_HOST))) {
    cleanup();
    return 1;
  }

  size_t mismatches = 0;
  float maxError = 0;
  for (size_t m = 0; m < kSide; ++m) {
    for (size_t n = 0; n < kSide; ++n) {
      float reference = 0;
      for (size_t k = 0; k < kSide; ++k)
        reference += hostA[m*kSide+k] * hostB[k*kSide+n];
      float error = std::fabs(hostC[m*kSide+n] - reference);
      if (!std::isfinite(hostC[m*kSide+n]) || error > 1e-4f) ++mismatches;
      if (error > maxError) maxError = error;
    }
  }
  std::printf("MATMUL shape=16x16x16 dtype=f32 max_abs_error=%.6f\n", maxError);
  std::printf("check: %zu/%zu mismatched\n", mismatches, kElements);
  std::printf(mismatches == 0 ? "MATMUL PASS\n" : "MATMUL FAIL\n");

  cleanup();
  return mismatches == 0 ? 0 : 1;
}
