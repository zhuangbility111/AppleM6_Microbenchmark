# 参考资料

本目录存放做这个项目时要查的技术文档，以及它们的索引。

| 子目录 | 放什么 |
|---|---|
| `papers/` | 论文、学位论文的 PDF |
| `vendor/` | Apple / Arm 官方文档（优化指南、指令集与 SME 规范等） |
| `web/` | 博客、网页的本地存档（PDF 或 HTML） |

约定：

- 文件名用 `作者-年份-主题.pdf` 这种小写加连字符的形式。
- 每放进一份文档，就在下面的索引里加一行：是什么、原始链接、对本项目有什么用。只有链接没有本地文件的也照样登记。
- 第三方文档只留在本机，不进 git（见 `.gitignore`），进 git 的只有这份索引。
- 索引里写的"发现"都来自对应资料本身，不是本项目的测量结果；引用到结论里之前要回到原文核对。

资料调研日期：2026-12-29。当时没有找到公开的、系统的 M6 核心微架构测量工作，也没有针对 M5/M6 的系统性 HPC 研究；发表前需要重新检索。

## 一、本项目的方法模板（用测得的参数预测 kernel 性能）

| 资料 | 链接 | 用途 |
|---|---|---|
| Laukemann, Hager, Wellein: *Microarchitectural comparison and in-core modeling of state-of-the-art CPUs: Grace, Sapphire Rapids, and Genoa* | https://arxiv.org/pdf/2409.08108 | 最接近本项目的做法：测端口模型，再用 OSACA 预测 kernel 并与实测对比 |
| Alappat 等: *ECM modeling and performance tuning of SpMV and Lattice QCD on A64FX* | https://arxiv.org/abs/2103.03013 | 在 Arm 核上把核内模型和内存层级合起来（ECM），以 SpMV 为例 |
| 同一工作的报告幻灯片（FAU） | https://hpc.fau.de/files/2021/08/2021-08-12_a64fx_symposium_gha.pdf | 同上，图示更直观 |
| OSACA | https://github.com/RRZE-HPC/OSACA | 核内吞吐/关键路径分析工具；Apple 只有 M1 Firestorm 的机器模型，M6 三档都没有 |
| LIKWID | https://github.com/RRZE-HPC/likwid | 只在 Linux 下支持 Apple M1，macOS 上用不了 likwid-bench |

## 二、Apple 核心的微架构测量（方法可借鉴）

| 资料 | 链接 | 用途 |
|---|---|---|
| jiegec：微架构逆向方法总述 | https://jia.je/hardware/2024/12/27/cpu-uarch-reverse-engineering-methodology/ | ROB、物理寄存器、调度器、load/store 队列等的测法 |
| jiegec：Apple M1 | https://jia.je/hardware/2024/12/26/apple-m1/ | 逐项测量的写法范例 |
| jiegec：Apple M2 | https://jia.je/hardware/2026/07/06/apple-m2/ | 同上 |
| jiegec：Apple M4 | https://jia.je/hardware/2025/05/21/apple-m4/ | 离 M6 最近的一代；含 load 值预测的观察 |
| jiegec/cpu-micro-benchmarks（MIT 许可） | https://github.com/jiegec/cpu-micro-benchmarks | 上述博客的测试代码 |
| jiegec 等：Firestorm / Oryon 条件分支预测器 | https://arxiv.org/abs/2411.13900 | 分支预测器结构；本项目只关心短循环出口的预测 |
| Dougall Johnson：Firestorm 概览与逐指令数据 | https://dougallj.github.io/applecpu/firestorm.html | M1 的端口分配、延迟表；逐指令测量的呈现方式 |
| F. Sidler：*Benchmarking M-series Apple CPUs*（ETH 学期论文，2025）本地：`papers/sidler-2025-benchmarking-m-series-apple-cpus.pdf` | https://acl.inf.ethz.ch/teaching/fastcode/2025/benchmarking_m_series_apple_cpus.pdf | M1 Pro / M3 Max 的指令延迟与吞吐测量 |
| Ravichandran, Yan：*Fractal: An Operating System Designed for Microarchitecture Reverse Engineering* 本地：`papers/ravichandran-yan-2026-fractal.pdf` | https://people.csail.mit.edu/mengjia/data/2026.SP.fractal.pdf | 在裸机上做低噪声微架构实验（只移植到 M1）；说明 macOS 下噪声来源 |
| SLAP / FLOP | https://predictors.fail/ | Apple 核的 load 地址预测与 load 值预测 |
| EXAM | https://arxiv.org/abs/2504.13385 | Apple 核相关的安全向逆向工作 |
| SLAC | https://arxiv.org/abs/2608.09075 | 同上 |

## 三、M6 相关的公开信息与数据点

| 资料 | 链接 | 用途 |
|---|---|---|
| Apple 新闻稿（2026-08-25） | https://www.apple.com/newsroom/2026/08/apple-introduces-m6-and-m5-ultra-for-a-big-leap-in-performance-and-ai-compute/ | 官方规格：2 Super + 4 Performance + 6 Efficiency，2 nm |
| Macworld：M6 deep dive | https://www.macworld.com/article/3252009/m6-deep-dive-a-brilliant-2nm-design-held-back-by-bandwidth.html | 缓存层级（含 Super 核私有 L2）、内存带宽的说法 |
| 极客湾 M6 评测（视频） | https://youtube.com/watch?v=zPJw2f8zJlg | SPEC CPU 成绩、三档核心频率与定性对比 |
| 上述评测的文字整理 | https://www.kocpc.com.tw/archives/669708 | 同上，便于引用 |
| 极客湾 A20 Pro 评测的文字整理 | https://en.kocpc.com.tw/archives/25562 | 同代手机核心，可对照 |
| High Yield / SemiAnalysis 芯片版图分析（视频） | https://youtube.com/watch?v=uA7WLmlg1kM | 各模块面积、缓存布局 |
| Bergach：M6 上的 SME2 测量 | https://arxiv.org/abs/2609.32237 | SME2 矩阵单元的吞吐、多线程不扩展、带宽数据 |
| QuantEcon/benchmarks PR #54 | https://github.com/QuantEcon/benchmarks/pull/54 | Numba 版 STREAM triad 在 M6 上的带宽数据点 |
| exelban/stats issue #3691 | https://github.com/exelban/stats/issues/3691 | M6 上无法只靠 QoS 把线程放到 Performance 档 |

## 四、HPC 与 SME

| 资料 | 链接 | 用途 |
|---|---|---|
| *Apple vs. Oranges*（M1–M4 的 HPC 性能与能效） | https://arxiv.org/abs/2502.05317 | HPC 向评测的做法：STREAM、自写 kernel、用 powermetrics 测功耗 |
| *Hello SME!* | https://arxiv.org/abs/2409.18779 | 用 SME 生成小矩阵乘 kernel |
| Demystifying ARM SME | https://arxiv.org/abs/2512.21473 | SME 的性能特性 |
| tzakharko/m4-sme-exploration | https://github.com/tzakharko/m4-sme-exploration | M4 上 SME 单元的实测笔记 |

## 五、工具与平台

| 资料 | 链接 | 用途 |
|---|---|---|
| ibireme 的 kpc 示例 | https://gist.github.com/ibireme/173517c208c7dc333ba962c1f0d67d12 | 通过私有 kperf/kpc 框架读 PMU（需要 root） |
| macperf | https://github.com/saroopmakhija/macperf | 同上，封装成工具 |
| mperf | https://github.com/tmcgilchrist/mperf | 同上 |
| Apple PMU 使用笔记 | https://blog.bugsiki.dev/posts/apple-pmu/ | 计数器掩码冲突等坑 |
| Apple Silicon CPU Optimization Guide | https://developer.apple.com/documentation/apple-silicon/cpu-optimization-guide | 官方优化指南；需要登录下载，拿到后放 `vendor/` |
| Asahi Linux 的 M6 支持状态 | https://asahilinux.org/docs/platform/feature-support/m6/ | 调研时各项均为 TBA，Linux 路线暂不可用 |
| Aurora Silicon beta | https://aurorasilicon.org/blog/aurora-beta/ | 声称支持 M6，PMU 状态未知 |

## 六、本机上的资料

| 资料 | 位置 | 用途 |
|---|---|---|
| M6 的 PMU 事件数据库 | `/usr/share/kpep/cpu_100000c_2_6d0ccb0c.plist` | 136 个事件、2 个固定计数器、8 个可配置计数器；接入 PMU 后端时用 |

## 七、框架所依赖的系统接口

| 资料 | 链接 | 用途 |
|---|---|---|
| XNU 源码中 `thread_selfcounts` 的实现 | https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/sys_recount.c | 框架主计时后端所用的系统调用：六种取数方式、按性能档位排列、时间以 Mach 时间单位给出、不做权限检查。它没有公开头文件，行为以本机实测为准，见 `docs/framework.md` |
