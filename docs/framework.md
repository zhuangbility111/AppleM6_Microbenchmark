# The framework

This document describes how the measurement framework works, how to add a test, and what the result files contain.

All measured numbers in this document were obtained on 2026-12-29 on the machine under test (`Mac18,1`, macOS 27.0). They come from one-off probe programs written while the framework was being built (not kept in the project) and are uncorroborated. They only serve to explain why the framework is designed the way it is.

## 1. Overall flow

```
<group>/<area>.gen.py ──core/m6gen.py──▶ build/gen/<group>/<area>.s and .c ─┐
<group>/*.c, *.s (hand-written tests and setups) ───────────────────────────┼─▶ build/m6bench
core/*.c, core/*.s ─────────────────────────────────────────────────────────┘

core/run.py: make ▶ make check ▶ 5 invocations of m6bench per tier ▶ results/<run>/results.jsonl + env.json ▶ analysis/summarize.py
model/machine.py: several runs ▶ machine parameters (model/machine.json); model/predict.py: parameters + the real code of the kernels ▶ predictions, compared with the measurements
```

A test is just a **declaration** plus a kernel function. Everything else is the job of `core/`: which tier the thread is placed on, how it is timed, how many samples are taken, what makes a sample valid, and how the results are written. A test does no timing of its own.

## 2. The three core tiers and thread placement

**Names.** This project uses the names that macOS uses (`sysctl hw.perflevelN.name`): Super, Performance and Efficiency, written S, P and E. In the device tree, the `cluster-type` of the same three tiers is `P`, `M` and `E` respectively. Do not mix them up: the `P` of the device tree is our S. Which cpu number belongs to which tier is not hard-coded: `core/platform_darwin.c` reads it from the device tree at startup and checks it against the number of cores per tier given by `sysctl`.

**macOS has no core pinning.** On this machine, `thread_policy_set(THREAD_AFFINITY_POLICY)` returns "not supported". The only means available are the QoS class and busy-waiting threads that occupy the faster cores:

| Target tier | QoS of the measuring thread | Spinner threads (user-interactive) | Measured effect |
|---|---|---|---|
| S | user-interactive | none | on S almost all the time; about a tenth of the 1.5 ms runs visit another tier along the way |
| P | utility | 2, occupying S | about 97% of the runs are entirely on P |
| E, `background` mode (default) | background | none | always on E, but the clock of the cluster is low and varies (about 1–2.9 GHz), and runs are interrupted often |
| E, `fill` mode | utility | 6, occupying S and P | about two fifths of the runs are entirely on E; the clock is steady at its maximum of 2.935 GHz |

The basis for this: a single busy thread ends up on S under user-interactive, user-initiated, default and utility, and on E under background. No QoS class reaches P on its own. If the measuring thread were user-interactive like the spinner threads, the scheduler would rotate all of them over the S cores, and the measuring thread would spend only about three tenths of its time on P. The measuring thread therefore uses utility.

Placement is only a preference, not a guarantee. Every timed run has to be checked afterwards (see the next section).

## 3. Timing

All results are primarily **cycle counts** (cycles per operation, or operations per cycle), so that changes of the clock frequency do not affect them. There are two timing backends; neither needs root.

### 3.1 The `counters` backend (default)

For every thread, the macOS kernel accumulates instructions, cycles, user time, system time and energy, separately for each tier. Through the system call `thread_selfcounts` it gives unprivileged programs the counts of **the calling thread itself**. The framework uses kind 6 of this call: one group `{instructions, cycles, user time, system time, energy}` per performance level, in the same order as `hw.perflevelN`, with times in Mach time units (125/3 ns on this machine).

The call is exported by `libsystem_kernel`, but no public header declares it. Therefore:

- **Self-check at startup.** Every run first looks at the reference chain through the counters (`core/ref_arm64.s`: 8 dependent `add` instructions per iteration, plus `subs` and `b.ne`), under the same validity conditions as for actual samples. The counters must show 10 instructions per iteration and 1 cycle per `add`; otherwise they are not trusted and `m6bench` stops with an error. Only when the system provides no counters at all does `--backend auto` switch to `refchain`; `--backend counters` (the default of `core/run.py`) stops in that case too. The outcome of the self-check is written to `counters_selfcheck` in the result file.
- The behavior measured on this machine is authoritative. For the implementation in XNU, see the seventh section of `docs/references/README.md`.

**A sample** consists of: read the clock → read the counters → run the kernel once (about 1.5 ms) → read the counters → read the clock. There is a reason for keeping the clock on the outside: on S and P, reading the clock after a busy millisecond sometimes takes more than ten thousand cycles, which would be charged to the kernel if the clock were on the inside.

A sample is valid only if all three of the following conditions hold:

1. The increment of the cycle count on the other tiers is 0; that is, every cycle of the run was spent on the target tier.
2. System time (interrupts handled during the run and the like, not counting the reading of the counters themselves) is at most 1% of the time on cpu. A system call that stays in the OS kernel for only a few tens of nanoseconds (such as `getppid`) is booked as user time on S, and this condition does not see it; interrupts stay there for microseconds and are booked correctly. The kernels under test make no system calls, so this has no effect.
3. Time off cpu is at most 1% of the wall-clock time (preemption).

Cycles of a valid sample = increment of the cycle count on the target tier − cycles spent in the OS kernel (in proportion to the time spent there) − sampling cost. The sampling cost is the fixed overhead of reading the counters twice and making one call. It is measured at startup with a very short reference chain (about 600–700 cycles and 2056 instructions, independent of the length of the run). It is subtracted from the instruction count as well.

From this, the following quantities are derived and recorded:

| Quantity | How it is computed |
|---|---|
| `cycles_per_op` | the cycles above ÷ number of operations; given as median, minimum, quartiles and maximum over the valid samples |
| `ns_per_op` | the cycles above ÷ clock frequency ÷ number of operations, median |
| `freq_ghz` | increment of the cycle count ÷ time on cpu, median: the actual clock frequency of the core during the runs |
| `instr_per_iter` | increment of the instruction count ÷ number of iterations, minimum over the valid samples |
| `ref_cycles_per_add` | cycles per `add` of the reference chain, whose runs alternate with the samples; median |

**The reference chain beside the samples.** Other processes can slow down the thread under test without leaving any trace. With one process running alongside that keeps starting child processes (which is what a build does), everything on E becomes about 1% slower, with four of them about 3%, while all three conditions above are met. A short run of the reference chain therefore precedes every sample. If its median deviates from 1 cycle by more than 0.3%, the `status` of the result is `slowed` and the result cannot be used. The chain is used only to reject results, not to correct them, because different kernels are slowed down to different degrees.

**Check of the instruction count.** When the declaration states the number of instructions per iteration (all generated tests do, see section 4.3), the framework compares it with the smallest instruction increment among the samples. A difference of 100 instructions is allowed, plus 4 times the number of cycles that this sample spent in the OS kernel (instructions executed by interrupt handlers). If the two do not match, `status` is `mismatch`: the loop that was actually executed is not the one that was declared.

**Why it is not enough to look at the cpu number before and after a run.** In measurements on S, runs of 1.5 ms visited another tier along the way in 12%–14% of the cases, and at least two thirds of these runs were on an S core both at the start and at the end. When the runs are stretched to 10 ms, half of them are of this kind. Only cycle counts kept separately for each tier can weed them out.

**Accuracy.** The reference chain takes 1.0000 cycles/`add` on P and E and 1.0005–1.0006 on S, independent of the length of the run; the origin of this 0.06% on S is unknown. Single-threaded in-core tests are treated as having a systematic error of 0.1%.

### 3.2 The `refchain` backend (fallback)

This backend does not use the counters. The reference chain runs once before and once after every run of the kernel, and the time of the kernel is divided by the time per `add` of the reference chain. A sample is valid if all three runs start and end on a cpu of the target tier and the results of the two reference runs differ by at most 2%.

It has two weaknesses: a change of tier along the way goes unnoticed if the thread comes back (see above), and the backend takes it for granted that one `add` takes exactly one cycle.

It is kept for two reasons: it still works on systems without thread counters, and it serves as a cross-check of `counters` (`--backend refchain`).

### 3.3 Sampling parameters

| Parameter | Default | Meaning |
|---|---|---|
| `--run-ms` | 1.5 | target duration of one run, at least 0.2; the number of iterations is adjusted automatically. The longer the runs, the larger the share that changes tier along the way or is interrupted |
| `--samples` | 25 | number of valid samples to take for each test |
| `--max-spread` | 2% | how large the interquartile range of the samples, and the difference between invocations, may be (relative to the median). Tests whose data lies outside the caches fluctuate by a few percent by nature and use 5%; multi-threaded measurements always use 5%; the most that is allowed is 10%. The value is stored in the `run` record, and the summary table states it |
| limit on attempts | 40 × number of samples | measuring stops when it is exceeded |
| limit on rounds | 3 | if a round ends as `failed`, `short`, `slowed`, `mismatch` or `partial`, the test is measured again; the result of the last round counts. `unsteady` is not measured again: repeating until the samples happen to agree would amount to picking one of several possible values |

**Warm-up.** Before it is calibrated and timed, every test first runs for a while untimed. The duration depends on the memory allocated by its setup: 6 ms per MiB, at most 300 ms. There are two reasons:

- Data that fits into a cache has to be in that cache before the first sample. This is not the case when the setup has only just written it, or when the previous test used much larger arrays, and it often takes several passes until the cache holds on to the data. If measuring began at this point, the first few samples would show the speed of the memory, and the calibration would make the runs too short. Even in the `background` mode of E, which has the lowest clock frequency, 6 ms per MiB is enough for two passes in the slowest order (random, each access dependent on the one before).
- A kernel has to be measured in the state in which it settles. On S and P, write-only loops write to memory about twice as fast in the first 0.1–0.2 seconds as later on. After a warm-up of 0.3 seconds (50 MiB and more), what is measured is the sustained speed, with an occasional jump back to the fast state; smaller arrays get a shorter warm-up, which may end right in the transition. Both show up as `unsteady` or `varies`.

If the thread leaves its tier during the warm-up, the data follows it into caches elsewhere, and the time of the warm-up starts anew, up to a total of no more than 3 times its length. Later on, whenever a run is discarded because the thread left the tier, the kernel runs for up to another 10 ms (again at most 3 times that) to bring the data back. With multiple threads, the whole team runs together for the same length of time; the time does not start anew and the data is not brought back, because a round without the full team does not count anyway. Tests that are meant to produce cache misses (window tests of the `miss` kind) declare in their setup that they need no warm-up. The time actually spent is stored in `warm_ms`, and the rule in the `run` record; results measured under different rules cannot be combined.

**Order of the tests.** The result of a test can depend on the test before it (what that test left in the caches, what state the core is in). If every invocation ran the tests in the same order, this influence would be the same every time, and agreement between the invocations would prove nothing. Therefore only the first invocation sorts the tests by name, and every later invocation uses a shuffled order of its own (determined by the number of the invocation, so that it can be reproduced). Results that depend on the order then differ between invocations and are marked `varies` after combining.

Calibration of the number of iterations: it starts at 1 and doubles until a run takes no less than 0.1 ms, and is then scaled up to the target duration. Disturbances can only make a run on the target tier longer, so every step takes the shortest of several runs. The actual duration is stored in `run_ms` of the result. In the `background` mode of E the clock of the cluster changes, so that the duration can differ from the target by a factor of several; this does not affect results given in cycles.

The `status` of each test within one invocation, from most to least serious:

| `status` | Meaning | Can the number be used? |
|---|---|---|
| `failed` | fewer than 5 valid samples, or the setup failed | there is none |
| `short` | the actual duration is below 0.1 ms | no |
| `slowed` | the reference chain beside the samples is off by more than 0.3% | no |
| `mismatch` | the instruction count does not match the declaration | no |
| `partial` | fewer valid samples than requested | not as a conclusion |
| `unsteady` | the interquartile range exceeds `max_spread` | only to see the trend; it does not go into the parameter table |
| `ok` | none of the above | see below |

**Combining invocations.** Some tests are steady within every invocation but settle at another value in the next one (depending on which core of the tier the thread got, how the memory is laid out, and which state the scheduling inside the core fell into). A single invocation does not show this, so `core/run.py` makes 5 invocations per tier, and `analysis/results.py` combines them:

- The number is the median of the `ok` results. At least 3 invocations have to be `ok`, and the highest and the lowest may differ by no more than `max_spread`; only then is the combined status `ok`.
- If the invocations disagree, the status is `varies`. An `unsteady` invocation whose median or quartiles deviate from the combined value by more than the same limit also counts as disagreement, because it shows that the test has other values as well. If fewer than 3 invocations are `ok`, the status is `few`.
- Invocations that cannot be used because of `slowed`, `mismatch`, `short`, `partial` or `failed` are simply left out; these reasons have nothing to do with the value that was measured.
- Only a number that is `ok` after combining may be used as a conclusion. The summary table, the parameter table and the model also use others (`unsteady` or `varies`) but always flag them: with a mark in the summary table, as uncorroborated in the parameter table, and with `?` in the predictions. For a capacity that is read from a whole curve, the status of single points does not matter; what matters is whether the values read from the individual invocations agree. The highest rate in a family of tests is simply the largest of the combined values, without a further check. `analysis/summarize.py --all` lists the lowest and the highest value over the invocations, how many of the invocations were used, and which cpus they ran on.
- Results of the same test under different settings (backend, E mode, run duration, window, largest allowed spread, warm-up rule) cannot be combined; attempting it raises an error.

### 3.4 Only one measurement at a time

At startup, `m6bench` takes an exclusive lock on `/tmp/m6bench.lock` and holds it until the process ends. Another `m6bench` (including a copy elsewhere) waits for it to finish before it starts. Two measurements at the same time would compete for cores, for the shared L2 and for memory bandwidth, and the validity conditions of the samples do not reveal such interference. The lock covers only the measurement programs, not builds or any other load.

If a test has not finished after 900 seconds, `m6bench` reports its name and exits (exit status 4), so that a faulty kernel does not occupy the machine forever.

### 3.5 Multiple threads: `--threads`

`m6bench --tier S|P|E|A --threads 1,2,4` makes N threads run the same kernel at the same time, each on its own data, and reports how many operations the whole team completes per nanosecond (`core/team.c`). It uses time rather than cycles because the threads may be on tiers with different clocks.

In one sample, all threads run the same kernel in small chunks. The window opens only after every thread has finished its first chunk. Each thread then counts the whole chunks that it completes within the window, whose length is `--window-ms` (`m6bench` defaults to 10, `core/run.py` to 3). A thread that has finished counting keeps running until the last one has finished counting, too. Rate of the team = sum over all threads of (number of chunks ÷ the thread's own time). The window has to be several times as long as a chunk: when a kernel walks through 128 MiB per iteration and there are many threads, a single chunk takes around 10 ms, and if the window is too short, the threads count over different periods and the sum is biased.

- When the target is a single tier, placement is the same as for a single thread, and every thread has to spend at least 98% of its time on this tier.
- When the target is `A` (all cores), all threads are user-interactive; they fill S first, then P, and E last. Threads of equal priority rotate over the fast cores, so a thread is not required to stay on one tier; only the average number of threads running on each tier is recorded (`threads_on`).
- For every thread, from its first chunk to the end of the round, system time and time off cpu may each be at most 2%; otherwise the sample is discarded. This ensures that every chunk that is counted was run in the presence of the full team.
- E needs `--e-mode fill`; otherwise its clock varies.
- There is no check of the instruction count, and no reference chain beside the samples.

### 3.6 Energy: `--energy`

The thread counters include the energy of the core, without root, but it is updated only every few milliseconds, so that a sample of 1.5 ms cannot resolve it. With `--energy`, every test that is `ok` runs continuously for about another 200 ms, and the increment of the energy on the target tier is taken:

- `power_w` = energy ÷ time on the target tier;
- `energy_pj_per_op` = energy per cycle × cycles per operation. This way, interrupts and changes of tier along the way do not affect the result.

This is only the energy of the core itself, without the memory. The energy that the SME unit spends on outer products is included (control experiment 13, 2026-12-29); whether that of L2 is included is unknown. The numbers are therefore used only to compare different kernels on the same tier, and to compare the tiers when all data is in L1. E has to run in `fill` mode; otherwise the clock frequencies differ and the numbers are not comparable.

## 4. Tests

### 4.1 Declaration

Every test is a `struct m6_test` (`core/m6.h`):

| Field | Meaning |
|---|---|
| `name` | unique name, `<group>.<area>.<name>`, such as `incore.ldst.ldr_lat_rand` |
| `what` | one sentence: what is measured |
| `explains` | which behavior of which HPC kernel this number explains. Required for `incore.*` and `memory.*`; without it, the program refuses to start |
| `unit` | what one "operation" is: `add`, `load`, `instr`, `double`, ... |
| `metric` | the headline number: `cycles_per_op` (latency) or `ops_per_cycle` (rate) |
| `fn` | the kernel function: `uint64_t fn(uint64_t iters, void *a, void *b)` |
| `ops_per_iter` | how many measured operations one iteration contains |
| `instr_per_iter` | how many instructions one iteration executes, including the overhead of the loop itself; filled in automatically by the generator. For compiled kernels it is unknown, set to 0 and not checked |
| `param` | sweep parameter (number of chains, bytes, ...), 0 if unused; it is passed to the setup and stored with the result |
| `setup` | function that prepares `a` and `b`; null if not needed |
| `verify` | function that checks whether the result computed by one iteration is correct; null if there is no result to check. `m6bench --verify` and `make check` run it |
| `tiers` | tiers the test applies to; all by default |

### 4.2 Naming conventions

- The test `<group>.<area>.<name>` is always defined in `<group>/<area>.gen.py` (generated) or `<group>/<area>.c` (hand-written).
- The suffix of the name tells how the test measures:
  - `_lat`: one dependent chain, measures the latency; `metric` is `cycles_per_op`;
  - `_ind`: independent operations of the same kind, measures how many can be done per cycle (that is, the number of units); `metric` is `ops_per_cycle`;
  - `_ch_K`: K interleaved dependent chains, to see how kernels with several accumulators change with K;
  - `_fill_F`: one dependent chain with F unrelated operations between successive links;
  - `add_ofW_A`: A out of every W instructions are adds, the rest are `nop`;
  - `incore.mix.*`: the name lists the number of operations of each kind in a group;
  - `incore.window.<resource>_<method>_<N>`: N filler instructions between two long-latency operations.

### 4.3 Writing assembly tests with the generator

Assembly kernels have a fixed shape, which is generated by `core/m6gen.py`:

```
    <init>              runs once; x0 = number of iterations (at least 1), x1 = a, x2 = b
1:  <body>              the measured operations
    subs x0, x0, #1
    b.ne 1b
    <fini>              runs once
    ret
```

How to write one (excerpt from `incore/ldst.gen.py`):

```python
from m6gen import Emitter

e = Emitter(__file__)          # takes the name prefix incore.ldst from the file path

e.kernel(
    "ldr_lat_rand",
    what="load-to-use latency: one chain of dependent 64-bit loads around a random ring of 509 pointers in L1",
    explains="cost per hop of dependent loads: the idx[i] -> x[idx[i]] path of SpMV and gather loops, "
             "and any pointer chasing",
    unit="load", metric="cycles_per_op", ops=8, param=509,
    body=["ldr x1, [x1]"] * 8,
    setup="incore_setup_pointer_ring",     # a C function in incore/setup.c
)

e.write()
```

Rules:

- Registers that can be used freely: `x1`–`x17`, `x19`–`x28` and all vector registers. The framework calls a kernel through `m6_call` (`core/call_arm64.s`), which saves and restores them for the caller.
- `x0` is the iteration counter and must not appear in the loop body. `sp`, `x18`, `x29` and `x30` must not be used anywhere.
- A kernel with `streaming=True` runs entirely in streaming mode, with ZA available (SME). Such kernels go into `sme*.gen.py`, which the build assembles with a compiler that supports SME2 (Homebrew's LLVM; without it, these tests are skipped).
- The label `1` is taken by the loop. Local labels of your own in `init`/`body`/`fini` use 2–9 and stand on a line of their own; in the loop body, each is defined only once.
- One instruction per line; no assembler directives and no function calls. This lets the generator count the instructions per iteration (loop body plus 2) and write the number into the declaration; at run time it is checked against the counters. If the loop body contains branches, the number cannot be counted and has to be given with `instr=`.
- The innermost loop always starts on a 64-byte boundary (ahead of label `1`, the generator pads with `nop`). Without this alignment, the speed of the same short loop varies by more than a tenth, depending on where it happens to lie.
- If the loop body contains inner loops, use `loops=[(times per iteration, instructions), ...]` instead of `instr=`. The generator computes the instruction count from it and writes the pieces of code, together with the description in `data=`, to `build/gen/<group>/<area>.json`, from which `model/predict.py` reads the real instruction sequence of the kernel.
- `ops` counts only the measured operations. The loop's own `subs` and `b.ne` are not among them, so the loop body has to be long enough for these two instructions to be negligible. Alternatively, count them in and say so in a comment, as `incore.pipe.nop` does.

### 4.4 Hand-written C tests

A test can also be written directly in C, as the compiled versions of the kernels are (`kernels/compiled.c`). The form is the same as that of the generated code:

```c
#include "m6.h"

static uint64_t kernel(uint64_t iters, void *a, void *b) { /* run the loop iters times */ }
static int setup(const struct m6_test *t, struct m6_args *args) { /* prepare a and b with m6_scratch_alloc() */ }

static const struct m6_test tests[] = {
    {.name = "kernels.dot.example", .what = "...", .unit = "double", .metric = "ops_per_cycle",
     .fn = kernel, .ops_per_iter = 2048, .setup = setup},
};

static void add_tests(void) {
    for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) m6_add_test(&tests[i]);
}
M6_REGISTER(add_tests);
```

Put the file into `incore/`, `memory/` or `kernels/`, and `make` compiles it in automatically.

### 4.5 Setup and memory

- All memory used by a test is allocated with `m6_scratch_alloc(bytes)`: it is aligned to 16 KB, zeroed, and released by the framework when the current test is finished. If a test, together with all its threads, needs more than a third of the physical memory, `m6bench` exits at once, so that it does not end up measuring paging.
- If the data is so large that every access misses and a warm-up is pointless, call `m6_skip_warm_up()` in the setup.
- Existing setups: `m6_setup_small_buffer` (`a` = 4 KB of initialized memory, `core/registry.c`) and `incore_setup_pointer_ring` (`a` = a ring of `param` pointers linked in random order, `incore/setup.c`).
- A setup must be deterministic (fixed seed): two runs have to walk through exactly the same data.

## 5. Running

```sh
make                         # generate and compile
make check                   # self-check of the framework, once on each of the three tiers, about 20 seconds
build/m6bench --list         # list the declarations of all tests (JSON, one per line)
build/m6bench --tier P --filter 'incore.ldst.*'      # run one tier directly, results go to standard output
core/run.py [--tiers SPE] [--filter GLOB] [--repeats N] [--samples N] [--run-ms MS] [--max-spread X]
            [--backend auto|counters|refchain] [--e-mode background|fill]
            [--threads 1,2,4 [--window-ms MS]]                # multiple threads; --tiers may include A
            [--energy]                                        # also measure the energy per operation
            [--tag TAG] [--results-dir DIR]
analysis/summarize.py [--all] [RUN_DIR ...]           # summarizes the latest run under results/ by default
model/machine.py RUN_DIR ...                          # table of machine parameters, writes model/machine.json
model/predict.py RUN_DIR ...                          # predicts the hand-written kernels from the parameters and compares with the measurements
```

`core/run.py` is the entry point for formal runs of the tests: it first runs `make`, then calls `m6bench` 5 times on each tier (`--repeats`), all tiers in turn, writes the information about the environment and the results into the same directory, and finally prints the summary table. On battery power or in low-power mode it prints a warning.

A run that is written to `results/` is a formal run. For such a run, `core/run.py` requires that the code is committed and has no changes (except in `docs/` and `results/`), compiles it again from scratch, and requires that `make check` passes first; if either requirement is not met, it does not run. For trial runs and debugging, use `--results-dir` to write the results outside the project; these two restrictions then do not apply.

Exit status of `m6bench`: 0 all tests are `ok` or `unsteady`; 1 some test has another status; 2 an error in the usage or during startup; 3 the machine does not have the requested tier; 4 a test did not finish.

**The self-check of the framework, `make check`** (`check/`), checks things whose answer is known beforehand:

- The statistics functions; what the generator refuses, how many instructions it counts and what it writes; the marks of the summary script; whether the kernels that compute a result give the same result as plain C.
- On every tier: the reference chain and kernels of known cost give the cycle counts they should, through both backends; the duration of a run meets the target; runs that are too short are not accepted; data that fits into L2 is warm from the first sample on; a declared instruction count that is off by one is noticed; kernels that sleep, that spend most of their time in the OS kernel, or that visit another tier along the way get no valid samples; results on E are not accepted while a process running alongside keeps starting child processes.

## 6. Result files

Every call of `core/run.py` creates a directory `results/<local date-time>_<model>[_<tag>]/` that contains:

**`results.jsonl`**, one JSON object per line. Every invocation of `m6bench` first writes one `run` record and then one `result` record per test, in the order in which the tests ran; `invocation` is the number of the invocation.

`run` record:

| Field | Meaning |
|---|---|
| `schema` | version of the format, currently 2 (1: no `invocation`, no reference chain and no sampling cost, and `status` is only `ok`/`partial`/`failed`) |
| `run_id`, `invocation` | name of the run directory; number of this invocation |
| `started_utc` | time at which this tier was started |
| `chip`, `model`, `os_version`, `os_build` | machine and operating system |
| `tier`, `tier_name` | target tier |
| `tier_cpus` | the cpu numbers of each tier |
| `qos`, `spinners`, `e_mode` | how the thread is placed (see section 2) |
| `warmup_cpus` | how often the thread was seen on each cpu during a warm-up of 400 ms |
| `backend` | `counters` or `refchain` |
| `mode` | `single` or `team` (multiple threads, see 3.5) |
| `counters_selfcheck` | `cycles_per_add` and `instr_per_iter` as seen by the self-check of the counters, and the sampling cost `sampling_cycles` and `sampling_instructions`; `null` if the counters cannot be used |
| `samples`, `run_ms` | sampling parameters |
| `max_system_share`, `max_offcpu_share`, `max_slowdown`, `max_spread` | validity thresholds, see 3.1 and 3.3 |
| `warm_ms_per_mib`, `warm_ms_max` | the warm-up rule, see 3.3 |
| `window_ms`, `max_away_share` | with multiple threads: the counting window, and the share of time that may be spent away from the target tier |
| `ref_tolerance` | threshold of the `refchain` backend |

`result` record:

| Field | Meaning |
|---|---|
| `test`, `what`, `explains`, `unit`, `metric`, `ops_per_iter`, `param` | copy of the test declaration |
| `instr_declared` | declared number of instructions per iteration, `null` if not declared |
| `tier`, `backend`, `run_id`, `invocation`, `schema` | as above |
| `status` | see 3.3 |
| `rounds` | how many rounds were measured; the numbers are those of the last round |
| `iters` | number of iterations per run |
| `samples`, `attempts` | number of valid samples, total number of runs |
| `rejected_tier` | number of runs rejected because they were not entirely on the target tier |
| `rejected_disturbed` | number of runs rejected because they were disturbed (`counters`: system time or time off cpu above the limit; `refchain`: the reference runs before and after do not agree) |
| `cycles_per_op` | `{median, min, q1, q3, max}`; `null` if there are no valid samples |
| `ops_per_cycle` | reciprocal of the median |
| `ns_per_op`, `freq_ghz` | see 3.1 |
| `warm_ms` | how long the kernel actually ran before it was timed for the first time, see 3.3; runs without this field did not do this kind of warm-up |
| `run_ms` | time on cpu of the valid samples, median |
| `instr_per_iter`, `system_share`, `offcpu_share` | only with the `counters` backend, otherwise `null`; the last two are medians over the valid samples |
| `ref_cycles_per_add` | see 3.1 |
| `power_w`, `energy_pj_per_op`, `energy_ghz` | see 3.6; `energy_ghz` is the average clock frequency during the run that measures the energy, and the energy per cycle rises with it. `null` if not measured |
| `cpus` | the cpus on which the valid samples started, and how often |
| `raw_cycles_per_op` | the value of every valid sample, in the order in which they were taken |

`team` record (multiple threads): a copy of the declaration, `tier` (`A` means all cores), `threads`, `threads_on` (average number of threads running on each tier), `status`, `iters` (number of iterations per chunk), `samples`, `attempts`, `rejected_tier`, `rejected_disturbed`, `warm_ms`, `ops_per_ns` (statistics of the rate of the whole team), `freq_ghz` (average clock frequency on each tier), `raw_ops_per_ns`.

**`env.json`**: chip, model, versions of the operating system and its kernel, memory and page size, cache sizes of each tier, power source and low-power mode, thermal state, load at the start, compiler and Python versions, git commit id and whether files that can affect the numbers have uncommitted changes, number of invocations per tier, options passed to `m6bench`, and the tier and exit status of every invocation.

Rules for the result files:

- Host names, user names, serial numbers and absolute paths are not recorded.
- Run directories are append-only: existing ones are not changed, and running again creates a new one.
- Whenever the meaning of a field changes, increase `M6_SCHEMA` in `core/core.h` by one and update this section.

## 7. Steps for adding a test

1. Make sure it is in scope: for tests in `incore` and `memory`, you must be able to write down `explains`.
2. Generated tests go into `<group>/<area>.gen.py`, hand-written ones into `<group>/<area>.c`. If data has to be prepared, add a setup function to the `setup.c` of that group.
3. Run `make && build/m6bench --list` and make sure that the declaration is right.
4. Make a trial run first: `core/run.py --filter '<name>' --tag trial --results-dir <directory outside the project>`. `status` should be `ok`; if the numbers are not what you expect, examine the test itself first.
5. Once the code has passed code review and is committed, make one formal run into `results/`.

## 8. Current limitations

- PMU events such as cache misses and branch mispredictions are not supported: macOS 27 refuses all of them, even to root (control experiment 23).
- Metrics in units of time (`ns_per_op`, and GB/s in the future) depend on the clock frequency. On E the clock varies in `background` mode, so such metrics have to be measured in `fill` mode.
- The number of iterations is tuned by wall-clock time. A kernel whose single iteration alone takes far longer than 1.5 ms runs with 1 iteration, and the share of runs that change tier along the way rises accordingly.
