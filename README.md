# Operator Fusion on Ascend310B1

面向 Ascend310B1 的编译优化与算子融合实验。当前开发基线 **v0.2.1**；正式开发仓库为 https://github.com/Rosaya-qwq/operator-fusion 。

## 已验证范围

- AscendNPU-IR：MLIR → bishengir-compile → hivmc → ccec → ACL，VecAdd 两种启动方式均零失配。
- 连续加法融合：65,536 个 int16 元素，3 组输入零失配；完整计算中位数约 15.14→8.05 μs、复测 14.69→8.11 μs，算例级加速 1.81–1.88×。复用内置 HFusion，不是自研 Pass。
- Qwen2.5-0.5B-Instruct：Transformers → ONNX → CANN ATC → ACL；batch=1、静态长度16，3组输入校验通过，NPU同步前向中位数约41.44ms。
- 已有 CPU 算子/模块计数、ONNX依赖计数、OM优化后图分析；msprof尚未产出设备数据。
- NPU KV-cache decode、自回归生成与自研 Pass 尚未完成。不能把静态前向称为 TTFT，也不能把 CPU 时间或图节点数称为 NPU 热点。

版本、数值标准和计时范围见 [模型实验](qwen25-benchmark/README.md)、[实测记录](qwen25-benchmark/RESULTS.md)、[融合数据](fusion-benchmark/result.json)。

## 目录与工作方式

- `fusion-benchmark/`：连续加法融合源码、小型结果和IR分析。
- `qwen25-benchmark/`：模型下载、参考推理、编译、ACL验证、计数脚本；依赖安装到项目 `.venv`。
- `scripts/sync_from_workspace.py`：从服务器工作区按白名单同步上述源码及公开结果，不复制原始环境。
- `scripts/check_public_content.py` / `.githooks/`：公开内容检查。
- 原有 `.eval/`、`examples/`、`challenges*.yaml` 和实验入口保留，原说明移至 [课程提交说明](docs/course-submission.md)。

本机 `~/PrinciplesOfCompiler/operator-fusion` 是正式开发副本；服务器 `~/ascend-workspace/operator-fusion` 用于集成同步。现有 `~/ascend-workspace/fusion-benchmark` 和 `qwen25-benchmark` 保留为已验证的运行工作区。本机 `~/PrinciplesOfCompiler/test` 是最终头歌交付目录，独立 Git 边界保持不变；不要覆盖平台 `origin`。

本机只编辑和静态检查，硬件正确性与性能优先在服务器。服务器评测加载 `~/ascend-workspace/env.sh`，使用统一锁：

```bash
source ~/ascend-workspace/env.sh
mkdir -p "$WORK_ROOT/.locks"
flock "$WORK_ROOT/.locks/npu0.lock" bash "$WORK_ROOT/fusion-benchmark/run.sh" 500 10
```

先加载 CANN 环境再启用 `set -u`；AI Core 运行沿用已验证的子进程封装。不要升级共享驱动/CANN、重置设备或覆盖他人输出。

## 同步服务器代码到 GitHub

在服务器仓库执行：

```bash
cd ~/ascend-workspace/operator-fusion
git pull --ff-only origin main
git config core.hooksPath .githooks
python3 scripts/sync_from_workspace.py --workspace "$HOME/ascend-workspace"
git diff --stat
git diff
# 逐项核对后暂存，仅这两个源码目录
git add -- fusion-benchmark qwen25-benchmark
python3 scripts/check_public_content.py --staged
git commit -m "feat: sync validated server sources"
git push origin main
```

如果服务器还没有 GitHub 写权限，先使用个人 SSH key 或具有目标仓库权限的凭据；不要把 Token 写进 remote URL、脚本或提交。公开克隆不需要写凭据。只做正常快进同步，冲突时停止处理，不 force push、不硬重置。

白名单默认不删除文件。新增公开文件或需要删除时，人工审查后修改白名单或按文件操作，避免把服务器目录整体上传。

## 公开上传守则（所有成员及 AI 必须遵守）

1. 汇报 PPT/PDF、Typst汇报源码、讲稿及包含成员姓名、学号、联系方式、账号、凭据等私密信息的材料均不上传。`presentations/`、`evidence/`、原始日志、环境文件和模型权重已排除。
2. Git忽略规则不会清除已提交历史；公开前与新增提交均需审查。检查器覆盖常见凭据格式、学号、禁止目录/文件及本机私有词表，但不能替代人工检查。
3. 本机可在 `~/.config/operator-fusion/private-terms.txt` 维护额外禁止公开的词项（每行一个），该文件必须留在仓库外；不要把成员名单作为检查规则提交。
4. 开发副本执行 `git config core.hooksPath .githooks` 启用本地检查；GitHub Actions也对被跟踪内容检查，尚未配置分支保护，不能保证阻止所有不当推送。
5. 新提交作者邮箱使用 GitHub noreply 地址，避免公开私人邮箱。
6. 先数值正确再比较性能；同一输入图、形状、精度和计时范围对比默认编译与自研变换，记录源码哈希/commit、版本、预热、重复、误差和IR。逻辑流量不能写为硬件实测DDR。
7. 明确区分计划、上游能力与本组实测；不擅改评测器、容差或既有Git边界，不覆盖他人未提交内容。

## To do

- [x] 工具链、VecAdd、融合对照和千问静态前向基线。
- [x] 公开仓库、服务器源码白名单与公开内容检查。
- [ ] 两位协作者接受邀请；按GitHub账号认领任务，不在公开仓库填写成员隐私。
- [ ] 修复设备 profiling，补充更长输入和更多数值用例。
- [ ] 实现带开关的 LM Head 选择前移或 Norm/SwiGLU 跨边界融合，保存前后IR及默认编译对照。
- [ ] 接入NPU缓存decode/生成循环，完成TTFT与吞吐评测。
- [ ] 服务器最终复验后，再整理独立头歌交付内容。

参考：[助教示例](https://github.com/zkdliushuo/orangepi-ascendnpuir-examples) · [AscendNPU-IR](https://github.com/Ascend/AscendNPU-IR)。上游代码与课程材料保留原有来源和声明。
