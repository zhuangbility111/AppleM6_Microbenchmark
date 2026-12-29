# References

This directory holds the technical documents needed for work on this project, and an index of them.

| Subdirectory | What goes there |
|---|---|
| `papers/` | PDFs of papers and theses |
| `vendor/` | Official documents from Apple / Arm (optimization guides, instruction set and SME specifications, and so on) |
| `web/` | Local copies of blog posts and web pages (PDF or HTML) |

Conventions:

- File names are in lower case with hyphens, in the form `author-year-topic.pdf`.
- For every document that is added, the index below gets a line: what it is, the original link, and what it is good for in this project. Items with only a link and no local file are listed all the same.
- Third-party documents stay on this machine only and do not go into git (see `.gitignore`); only this index does.
- The "findings" mentioned in the index all come from the sources themselves and are not measurements of this project; before one is cited in a conclusion, it has to be checked against the original.

Date of the literature survey: 2026-12-29. At that time, no public and systematic measurement of the microarchitecture of the M6 cores was found, and no systematic HPC study of the M5/M6 either; the search has to be repeated before publication.

## 1. Templates for the method of this project (predicting kernel performance from measured parameters)

| Source | Link | Use |
|---|---|---|
| Laukemann, Hager, Wellein: *Microarchitectural comparison and in-core modeling of state-of-the-art CPUs: Grace, Sapphire Rapids, and Genoa* | https://arxiv.org/pdf/2409.08108 | Closest to the approach of this project: measures the port model, then predicts kernels with OSACA and compares them with measurements |
| Alappat et al.: *ECM modeling and performance tuning of SpMV and Lattice QCD on A64FX* | https://arxiv.org/abs/2103.03013 | Combines the in-core model with the memory hierarchy (ECM) on an Arm core, with SpMV as the example |
| Slides of a talk on the same work (FAU) | https://hpc.fau.de/files/2021/08/2021-08-12_a64fx_symposium_gha.pdf | Same as above, with figures that are easier to grasp |
| OSACA | https://github.com/RRZE-HPC/OSACA | Tool for in-core throughput/critical path analysis; for Apple it has only a machine model of the M1 Firestorm, and none for any of the three M6 tiers |
| LIKWID | https://github.com/RRZE-HPC/likwid | Supports the Apple M1 only under Linux; likwid-bench cannot be used on macOS |

## 2. Microarchitecture measurements of Apple cores (methods worth borrowing)

| Source | Link | Use |
|---|---|---|
| jiegec: overview of methods for reverse engineering a microarchitecture | https://jia.je/hardware/2024/12/27/cpu-uarch-reverse-engineering-methodology/ | How to measure the ROB, physical registers, schedulers, load/store queues and so on |
| jiegec: Apple M1 | https://jia.je/hardware/2024/12/26/apple-m1/ | An example of how to write up measurements item by item |
| jiegec: Apple M2 | https://jia.je/hardware/2026/07/06/apple-m2/ | Same as above |
| jiegec: Apple M4 | https://jia.je/hardware/2025/05/21/apple-m4/ | The generation closest to the M6; includes observations of load value prediction |
| jiegec/cpu-micro-benchmarks (MIT license) | https://github.com/jiegec/cpu-micro-benchmarks | Test code for the blog posts above |
| jiegec et al.: Firestorm / Oryon conditional branch predictors | https://arxiv.org/abs/2411.13900 | Structure of the branch predictors; this project only cares about how the exits of short loops are predicted |
| Dougall Johnson: Firestorm overview and data for each instruction | https://dougallj.github.io/applecpu/firestorm.html | Port assignment and latency tables of the M1; a way of presenting measurements instruction by instruction |
| F. Sidler: *Benchmarking M-series Apple CPUs* (ETH semester thesis, 2025), local: `papers/sidler-2025-benchmarking-m-series-apple-cpus.pdf` | https://acl.inf.ethz.ch/teaching/fastcode/2025/benchmarking_m_series_apple_cpus.pdf | Measurements of instruction latency and throughput on the M1 Pro / M3 Max |
| Ravichandran, Yan: *Fractal: An Operating System Designed for Microarchitecture Reverse Engineering*, local: `papers/ravichandran-yan-2026-fractal.pdf` | https://people.csail.mit.edu/mengjia/data/2026.SP.fractal.pdf | Microarchitecture experiments with low noise on bare metal (ported only to the M1); explains where the noise under macOS comes from |
| SLAP / FLOP | https://predictors.fail/ | Load address prediction and load value prediction in Apple cores |
| EXAM | https://arxiv.org/abs/2504.13385 | Security-oriented reverse engineering related to Apple cores |
| SLAC | https://arxiv.org/abs/2608.09075 | Same as above |

## 3. Public information and data points on the M6

| Source | Link | Use |
|---|---|---|
| Apple press release (2026-08-25) | https://www.apple.com/newsroom/2026/08/apple-introduces-m6-and-m5-ultra-for-a-big-leap-in-performance-and-ai-compute/ | Official specifications: 2 Super + 4 Performance + 6 Efficiency, 2 nm |
| Macworld: M6 deep dive | https://www.macworld.com/article/3252009/m6-deep-dive-a-brilliant-2nm-design-held-back-by-bandwidth.html | Statements on the cache hierarchy (including the private L2 of the Super cores) and on the memory bandwidth |
| Geekerwan review of the M6 (video) | https://youtube.com/watch?v=zPJw2f8zJlg | SPEC CPU scores, clocks of the three core tiers and a qualitative comparison |
| Write-up of the review above | https://www.kocpc.com.tw/archives/669708 | Same as above, easier to cite |
| Write-up of the Geekerwan review of the A20 Pro | https://en.kocpc.com.tw/archives/25562 | Phone cores of the same generation, for comparison |
| High Yield / SemiAnalysis analysis of the die layout (video) | https://youtube.com/watch?v=uA7WLmlg1kM | Area of the individual blocks, layout of the caches |
| Bergach: SME2 measurements on the M6 | https://arxiv.org/abs/2609.32237 | Throughput of the SME2 matrix unit, no scaling with several threads, bandwidth data |
| QuantEcon/benchmarks PR #54 | https://github.com/QuantEcon/benchmarks/pull/54 | Bandwidth data points for a Numba version of STREAM triad on the M6 |
| exelban/stats issue #3691 | https://github.com/exelban/stats/issues/3691 | On the M6, QoS alone cannot put a thread on the Performance tier |

## 4. HPC and SME

| Source | Link | Use |
|---|---|---|
| *Apple vs. Oranges* (HPC performance and energy efficiency of the M1–M4) | https://arxiv.org/abs/2502.05317 | How an HPC-oriented evaluation is done: STREAM, self-written kernels, power measured with powermetrics |
| *Hello SME!* | https://arxiv.org/abs/2409.18779 | Generating kernels for small matrix multiplications with SME |
| Demystifying ARM SME | https://arxiv.org/abs/2512.21473 | Performance characteristics of SME |
| tzakharko/m4-sme-exploration | https://github.com/tzakharko/m4-sme-exploration | Notes on measurements of the SME unit in the M4 |

## 5. Tools and platforms

| Source | Link | Use |
|---|---|---|
| kpc example by ibireme | https://gist.github.com/ibireme/173517c208c7dc333ba962c1f0d67d12 | Reads the PMU through the private kperf/kpc frameworks (needs root) |
| macperf | https://github.com/saroopmakhija/macperf | Same as above, packaged as a tool |
| mperf | https://github.com/tmcgilchrist/mperf | Same as above |
| Notes on using the Apple PMU | https://blog.bugsiki.dev/posts/apple-pmu/ | Pitfalls such as conflicting counter masks |
| Apple Silicon CPU Optimization Guide | https://developer.apple.com/documentation/apple-silicon/cpu-optimization-guide | Official optimization guide; the download requires a login; once obtained it goes into `vendor/` |
| Status of M6 support in Asahi Linux | https://asahilinux.org/docs/platform/feature-support/m6/ | Every item was TBA at the time of the survey; Linux is not an option for now |
| Aurora Silicon beta | https://aurorasilicon.org/blog/aurora-beta/ | Claims to support the M6; status of the PMU unknown |

## 6. Material on this machine

| Source | Location | Use |
|---|---|---|
| PMU event database of the M6 | `/usr/share/kpep/cpu_100000c_2_6d0ccb0c.plist` | 136 events, 2 fixed counters, 8 configurable counters; macOS 27 refuses to count them (control experiment 23) |

## 7. System interfaces the framework depends on

| Source | Link | Use |
|---|---|---|
| Implementation of `thread_selfcounts` in the XNU source code | https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/sys_recount.c | The system call used by the main timing backend of the framework: six ways to read the counts, arranged by performance level, times in Mach time units, no permission check. It has no public header; rely on its behavior as measured on this machine, see `docs/framework.md` |
