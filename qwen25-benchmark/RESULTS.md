# 2026-12-13 服务器实测

已部署 `Qwen/Qwen2.5-0.5B-Instruct`，revision、权重哈希见本目录 README。已验证的整模型 NPU 路径为 **Transformers → 静态 ONNX → CANN 9.0.0 ATC → ACL → Ascend310B1**。CPU 参考环境为 PyTorch 2.6.0+cpu / Transformers 4.46.3。没有安装 torch_npu，也没有把千问接入 AscendNPU-IR；原有 AscendNPU-IR 仍是独立的算子级路径。

## 编译与执行

| 项目 | 实测 | 范围 |
| --- | ---: | --- |
| 千问 ONNX 导出 | 107.4964 s | FP32、batch1、长度16、无 KV-cache；含写出约2.4GiB外部权重 |
| 千问 ATC 成功编译 | 284.2997 s | Ascend310B1，allow_fp32_to_fp16，复用前述 ONNX；未隔离持久算子缓存 |
| `.om` 模型加载 | 4.6953 s | ACL 加载，模型约1.5GiB |
| 首次 NPU 前向 | 44.0965 ms | 静态长度16，输出最后位置 logits |
| 预热后 NPU 前向中位数 | **41.4378 ms** | 预热3次、测量10次，同步 ACL host 计时，不含分配/加载/H2D/D2H |
| 既有 AscendNPU-IR 算例完整构建 | **8.4455 s** | 3次分别8.9766、8.4127、8.4455秒；65536个i16，两个内核及主机程序 |

整模型 NPU 计时不包括 KV-cache decode，也不是首 token 端到端延迟。当前尚未部署 NPU 自回归生成循环。CPU 参考已完成中文生成，输出“我叫通义千问，是阿里云自主研发的超大规模语言模型”（生成上限16 token）。CPU prefill 中位数1153.1711ms、固定KV长度16的一步decode中位数917.4986ms；这些使用FP32，输出/计算范围也不同，不据此宣称相对于NPU的加速比。

3组固定形状输入均在预先指定的 `rtol=0.05, atol=0.15` 下通过，top-1均一致：

| 输入 | 最大绝对误差 | 结果 |
| --- | ---: | --- |
| 连续 token ID | 0.14536965 | PASS |
| 中文文本 token | 0.05537796 | PASS |
| 固定种子随机 ID | 0.14361286 | PASS |

这是部署 smoke 校验。没有声称达到任意任务精度要求；后续优化须沿用基线容差，并扩大形状、语料和边界覆盖。设备 `Health: Alarm` 为既有状态，未做共享环境升级或设备修复。

## 计数器结果与优先方向

每次前向有49次RMSNorm、24次MLP、24次Attention、169次Linear模块调用。ONNX图有2985个节点；优化后的OM图有1746个节点，包括291个Cast、124个TransData、124个AutomaticBufferFusionOp。图节点数不等于实机内核启动次数。

| 建议研究顺序 | 图中证据 | 应优化的边界 |
| --- | --- | --- |
| 1. RMSNorm及残差周边 | 49处`Add+Sqrt`、49处`RealDiv+Mul`已局部融合，48处平方/均值归约也有局部融合 | 把仍分开的片段及必要Cast/搬运进一步合并；检查归约精度与残差多消费者，不能把49处都当作未融合Norm |
| 2. SwiGLU的SiLU与gate乘法 | 24处`Sigmoid+Mul`已经融合，但24个后续gate乘法边界仍为独立节点（部分节点类型名为Cast） | 将`SiLU(gate)*up`跨现有边界合并；不要重复把SiLU内部融合当新工作 |
| 3. RoPE/Attention布局与逐元素链 | 24处`Mul+Mul+Add`、24处`RealDiv+Add`已有融合，全图仍有大量Transpose/TransData/Cast | 沿Q/K依赖检查布局传播和转换消除，不能直接删掉所有转换 |

这是结合重复模式、默认编译器不足、CPU相关区域成本给出的**工程研究顺序**，尚非NPU热点耗时排名。CPU profiler中，RMSNorm展开区域自身耗时在prefill/decode分别约13.29/9.56ms；SiLU+Mul约10.88/2.49ms。它们是带profiler时的区域成本，不是可全部消除的时间。Attention候选逐元素/复制区域约16.01/6.21ms，但不能视为单个合法可融合子图。

另一个值得优先做的编译图优化：OM中LM head的输出仍是`[1,16,151936]`，随后才Gather最后位置。仅需要最后位置logits时，可研究将选择前移到LM head输入，减少该投影的计算。默认产物证实该冗余仍存在，但目前尚未实现对应图重写/Pass，也没有其加速数据。

NPU `msprof` 采集实际执行了模型并再次通过校验，但工具返回 `Failed to find profiling data`，没有生成op_summary。未确定根因；当前不能提供NPU各算子耗时。脚本保留了采集入口和CSV聚合器，缺数据时返回非零。不能把CPU trace或静态OM计数包装成NPU profiling结果。

## 原始证据索引

以下均相对服务器本目录；本机仅保留小型结果副本，不复制权重/大构建/大trace。

- `install.log`、`install-atc.log`、`install-atc-extra.log`：用户环境安装记录；每次运行目录有`packages.txt`。
- `runs/20261213T114733Z-profile/`：CPU参考、计数CSV、两阶段trace、`profile-summary.json`。
- `runs/20261213T114833Z-compile/`：首次导出、ONNX和外部权重、图计数；首次ATC因缺decorator失败的原始日志。
- `runs/20261213T115247Z-compile/`：补齐依赖后ATC成功的`.om`、编译摘要、日志和`compiled-graph.json`。
- `runs/20261213T115856297842123-npu/`：未开启profiler的延迟、数值校验及NPU输出。
- `runs/20261213T115932566978959-profile-npu/`：msprof失败日志、该次实际模型执行结果。
- `runs/20261213T120111567077172-compile-npuir/`：3次构建计时、日志及私有源码/IR/内核副本。
- `runs/20261213T120459278575507-inspect-om/`：优化后图的`compiled-counts.json`及默认融合证据。
- `runs/20261213T120506357892431-validate/`：3组输入、FP32/NPU输出及`validation-summary.json`。

下一步：修复设备profiling采集；从Norm、SwiGLU或LM-head选择前移中选一个，保留Pass开关，使用同一输入图对比默认编译和自研变换；随后再接入NPU KV-cache decode及更长输入。
