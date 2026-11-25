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

`challenges.yaml` 配置后端类型、教师脚本、执行超时和排队超时。仓库地址与分支由工作区 Git 自动读取；提交会绑定具体 commit，避免排队期间的新 push 改变本次评测版本。

面板分开显示排队与任务执行耗时。内核提交及同步耗时以微秒单独显示，包含主机调用开销，不等同于纯设备指令耗时。教师端注入 broker 凭据、CA 和评测脚本，学生仓库不保存这些凭据。

参考：https://github.com/zkdliushuo/orangepi-ascendnpuir-examples
