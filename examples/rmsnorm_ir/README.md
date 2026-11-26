# Orange RMSNorm IR 实验

固定形状：X/Y 为 8×32 FP32，weight 为 32 个 FP32，epsilon=1e-5。每行执行 `y[row,col] = x[row,col] / sqrt(mean(x[row,:]^2) + epsilon) * weight[col]`。

归约、开平方、除法和缩放均由 AscendNPU IR 编译为 310B1 设备内核，在 NPU 上计算；CPU 使用 double 生成独立参考值。该实现使用标量循环，用于验证教学评测流程，不是吞吐优化版。

## 学生需要的文件

- `examples/rmsnorm_ir/rmsnorm_310b1.mlir`：设备算子，入口 `@rmsnorm`。
- `examples/rmsnorm_ir/host.cpp`：设备内存、内核启动和独立正确性校验。
- `scripts/31_build_rmsnorm_ir.sh`：从既有 matmul 编译脚本改写，入口符号、产物目录和 host 已同步改名；仍使用三个设备指针、24 字节参数。
- `run_rmsnorm_ir.sh`：学生提供的评测入口，检查 BiShengIR，编译并运行。
- `challenges.rmsnorm.example.yaml`：将条目合并到已有 `challenges:`，不要覆盖其他任务。

这些文件依赖当前 vecadd 课程仓库中的 `scripts/00_env.sh`、`examples/vecadd/tools` 和后端已部署的 CANN 9.0.0 / BiShengIR。压缩包应解压到现有学生仓库，不是独立环境安装包。

## 提交

确认 main 分支和 Git 状态；首次提交在当前仓库配置 user.name、user.email。提交源文件、host、两个脚本和 challenges.yaml，确认新 commit 后 push。无未完成任务时按学生手册重启 monitor，在面板选择 `rmsnorm_ir_orange` 后点击提交执行。所有编译和 NPU 运行由 agent 沙箱执行。

正常日志应有五条 `RMSNORM CASE`、`RMSNORM_CHECK: 0/1280 mismatched; guard_errors=0` 和 `RMSNORM PASS`。数据包括随机正负输入、全零、epsilon 主导的小值、大值和各行不同尺度；weight 含负值和零。输出先填 NaN，并在末尾放置 16 个保护元素。误差门限为 `1e-4 + 1e-4 * abs(reference)`；任何错误均非零退出。

本实验的 `KERNEL_SYNC_US` 是五次内核提交及同步耗时的均值，含首次启动，不应当作稳定吞吐基准。

## 真机验证 2026-11-26

- 正确版本在 orange-13 通过，0/1280 错误，最大绝对误差约 3.07e-7。
- 故意省略归一化后，orange-09 检出 741/1280 错误，退出 1，面板显示 BUILD_ERROR；该状态也包含运行或校验失败。
- 恢复正确版本后，orange-07 再次通过。学生仓库最终 main 提交为 `5bc35ebe824982d04bb851dab9d6f5ba74d847b0`。

编译接口参考：[AscendNPU-IR 官方转换说明](https://github.com/Ascend/AscendNPU-IR/blob/master/docs/source/en/developer_guide/conversion/triton_interface.md)。
