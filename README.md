# Apple M6 HPC microbenchmark

## What this project does

It answers two connected questions about the three tiers of CPU cores in the Apple M6:

1. **How fast do HPC kernels run?** Reductions, axpy/triad, stencils, SpMV and small matrix multiplications (GEMM): their speed on one thread on every tier, and how they scale with the number of threads.
2. **Why are they this fast?** The project measures the hardware parameters that decide the speed of these kernels: pipeline width, number of execution units of every kind, instruction latencies, out-of-order window, loads and stores per cycle, latency and bandwidth of the caches, prefetching and write allocation. It then **predicts** the speed of the kernels from these parameters and compares it with the measurement.

Where prediction and measurement agree, the parameters are right and the model is good enough; where they do not, there is something left to find out. This is the approach of the work done at RRZE (Erlangen), see section 1 of `docs/references/README.md`. A survey on 2026-12-29 found no comparable public work on the M6.

The outcome is a "machine model" (parameter table) for every tier, measurements of a set of kernels, and a comparison of prediction and measurement.

## Scope

Included:

- `incore/` in-core parameters, `memory/` parameters of the memory hierarchy: only those that explain how some HPC kernel behaves, and every test has to state what it explains.
- `kernels/` measurements of HPC kernels.
- `model/` predicts the third group from the first two.

Not included:

- Measurements that are pure reverse engineering (internals of the branch predictor or the BTB, side channels and the like), unless a kernel cannot be explained without them.
- GPU and Neural Engine.
- Comparisons of different machines.

SME (streaming mode and the matrix unit) is included. The energy of the cores can be measured (`--energy`, see section 3.6 of `docs/framework.md`).

Not possible on this system: counting PMU events. macOS 27 refuses them even to root (see decision 2 in `docs/plan.md`).

## Main results

One thread unless stated otherwise. The full parameter tables, the kernel measurements, the comparison with the model and all remarks are in `docs/results.md`.

| | S | P | E |
|---|---|---|---|
| Instructions per cycle; 128-bit floating-point units; 128-bit loads / stores | 10; 4; 3 / 2 | 7; 3; 2 / 2 | 6; 3; 2 / 1 |
| Reorder buffer (entries, inferred) | 475 | 217 | 150 |
| Memory latency (256 MB in random order) | 85.8 ns | 91 ns | 91.1 ns |
| Reading memory (512 MB, NEON) | 98.5 GB/s | 94.1 GB/s | 41.5 GB/s |
| Double-precision matrix multiplication, NEON | 72 GFLOPS | 51.9 GFLOPS | 34.6 GFLOPS |
| Double-precision matrix multiplication, SME, depth 512 | 559 GFLOPS | 551 GFLOPS | 92.4 GFLOPS |

- The 6 cores of S and P share one SME unit, the 6 E cores have another; one thread is enough for SME, more do not help. 12 cores together reach 553 GFLOPS in double-precision matrix multiplication with NEON, about as much as the 591 of both SME units together.
- Two cores use up the memory bandwidth: one S core reads 99.8 GB/s, two read 146 GB/s, and all cores together only about 150 GB/s.
- Hand-written kernels whose speed is predicted from the measured parameters with an error of at most 10%:

| Data in | S | P | E |
|---|---|---|---|
| L1 | 29 / 32 | 29 / 32 | 30 / 32 |
| L2 | 20 / 23 | 15 / 23 | 18 / 23 |
| memory | 12 / 14 | 11 / 14 | 12 / 14 |
| all | 61 / 69 | 55 / 69 | 60 / 69 |

- 14 recommendations for people who write HPC code are in section 1.2 of `docs/results.md`; the open questions are in section 9.

## Machine

| | |
|---|---|
| Model | MacBook Pro 14-inch (`Mac18,1`), Apple M6, 16 GB of memory |
| System | macOS 27.0 (26A8425), 16 KB pages |
| Toolchain | Apple clang 14.0.3 (Command Line Tools only); Python 3.9 and GNU Make 3.81 of the system; LLVM 23.1.8 from Homebrew (SME tests and the second compilation of the kernels) |

| Tier | Symbol | cpu numbers | L1I / L1D | L2 | Highest clock measured |
|---|---|---|---|---|---|
| Super | S | 6–7 | 192 KB / 128 KB | 20 MB (shared with P) | 4.788 GHz |
| Performance | P | 8–11 | 128 KB / 64 KB | 20 MB (shared with S) | 4.512 GHz |
| Efficiency | E | 0–5 | 160 KB / 96 KB | 8 MB | 2.940 GHz |

The cache sizes come from `sysctl` and agree with the measured latency curves; every S core has another private level of about 1.5 MB in front of the shared L2. The cpu numbers come from the device tree, the clocks were measured by this framework (cycles divided by time on the core). macOS offers no thread pinning; `docs/framework.md` explains how a tier is chosen and checked.

## Directories

```
core/       infrastructure: choosing and checking the tier, timing, statistics, output, runner, generator for assembly tests
check/      self-check of the framework (make check): cases whose answer is known beforehand
incore/     tests of the in-core parameters
memory/     tests of the memory hierarchy
kernels/    HPC kernels
model/      predicts kernels from the parameters of incore and memory and compares with the measurement
analysis/   reads results, makes tables and figures
results/    raw results, one directory per run, append-only
docs/       plan, description of the framework, notes, references
```

## Usage

```sh
make                                  # generate and compile build/m6bench
make check                            # self-check of the framework
build/m6bench --list                  # list the declarations of all tests
core/run.py                           # run all tests on S, P and E, results go to results/
core/run.py --tiers S --filter 'incore.*' --tag trial
analysis/summarize.py                 # summarize the latest run
```

Root is not needed. The SME tests and the second compiled version of the kernels need LLVM from Homebrew (`/opt/homebrew/opt/llvm`); without it `make` leaves these tests out and builds the rest as usual.

## Status (2026-12-29)

Stages 0–4 of the plan and the energy measurements are finished: the framework, the tests, the kernels and the model are written and have passed independent review, the formal measurements are done, and the conclusions have been reviewed independently as well (see `docs/review-log.md`). PMU events, the last item of the plan, cannot be counted on this system (decision 2 in `docs/plan.md`).

`results/` holds the raw results of the second round of formal runs, listed in section 10 of `docs/results.md`. The first round and the check made while building the framework have been replaced and are not in the repository.

## Documents

- `docs/plan.md`: the stages, when each counts as finished, possible next steps, and decisions pending and made.
- `docs/results.md`: machine parameters, kernel measurements, prediction against measurement, and what all this means for HPC code.
- `docs/framework.md`: how the framework works, how to add tests, format of the result files.
- `docs/review-log.md`: the findings of every review and how they were resolved.
- `docs/notes/`: dated notes on experiments (observations, open questions).
- `docs/references/README.md`: index of the references.
- `CLAUDE.md`: rules for working in this project.
