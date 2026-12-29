# Project plan

Updated: 2026-12-29. The goal and scope of the project are in `README.md` in the root directory.

Before each stage begins, the tests it will add are listed in the conversation, and work starts only after the list has been confirmed; at the end of each stage, the "Status" in this file is updated.

Work on the tests proceeds in batches. The steps for every batch (following "Review and corroboration" in `CLAUDE.md`): confirm the list of tests → write the tests and do trial runs → code review → formal run → corroboration → conclusion review → enter the results in the parameter table and `docs/notes/`.

## Overview of the stages

| Stage | Content | Status |
|---|---|---|
| 0 | Framework: placement and checking, timing, generator, runner, result format | Finished (2026-12-29), code review passed |
| 1 | In-core parameters (`incore/`), including the SME unit | Finished (2026-12-29), results in sections 2, 3 and 5 of `docs/results.md` |
| 2 | Parameters of the memory hierarchy (`memory/`), including the extension of the framework for measurements with several threads | Finished (2026-12-29), sections 4 and 6 |
| 3 | HPC kernels (`kernels/`) | Finished (2026-12-29), section 7; of the 207 results of hand-written kernels, 31 do not agree between invocations, most of them in L2 and in memory; they are marked |
| 4 | Model and validation (`model/`) | Finished (2026-12-29), section 7; the few kernels in L1 that are still off by more than 10% are explained or listed as open questions |
| 5 | Extensions: PMU events, energy | Energy finished; PMU events cannot be counted on this system, see decision 2 |

Changes (all on 2026-12-29):

- As discussed, SME was brought forward from stage 5 to stage 1 (1e) and stage 3 (SME version of GEMM).
- Stage 1 now names the instructions to be measured, and "unit assignment" was added.
- After the review rules had been set, stage 0 got closing items, and the completion criteria of stage 1 were brought in line with the corroboration rules.
- The user authorized working through all stages of the plan in one go, without confirming the list of tests for every batch; this does not cover sudo and `git push`.
- There were two rounds of formal runs. The conclusion review of the first round (commit `d314938`) found several places where the tests did not measure what they were meant to. After warm-up and a shuffled order had been added to the framework and a number of tests had been changed, everything was measured again (commit `ef2064a`); `docs/results.md` uses only the second round.

The tests of stages 1–3 may be interleaved (for example, triad can be added as soon as the load/store units have been measured), but validating the model (stage 4) has to wait until the parameters and kernels concerned have formal results. The "check at the level of a kernel" that the corroboration rules require relies on this interleaving: as soon as a batch of parameters has been measured, kernels that use them, with data in L1, are added.

## Stage 0: framework

Done (2026-12-29):

- Placement policies for the three tiers, and a check of every sample based on the thread counters.
- Two timing backends: `counters` (default) and `refchain` (fallback).
- Generator for assembly tests, uniform test declarations, runner, records of results and environment, summary script.
- The whole process works from end to end: the results of three tests on the three tiers agree with the pilot phase. This run (`20261229-020536_mac18-1_framework-check`) is older than the review rules; it is not a formal result and is not in the repository.

Closing items (done, 2026-12-29):

- Self-check of the framework, `make check`, described in section 5 of `docs/framework.md`; `core/run.py` runs it automatically before a formal run.
- Every step of the calibration takes the shortest of several runs, so that a single disturbance no longer throws it off.
- First code review and re-review, see `docs/review-log.md`. After the review the framework gained: a reference chain beside the tests, a check of the instruction count, 5 invocations per tier that are then combined, a lock that reserves the whole machine, measurements with several threads, and energy measurements.

## Stage 1: in-core parameters

Every item starts with a statement of which behavior of which kernel it explains. The list is preliminary and is confirmed before work on each batch starts.

The main part of stage 1 is the **latency** of instructions (one dependent chain, `_lat`) and the **instructions per cycle** (instructions of the same kind that do not depend on each other, `_ind`), measured on each of the three tiers; the number of execution units of every kind follows from these. The instructions to be measured are the forms that HPC kernels use, not a complete table of the whole instruction set:

| Section | Kind | Instructions | What is measured |
|---|---|---|---|
| 1a | Integer | `add`/`sub`, logic, shifts, `add` with a shift (index scaling), `mul`/`madd`, `csel`, `sxtw` | Latency, instructions per cycle |
| 1a | Branches | Compare and branch at the end of a loop | Instructions per cycle |
| 1b | Loads | `ldr` (64/128 bits), `ldp`, `ldrsw`, addressing with an index and scaling, post-index | Instructions per cycle, load-to-use latency |
| 1b | Stores | `str`, `stp` (64/128 bits) | Instructions per cycle, store-to-load forwarding latency |
| 1c | Scalar floating point | `fadd`/`fsub`, `fmul`, `fmadd`, `fdiv`, `fsqrt`, `fabs`/`fneg`, `fmax`/`fmin`, `fcmp`+`fcsel`, `scvtf`/`fcvtzs`, `fmov` | Latency, instructions per cycle |
| 1c | NEON | The vector forms of the above, `fmla`, `faddp` (last step of a reduction), `dup`, `tbl`/`zip`/`ext` (rearranging elements), compares and `bsl` | Latency, instructions per cycle |
| 1e | SME | See 1e | Latency, instructions per cycle |

Besides the individual instructions, the model needs three more things:

- **Unit assignment**: how many instructions per cycle two kinds reach in total when they are mixed, to tell whether they share execution units (for example floating-point add and multiply, or load and store). Without it, the "numbers for each kind alone" cannot be combined into the lower bound that throughput sets for the time of a loop.
- **Latency from every input of instructions with several inputs**: for `fmadd`/`fmla`, the chain through the addend and the chain through a factor are measured separately.
- **Accumulator sweep**: `fmla` in K chains, K from 1 to 22; this shows directly how many accumulators a reduction kernel needs.

Notes on the individual sections:

**1a Front end and integer**

- Pipeline width (already available).
- Number of integer ALUs: besides independent instructions, the "supply-limited" variants are used to tell "not enough units" from "the front end cannot keep up". The number on S is still an open question.
- Cost of short loops: how many taken branches can be executed per cycle sets the upper limit for kernels with a very short loop body (dot with few accumulators, SpMV with short rows).
- Integer multiplication, `sxtw` and `add` with a shift occur in index arithmetic (such as the 32-bit column indices of CSR); they are rarely the bottleneck of a floating-point kernel, so their priority is low.

**1b Load / store**

- Loads per cycle are already available for 128 bits, load-to-use latency for the basic form of addressing.
- Store-to-load forwarding latency: the loop-carried path of kernels with in-place updates (Gauss-Seidel, prefix sums).
- Effect of load value prediction on chains of dependent loads: the pilot phase observed it on S and P, but not on E. It distorts measurements of the "pointer chasing" kind and also affects kernels with indirect addressing.

**1c Floating point and NEON**

- Both scalars and 128-bit vectors are measured.
- Open questions: why the latencies of chains are not whole numbers; why the dot product with small K is faster than the latency of the chain allows.

**1d Out-of-order window**

- ROB capacity, number of physical integer and floating-point registers, scheduler capacity, capacity of the load/store queues.
- Method: insert N filler instructions between two operations with a long latency and find the N at which the two no longer overlap (the approach of jiegec and Henry Wong).
- Use: it decides how many cache misses a kernel with indirect accesses (SpMV, gather) can have in flight at the same time, that is, the memory-level parallelism.

**1e SME unit**

- Cost of entering and leaving streaming mode (`smstart`/`smstop`): decides whether SME pays off for kernels on small data.
- Latency and instructions per cycle of `fmopa`, the outer product with accumulation, for FP32 and FP64: the peak of GEMM-like kernels.
- Instructions per cycle and latency of `fmla`, load and store with 512-bit vectors in streaming mode: dot and axpy in streaming mode.
- Speed of reading and writing ZA: the cost for GEMM of writing the result block back to memory.
- How each of the three tiers behaves.
- Total throughput when several threads use SME at the same time (whether they share a unit): to be measured once the multithreading extension of stage 2 is finished.

Toolchain: clang 14 on this machine can assemble the common SME1 instructions (verified on 2026-12-29: switching streaming mode, load / `fmla` / store in streaming mode, `fmopa` for FP32 and FP64, reading and writing ZA; all it needs is `.arch armv9-a+sme+sme-f64` in the assembly file), so all of the items above can be done now. It cannot assemble instructions specific to SME2 (multi-vector forms and so on), see decision 1.

Completion criteria:

- One parameter table per tier. Every parameter in it comes from a test that has passed code review, has the `status` `ok` and agrees in at least two independent runs; it is also corroborated (two independent ways of measuring agree, or one way plus a check at the level of a kernel). Parameters without corroboration are marked "uncorroborated".
- Every batch of results has been through a conclusion review before it is written up as conclusions.
- Disagreements with published data (the qualitative description by Geekerwan, the M4 data of jiegec) are explained or explicitly listed as open questions.
- Each of the open questions in `docs/notes/2026-12-29-pilot.md` has an answer or a plan for what comes next.

## Stage 2: parameters of the memory hierarchy

**Extension of the framework (to be done first)**

- Measurements with several threads: N threads run the same kernel at the same time; the tier is checked for every thread, and the tier each thread is on is recorded. Bandwidth saturation and mixed S+P+E scaling both depend on this.
- Quantities in units of time (GB/s). On E these need `fill` mode to guarantee the clock.

**Tests**

- Load-to-use latency of every cache level: random pointer rings, their size swept from within L1 to memory.
- Bandwidth of every level: read only, write only, copy, triad, the array size swept from within L1 to memory; one thread, measured on every tier.
- Hardware prefetching: stride, number of streams, behavior across 16 KB page boundaries.
- Write allocation: how ordinary stores, `dc zva` and non-temporal stores differ, that is, how many bytes triad really moves.
- TLB: reach of the first-level and second-level TLB with 16 KB pages, and the cost of a miss.
- Bandwidth saturation with several threads: from 1 to 12 threads, observing the total bandwidth as S, P and E join in turn.

Completion criteria: for every tier one table "latency and bandwidth of every cache level", and one curve "bandwidth against number of threads"; differences from the data points published by Macworld, QuantEcon and Bergach are explained.

## Stage 3: HPC kernels

Candidates:

- Reductions: sum, dot.
- Streaming: axpy, and copy/scale/add/triad of STREAM.
- Stencils: two-dimensional five-point and three-dimensional seven-point Jacobi.
- SpMV: CSR, one matrix with short rows and one with long rows.
- GEMM on small matrices: data within L1 and L2; one NEON version and one SME version.

Every kernel has at least two implementations: a hand-written one (assembly or NEON intrinsics, so that the instruction sequence is known) and one generated by the compiler (`clang -O3`, with the compiler version and options recorded). One thread is measured first, on every tier and with data sizes that cover L1, L2 and memory; several threads are measured once the extension of stage 2 is finished.

Completion criteria: every kernel has a result that is `ok` on every tier and for every data size, and the `instr_per_iter` of the hand-written versions matches the source code.

## Stage 4: model and validation

- Machine file: one parameter file per tier, generated from the formal results of stages 1 and 2 (width, number of units of every kind, latencies, loads/stores per cycle, latency and bandwidth of every cache level).
- In-core prediction: cycles per iteration = max(lower bound from the throughput of every kind of unit, latency of the loop-carried path, lower bound of the front end from the width).
- Memory part: following the idea of the ECM model, the time to transfer the data between the cache levels is added.
- Comparison: predicted against measured value, for every kernel, every tier and every data size.

Completion criteria: for kernels with data in L1 the prediction error is within 10%; for each one that exceeds this, the reason is given or it is listed as an open question. Optional product: OSACA machine models of the three tiers.

## Stage 5: extensions

| Item | Use | Prerequisites |
|---|---|---|
| PMU events (cache misses, branch mispredictions and so on) | Explain deviations between model and measurement; verify the inferences about prefetching and the TLB | Uses the private kpc interface, needs root; macOS 27 refuses all events (decision 2) |
| Energy | GFLOPS/W | The thread counters have an energy field that needs no root, but it is updated at coarse intervals; whether it is reliable over long intervals has to be verified first |

## Possible next steps

None of these affects the existing conclusions. Those that change tests have to pass code review first and then need a short additional formal run:

- Replace the store filler in `incore/window.gen.py` with stores that do not merge (what is measured on E now is the number with two merged into one, see control experiment 19).
- Add more strides to `memory.latency.stride_*`, such as 12, 24 and 48 (control experiment 20).
- Measure the NEON dot in memory with several threads as well, as a comparison for the streaming-mode dot.
- Disassemble the compiled versions of the kernels and feed them to the model, as a test on code that played no part in its design.
- Matrix multiplication with SME on one thread and NEON on the others, to see whether the two add up. At present the framework can only run the same kernel on all threads and has to be extended first.

## Decisions, pending and made

1. ~~How to assemble instructions specific to SME2.~~ Decided (2026-12-29): LLVM 23.1.8 was installed through Homebrew and is used only for `sme*.gen.py` and the second compilation of the kernels; the clang that comes with the system is left as it is.
2. ~~Whether sudo may be used to run the PMU backend.~~ Tried on 2026-12-29 with the user's consent: macOS 27 hands the counters to root but refuses every event, so that cache misses and mispredictions stay inferred from times (control experiment 23). Lowering the security settings of the system for this is not an option. Not tried: the CPU counters of Instruments, which need a full Xcode.
3. ~~Language of the documents.~~ Decided (2026-12-29): all documents are in English, like the code, the comments and the result fields.
4. **Whether third-party PDFs go into git.** They do not now; they are only listed in `docs/references/README.md`.
5. ~~Commits.~~ Decided (2026-12-29): commit locally after a code review has passed, without pushing; formal runs happen only on a committed, clean working tree. The first push to GitHub was made with the user's consent (2026-12-29); every later push still needs consent first.
6. **Whether to do a trial with planted errors.** Plant a few errors in a copy of the project on purpose, hand it to a reviewer that has not been told, and see how many of them it finds, to estimate how far "the review found no problems" can be trusted. Optional; the cost is one more agent run.

## Risks and countermeasures

| Risk | Countermeasure |
|---|---|
| `thread_selfcounts` has no public header, so its behavior may change with a system upgrade | Self-check in every run; if it does not pass, nothing is run, and `--backend refchain` can be used instead; the results record which backend was used and the system version |
| Other load on the machine disturbs the measurements, most noticeably on E | Disturbed runs are rejected sample by sample; `env.json` records the load; unnecessary programs are closed before formal measurements |
| A system upgrade changes the scheduling, and the placement policies stop working | The tier is checked with the counters for every sample; when placement fails, there are too few valid samples, but wrong data does not get mixed in |
| There is only one machine | The conclusions are limited to this one `Mac18,1` and this system version; the results carry the model and the system version |
