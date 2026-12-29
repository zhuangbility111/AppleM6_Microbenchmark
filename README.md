# Apple M6 HPC microbenchmark

## 这个项目做什么

在 Apple M6 的三档 CPU 核心上，回答两个连在一起的问题：

1. **HPC kernel 能跑多快**：reduction、axpy/triad、stencil、SpMV、小矩阵 GEMM 这类 kernel，在每一档核心上的单线程性能，以及多线程下的扩展情况。
2. **为什么是这个速度**：测出决定这些 kernel 性能的硬件参数——管线宽度、各类执行单元的个数、指令延迟、乱序窗口、每周期 load/store 数、各级缓存的延迟与带宽、预取与写分配行为——并用这些参数**预测** kernel 性能，再与实测对比。

预测与实测对得上，说明参数测对了、模型够用；对不上的地方就是下一步要查的问题。这是 RRZE（Erlangen）一系工作的做法（见 `docs/references/README.md` 第一节）；截至 2026-12-29 的调研，没有找到针对 M6 的同类公开工作。

最终产出是每一档核心的一份"机器模型"（参数表）、一组 kernel 的实测数据，以及预测与实测的对照。

## 范围

做：

- `incore/` 核内参数、`memory/` 内存层级参数——只测能解释某个 HPC kernel 行为的参数，每个测试都要写明它解释什么。
- `kernels/` HPC kernel 的实测。
- `model/` 用前两类参数预测第三类的结果。

不做：

- 纯逆向性质的测量（分支预测器/BTB 的内部结构、侧信道等），除非某个 kernel 的行为需要它来解释。
- GPU、神经网络引擎。
- 跨机型的横向评测。

SME（流式模式和矩阵单元）在范围内。核心的能耗可以测（`--energy`，见 `docs/framework.md` 3.6 节）。

待定（需要 root，见 `docs/plan.md`）：PMU 事件计数。

## 主要结果

单线程，除注明外。完整的参数表、kernel 实测、模型对照和说明见 `docs/results.md`。

| | S | P | E |
|---|---|---|---|
| 每周期指令数；128 位浮点单元；128 位 load / store | 10；4；3 / 2 | 7；3；2 / 2 | 6；3；2 / 1 |
| 重排缓冲（条目，推断） | 475 | 217 | 150 |
| 内存延迟（256 MB 随机） | 85.8 ns | 91 ns | 91.1 ns |
| 读内存（512 MB，NEON） | 98.5 GB/s | 94.1 GB/s | 41.5 GB/s |
| 双精度矩阵乘，NEON | 72 GFLOPS | 51.9 GFLOPS | 34.6 GFLOPS |
| 双精度矩阵乘，SME，深度 512 | 559 GFLOPS | 551 GFLOPS | 92.4 GFLOPS |

- S、P 的 6 个核共用一个 SME 单元，E 的 6 个核另有一个；SME 只要一个线程，多开没有用。12 个核一起用 NEON 做双精度矩阵乘是 553 GFLOPS，与两个 SME 单元合计的 591 相当。
- 内存带宽两个核就用满了：一个 S 核读 99.8 GB/s，两个 146 GB/s，全部核心也只有约 150 GB/s。
- 用测到的参数预测手写 kernel 的速度，误差在 10% 以内的：

| 数据所在 | S | P | E |
|---|---|---|---|
| L1 | 29 / 32 | 29 / 32 | 30 / 32 |
| L2 | 20 / 23 | 15 / 23 | 18 / 23 |
| 内存 | 12 / 14 | 11 / 14 | 12 / 14 |
| 合计 | 61 / 69 | 55 / 69 | 60 / 69 |

- 给写 HPC 代码的人的 14 条建议见 `docs/results.md` 第 1.2 节；没有解决的问题见第 9 节。

## 被测机器

| | |
|---|---|
| 机型 | MacBook Pro 14 英寸（`Mac18,1`），Apple M6，16 GB 内存 |
| 系统 | macOS 27.0（26A8425），页大小 16 KB |
| 工具链 | Apple clang 14.0.3（仅 Command Line Tools）；系统自带 Python 3.9、GNU Make 3.81；Homebrew 的 LLVM 23.1.8（SME 测试和 kernel 的第二份编译） |

| 档位 | 记号 | cpu 编号 | L1I / L1D | L2 | 实测最高频率 |
|---|---|---|---|---|---|
| Super | S | 6–7 | 192 KB / 128 KB | 20 MB（与 P 档共享） | 4.788 GHz |
| Performance | P | 8–11 | 128 KB / 64 KB | 20 MB（与 S 档共享） | 4.512 GHz |
| Efficiency | E | 0–5 | 160 KB / 96 KB | 8 MB | 2.940 GHz |

缓存大小来自 `sysctl`，与测到的延迟曲线相符；每个 S 核在共享的 L2 之前还有约 1.5 MB 私有的一级。cpu 编号来自设备树，频率是本框架测得的（周期数除以在核时间）。macOS 不提供绑核，三档核心怎么选、怎么校验见 `docs/framework.md`。

## 目录

```
core/       测量基础设施：选档位并校验、计时、采样统计、结果输出、运行器、汇编测试生成器
check/      框架自测（make check）：答案事先已知的检查
incore/     核内参数的测试
memory/     内存层级参数的测试
kernels/    HPC kernel
model/      用 incore、memory 的参数预测 kernels 的结果，并与实测对比
analysis/   读结果、出表和图
results/    原始结果，每次运行一个目录，只追加不修改
docs/       计划、框架说明、笔记、参考资料
```

## 怎么用

```sh
make                                  # 生成并编译，得到 build/m6bench
make check                            # 框架自测
build/m6bench --list                  # 列出所有测试的声明
core/run.py                           # 在 S、P、E 三档上跑全部测试，结果存入 results/
core/run.py --tiers S --filter 'incore.*' --tag trial
analysis/summarize.py                 # 汇总最近一次运行
```

不需要 root。SME 的测试和 kernel 的第二个编译器版本需要 Homebrew 的 LLVM（`/opt/homebrew/opt/llvm`）；没有它，`make` 会跳过这些测试，其余照常。

## 当前状态（2026-12-29）

计划的阶段 0–4 和能耗都已完成：框架、测试、kernel 和模型写好并经过独立 review，正式结果测完，结论也经过独立 review（见 `docs/review-log.md`）。还没有做的是 PMU 事件计数，它需要 root（`docs/plan.md` 待决事项 2）。

`results/` 里有效的是提交 `085d266` 的那一轮，清单在 `docs/results.md` 第 10 节。更早的两批（`20261229-020536` 的框架检查和第一轮正式运行）只留作对照。

## 文档

- `docs/plan.md`：分阶段计划、每阶段的完成标准、待你决定的事项。
- `docs/results.md`：机器参数、kernel 实测、预测与实测的对照，以及对写 HPC 代码的含义。
- `docs/framework.md`：框架怎么工作、怎么新增测试、结果文件的格式。
- `docs/review-log.md`：每次 review 的意见和处理。
- `docs/notes/`：带日期的实验笔记（现象、未解问题）。
- `docs/references/README.md`：参考资料索引。
- `CLAUDE.md`：在这个项目里工作要遵守的规则。
