#include <acl/acl.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

extern "C" {
uint32_t RegisterAscendBinary(const char*, size_t, uint32_t, void**);
uint32_t LaunchAscendKernel(void*, uint64_t, uint32_t, void**, uint32_t, const void*);
int UnregisterAscendBinary(void*);
bool AscendCheckSoCVersion(const char*, char*);
void AscendProfRegister();
}

constexpr size_t n = ELEMENTS;
constexpr size_t bytes = n * sizeof(int16_t);

void check(const char* operation, int status) {
  if (status) throw std::runtime_error(std::string(operation) + " failed: " + std::to_string(status));
}
std::vector<char> readFile(const std::string& filename) {
  std::ifstream input(filename, std::ios::binary);
  if (!input) throw std::runtime_error("Cannot read " + filename);
  return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}
double median(std::vector<double> values) {
  std::sort(values.begin(), values.end());
  const size_t middle = values.size()/2;
  return values.size()%2 ? values[middle] : (values[middle-1]+values[middle])/2;
}

int main(int argc, char** argv) {
  if (argc < 2) { std::fprintf(stderr, "usage: %s <build-directory> [iterations=500] [rounds=10]\n", argv[0]); return 2; }
  const int iterations = argc > 2 ? std::atoi(argv[2]) : 500;
  const int rounds = argc > 3 ? std::atoi(argv[3]) : 10;
  if (iterations <= 0 || rounds < 2) return 2;
  std::array<void*, 6> device{};
  std::array<void*, 2> handles{};
  aclrtStream stream = nullptr;
  bool initialized = false, setDevice = false;
  auto cleanup = [&] {
    if (stream) aclrtSynchronizeStream(stream);
    for (void* allocation : device) if (allocation) aclrtFree(allocation);
    for (void* handle : handles) if (handle) UnregisterAscendBinary(handle);
    if (stream) aclrtDestroyStream(stream);
    if (setDevice) aclrtResetDevice(0);
    if (initialized) aclFinalize();
  };
  try {
    auto add2 = readFile(std::string(argv[1])+"/add2/kernel.o");
    auto add3 = readFile(std::string(argv[1])+"/add3/kernel.o");
    check("aclInit", aclInit(nullptr)); initialized = true;
    check("aclrtSetDevice", aclrtSetDevice(0)); setDevice = true;
    check("aclrtCreateStream", aclrtCreateStream(&stream));
    char message[512]{};
    if (!AscendCheckSoCVersion("ascend310b1", message)) throw std::runtime_error(message);
    AscendProfRegister();
    check("Register(add2)", RegisterAscendBinary(add2.data(), add2.size(), 0, &handles[0]));
    check("Register(add3)", RegisterAscendBinary(add3.data(), add3.size(), 0, &handles[1]));
    for (void*& allocation : device) check("aclrtMalloc", aclrtMalloc(&allocation, bytes, ACL_MEM_MALLOC_HUGE_FIRST));
    void* first[] = {device[0], device[1], device[3]};
    void* second[] = {device[3], device[2], device[4]};
    void* fused[] = {device[0], device[1], device[2], device[5]};
    auto launch = [&](bool fuse) {
      if (fuse) check("Launch(add3)", LaunchAscendKernel(handles[1], 0, 1, fused, sizeof(fused), stream));
      else {
        check("Launch(add2:first)", LaunchAscendKernel(handles[0], 0, 1, first, sizeof(first), stream));
        check("Launch(add2:second)", LaunchAscendKernel(handles[0], 0, 1, second, sizeof(second), stream));
      }
    };
    std::array<std::vector<int16_t>, 3> inputs;
    for (auto& input : inputs) input.resize(n);
    std::vector<int16_t> baseline(n), optimized(n);
    for (int dataCase = 0; dataCase < 3; ++dataCase) {
      for (size_t i=0; i<n; ++i) {
        inputs[0][i] = int((i+17*dataCase)%201)-100;
        inputs[1][i] = int((3*i+11*dataCase)%101)-50;
        inputs[2][i] = int((7*i+13*dataCase)%51)-25;
      }
      for (size_t input=0; input<3; ++input)
        check("copy input", aclrtMemcpy(device[input], bytes, inputs[input].data(), bytes, ACL_MEMCPY_HOST_TO_DEVICE));
      launch(false); launch(true);
      check("correctness sync", aclrtSynchronizeStream(stream));
      check("read baseline", aclrtMemcpy(baseline.data(), bytes, device[4], bytes, ACL_MEMCPY_DEVICE_TO_HOST));
      check("read optimized", aclrtMemcpy(optimized.data(), bytes, device[5], bytes, ACL_MEMCPY_DEVICE_TO_HOST));
      size_t errors0=0, errors1=0;
      for (size_t i=0; i<n; ++i) {
        const int16_t expected = inputs[0][i]+inputs[1][i]+inputs[2][i];
        errors0 += baseline[i] != expected;
        errors1 += optimized[i] != expected;
      }
      std::printf("CORRECTNESS case=%d baseline=%zu/%zu fused=%zu/%zu mismatched\n", dataCase, errors0, n, errors1, n);
      if (errors0 || errors1) throw std::runtime_error("Numerical validation failed");
    }
    constexpr int warmup = 50;
    for (int i=0; i<warmup; ++i) { launch(false); launch(true); }
    check("warmup sync", aclrtSynchronizeStream(stream));
    auto measure = [&](bool fuse) {
      check("pre-timing sync", aclrtSynchronizeStream(stream));
      const auto begin = std::chrono::steady_clock::now();
      for (int i=0; i<iterations; ++i) launch(fuse);
      check("timing sync", aclrtSynchronizeStream(stream));
      return std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now()-begin).count()/iterations;
    };
    std::vector<double> baseTimes, fusedTimes;
    for (int round=0; round<rounds; ++round) {
      double b, f;
      if (round%2) { f=measure(true); b=measure(false); }
      else { b=measure(false); f=measure(true); }
      baseTimes.push_back(b); fusedTimes.push_back(f);
      std::printf("ROUND %d baseline_us=%.6f fused_us=%.6f speedup=%.4f\n", round, b, f, b/f);
    }
    const double b=median(baseTimes), f=median(fusedTimes);
    std::printf("RESULT elements=%zu iterations=%d rounds=%d warmup=%d baseline_median_us=%.6f fused_median_us=%.6f speedup=%.4f reduction_pct=%.3f\n", n, iterations, rounds, warmup, b, f, b/f, (1-f/b)*100);
    std::printf("TIMING_SCOPE=host_enqueue_and_device_completion; H2D/D2H/allocation/registration excluded\n");
    std::printf("FUSION_BENCHMARK_PASS\n");
    cleanup(); return 0;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "%s\n", error.what()); cleanup(); return 1;
  }
}
