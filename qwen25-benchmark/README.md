# Qwen2.5-0.5B：参考部署、编译测速与融合计数

本目录服从上层 README / AGENTS.md。本机只编辑、静态检查，运行和性能数据来自服务器 `~/ascend-workspace/qwen25-benchmark`；不向 `test` 写入日常实验。

模型为 `Qwen/Qwen2.5-0.5B-Instruct`，固定 revision `7ae557604adf67be50417f59c2c2f167def9a775`。权重 SHA-256：`fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe`，已与官方 API 的 LFS SHA-256 比较。依赖在 `.venv`，不改共享 CANN/驱动。首次安装可执行 `bash setup.sh`；网络继承调用者，不在下载中切换节点。安装实录及全部依赖版本留在服务器。

## 运行入口（均在服务器执行）

```bash
cd ~/ascend-workspace/qwen25-benchmark

# CPU 参考模型：中文生成 + prefill/cached decode 独立统计
bash run.sh profile --seq-len 16 --warmup 2 --repeats 5 --profile-repeats 2

# 千问完整前向的静态 ONNX 导出、ATC 编译；不含 KV-cache 输入/输出
bash run.sh compile --seq-len 16 --timeout 900

# 修改 ATC 选项/依赖后复用导出，不复制其外部权重
bash run.sh compile --seq-len 16 --reuse-export /绝对路径/qwen-prefill.onnx

# 只有成功生成 .om 后才能执行、校验、计时；失败不会回退到 CPU
bash run.sh npu --compile-dir /绝对路径/成功的编译目录

# 独立采集 NPU trace，统计实际 op_summary 的算子类型/次数/耗时
bash run.sh profile-npu --compile-dir /绝对路径/成功的编译目录

# 读取 .om 优化后图，核对默认编译器已经融合的部分
bash run.sh inspect-om --compile-dir /绝对路径/成功的编译目录

# 三组固定形状输入，对比 NPU 与 FP32 参考
bash run.sh validate --compile-dir /绝对路径/成功的编译目录

# 现有 MLIR -> bishengir/hivmc -> ccec -> 内核/主机程序构建耗时
# 这是 add2/add3 算例，不是千问模型；在本次输出目录的私有副本构建
bash run.sh compile-npuir --repeats 3
```

`run.sh` 自动加载环境，并使用全项目同一个 `.locks/npu0.lock` 串行执行。输出保存到新的 `runs/<UTC时间>-<类型>/`，不覆盖之前的结果。CPU 模型也在锁内运行，以免争用主机资源影响正在进行的评测。单独调用 Python 文件时，使用者必须自行持锁。`chat.py` 提供最小 CPU 离线问答入口，不是 NPU 推理入口。

## 计数器如何使用

- `profile_ops.py`：CPU 参考。在 prefill 和固定 KV 长度的一步 decode 上分别输出 `*-operators.csv`、`*-modules.csv`、Chrome trace 和 `profile-summary.json`。CSV 记录 ATen 调用次数、输入形状、自身耗时及包含子调用的耗时。模块包含时间有重叠，不能相加当端到端时间。ATen 调用也不等于 NPU 内核启动次数。
- `compile_bench.py`：导出后的 `graph-counts.json` 统计 ONNX 节点及生产者/消费者连接，识别 `x*sigmoid(x)` 和仅有一个消费者的后续 Mul 链。图中的 Constant、Cast、形状算子会被编译器消除或融合，不能当作实机 launch 计数。
- `inspect_om.py`：读取 `.om` 优化后的图及原始算子属性，统计已融合片段、独立 gate 乘法边界、Cast/TransData 和输出投影形状。这些是编译产物证据，仍不是实测 launch 或设备耗时。节点类型和融合前的类型不一定相同，不能仅凭节点名称判断其实际计算。
- `profile_npu.py` / `summarize_npu.py`：成功执行 NPU 模型后才有实际 NPU 算子计数。按 task duration 总和排序；跨流时间可能重叠，不等于端到端时间。输出列出原始 CSV 来源。采集本身有开销，不能代替未开启 profiler 的延迟测量。

融合候选先按相关 ATen **自身时间**排列，不按整个 MLP 的包含时间排列。SiLU + Mul 的候选预算只取两种逐元素运算，剔除三个 GEMM；RMSNorm 候选统计其展开区域。这个数表示 CPU 上观察到的区域成本，不是可全部消除的时间，也不证明 NPU 编译器没有融合。还需要默认 ATC/AscendNPU-IR 的优化后图、设备 trace，以及相同输入图的优化开关对照。

## 计时与正确性边界

CPU 基准使用 FP32、batch=1、4 线程。prefill 包含整个输入的 logits 与 KV 生成；decode 使用同一份 legacy tuple cache，固定上下文长度，不会随重复次数增长。分配/前向输出开销在计时内，加载和分词不在计时内。两阶段不混成一个 tokens/s。

ATC 路径使用固定 batch=1、长度16的完整模型前向；导出 FP32，允许 ATC 转 FP16，输出最后位置 logits，不导出缓存。记录 ONNX 导出与 ATC 墙钟耗时；每次使用新输出目录，但未隔离 CANN 的持久算子缓存，不能称为严格冷编译。导出的大权重分离文件必须保留在 ONNX 同目录。复用导出时不重新计导出耗时。

ACL 入口分别记录模型加载、第一次执行、预热后执行；同步 `acl.mdl.execute` 的 host 时间不含模型加载、分配、H2D/D2H。参考 logits 来自导出前 FP32 模型，预先固定 `rtol=0.05, atol=0.15`；失败返回非零，记录最大绝对误差与 top-1。当前仅为部署 smoke 校验，后续优化比较需要更多输入/形状和独立参考。

`compile-npuir` 测整个现有 `build.sh`（两个内核、注解修补、设备链接、主机 C++ 构建），保留逐次日志、源码哈希和中位数，不将其称为单个 Pass 的时间。脚本只构建，不重新声称得到 NPU 正确性/加速结果。

实测索引见 [RESULTS.md](RESULTS.md)。模型权重、虚拟环境、构建产物和大 trace 只留服务器，不进入正式提交。
