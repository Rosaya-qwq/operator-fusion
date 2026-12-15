# 连续加法融合基线

源自本项目已验证的 AscendNPU-IR 实验，计算 `D=(A+B)+C`。两次 add2 内核及 GM 临时张量对比一个 add3 内核及片上中间结果。当前复用编译器内置 HFusion，不是自研优化 Pass。

依赖工作区已部署的助教工具链与 `ascend310b1-vecadd`；不在公共仓库分发CANN、驱动或编译器二进制。运行及计时遵守仓库根README中的服务器NPU锁规范。

```bash
source ~/ascend-workspace/env.sh
mkdir -p "$WORK_ROOT/.locks"
flock "$WORK_ROOT/.locks/npu0.lock" bash -c 'cd "$WORK_ROOT/fusion-benchmark" && ./build.sh && ./run.sh 500 10'
```

`result.json` 是已保存的服务器测试摘要，`ir-analysis.json` 是逻辑流量和IR分析。原始大产物、日志、运行环境只在服务器保存，不提交到公开仓库。
