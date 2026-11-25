# CANN 9.0.0 vecadd 实验

学生在 `main` 分支修改 `examples/vecadd/mlir/add_310b1.mlir`，提交并推送后，在评测面板选择 vecadd 并执行。
远端 agent 使用 CANN 9.0.0 和 BiShengIR 1.2.0 编译算子，在 310B1 上运行 1024 个 i16 元素的向量加法并校验输出。

```bash
git checkout main
git add examples/vecadd
git commit -m "修改 vecadd"
git push origin main
bash .eval/start-monitor.sh
```

`challenges.yaml` 配置设备类型、教师脚本和超时；默认分支为 main。工作区 Git 信息由面板自动读取。
排队等待与任务执行耗时分别显示；内核提交及同步耗时使用微秒单独显示，包含主机调用开销。
教师端维护 broker 凭据和 CA，学生仓库不保存这些凭据。设备工具链位于远端，不需要安装在学生容器中。

参考：https://github.com/zkdliushuo/orangepi-ascendnpuir-examples
