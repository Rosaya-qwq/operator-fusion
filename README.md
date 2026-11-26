# CANN 9.0.0 vecadd 实验

本实验包含两个后端：香橙派使用 BiShengIR 1.2.0 编译 AscendNPU IR；310P 使用 CANN 9.0.0 的 AscendC。两者都运行 1024 个 i16 元素的向量加法，并逐元素校验结果。

1. 在头歌打开实验环境，在 VSCode 的 `main` 分支修改代码。
2. 香橙派入口是 `examples/vecadd/mlir/add_310b1.mlir`；310P 入口是 `examples/vecadd310p/kernel.cpp`。
3. 执行 `git add`、`git commit`、`git push origin main`，把修改推送到个人或小组仓库。
4. 点击头歌“评测”可初始化面板并运行 Orange、310P 两组正确性测试；每组占 50 分。
5. 通过头歌的端口映射打开容器 8088 端口，选择对应实验并提交。设备由面板自动选择；可查看排队、日志和结果。

```bash
git checkout main
git add examples/vecadd examples/vecadd310p
git commit -m "修改 vecadd"
git push origin main
# 如面板未启动，且管理员已配置环境：
bash .eval/start-monitor.sh
```

`challenges.yaml` 配置后端类型、学生提供的评测脚本、执行超时和排队超时。仓库地址与分支由工作区 Git 自动读取；提交会绑定具体 commit，避免排队期间的新 push 改变本次评测版本。

面板分开显示排队与任务执行耗时。内核提交及同步耗时以微秒单独显示，包含主机调用开销，不等同于纯设备指令耗时。默认两个关卡都使用 `script_source: repo`，由学生在 `script` 中指定仓库里的入口；后端拉取学生提交后执行该脚本。教师端只注入 broker 凭据和 CA，学生仓库不保存这些凭据。

参考：https://github.com/zkdliushuo/orangepi-ascendnpuir-examples

## 可选的 matmul 接入示例

学生简明手册配套 `examples/matmul_ir`、`examples/matmul_triton`、`run_matmul_ir.sh`、`run_matmul_triton.sh` 与 `scripts/30_build_matmul_ir.sh`。将 `challenges.matmul.example.yaml` 的两个条目合并到现有 `challenges.yaml`，保留原有 vecadd 条目；默认配置没有自动启用这两个实验。

新增自主实验设置 `script_source: repo`，`script` 指向学生仓库内的 Bash 脚本，无需教师在 `/etc/eval-monitor/teacher` 登记。提交并推送源码、脚本与 YAML 后，在没有未完成任务时重启当前学生容器的 monitor，刷新面板再选择新关卡。默认 vecadd 和新增任务均使用学生提供的脚本；请参考 `run_vecadd.sh`、`run_vecadd_310p.sh` 与 matmul 示例编写自己的入口。Broker、agent 路由和容量不变。

`scripts/evaluate_student_matmul.sh` 是可运行的学生入口示例：开启 `set -euo pipefail`，再调用仓库中的 `run_matmul_ir.sh` 完成编译、设备运行与独立数值校验。退出 0 表示自测成功，非 0 保留失败；不要用单独打印 PASS 代替校验。仓库脚本和学生源代码使用同一个已推送的 commit，均在现有无网络沙箱中运行。

Orange 的 16×16×16 FP32 matmul 使用 SCF、memref、arith，经 BiShengIR/hivmc/CCEC 编译为 310B1 内核，已在真实面板任务中通过 `0/256 mismatched` 与 `MATMUL PASS`；它是标量教学实现。CPU 仅用于生成独立参考值。

Triton 示例提供 32×32×32 FP16 分块 matmul 源码，入口先执行 `check_env.py`。当前 310P 沙箱实测缺少 torch、torch_npu、triton，返回退出码 78 与 `ENV_MISSING`，没有执行矩阵乘法。官方当前支持产品列表未列出 310P；环境检查也会阻止未经验证的 310P 目标。需要助教先验证适配并配置沙箱镜像，不能通过在学生容器中安装包或跳过检查解决。

这两个面板实验不自动进入头歌正式评分。原有 `.eval/platform-evaluate.py` 仍绑定 vecadd，教师新增正式任务时必须同时扩充映射、成功文本与测试用例。

## RMSNorm 完整学生实验

新增 [RMSNorm IR 示例](examples/rmsnorm_ir/README.md)：8×32 FP32，在 Orange 上编译并运行。复制源码、host、`scripts/31_build_rmsnorm_ir.sh` 与 `run_rmsnorm_ir.sh`，把 `challenges.rmsnorm.example.yaml` 的条目合并到自己的 YAML，commit、push 后从面板提交。已通过正确版本、故意错误版本和恢复版本的真机验证。
