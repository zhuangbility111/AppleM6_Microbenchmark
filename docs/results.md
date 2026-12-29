# Results: parameters, HPC kernels and model of the Apple M6

Machine: `Mac18,1`, Apple M6, 16 GB, macOS 27.0 (26A8425). Measured on 2026-12-29 with the code of commit `ef2064a` (the raw results record `085d266`, its id before the history was tidied up; `results/README.md` lists both). A script fills in the numbers from the raw results in `results/` (section 10 lists the runs). The exceptions are statements marked "control experiment N": they come from section N of `docs/notes/2026-12-29-control-experiments.md`, small experiments made to answer one question, and are not formal results. There were two rounds of formal measurements; this document uses only the second. The code and the conclusions were reviewed by independent agents that had no part in writing them; "reviewer" below means one of these. Their findings and how each was resolved are in `docs/review-log.md`.

How to read the numbers:

- S, P and E are the three tiers of cores (Super, Performance, Efficiency). While the data are in the caches, numbers in cycles do not depend on the clock. In memory they do; look at ns and GB/s there. The memory, SME and kernel tests run the E tier at 2.94 GHz: spinner threads occupy all other cores and push the measuring thread onto an E core (`fill` mode).
- Every test is invoked 5 times on every tier; the number is the median over the invocations.
- `~`: the invocations, or the samples within one, are further apart than the limit (2% in the core, 5% for memory and threads), so that the number shows only the trend. It is the median of the invocations whose status is ok, which is not always the most frequent state. Columns in cycles are judged by the cycles, columns in ns, GB/s and GFLOPS by the time.
- Nobody used the computer during the formal measurements. Control experiment 22 shows how much other running programs matter: results in cycles from within the core hardly change, memory bandwidth comes out clearly too low.
- **Uncorroborated**: there is only one way to measure it, or two ways disagree, or one of them has a `~`. The parameter table marks this for every entry.
- What was measured and what is inferred are kept apart; data of others are quoted with their source.

## 1. Summary

### 1.1 The three tiers at a glance

| | S | P | E |
|---|---|---|---|
| Pipeline width (instructions/cycle) | 10 | 7 | 6 |
| 128-bit floating-point units; NEON double-precision peak | 4; 16 flop/cycle | 3; 12 | 3; 12 |
| 128-bit loads / stores / both per cycle | 3 / 2 / 4 | 2 / 2 / 3 | 2 / 1 / 2 |
| Double-precision outer product `fmopa` (128 flop each) | 1/cycle | 1/cycle, unit shared with S | 0.25/cycle |
| Entries of the reorder buffer, up to 7 instructions each (inferred) | 475 | 217 | 150 |
| Ordinary instructions in flight (lower bound) | 1,176 | 648 | 344 |
| Memory accesses that overlap | 31.5 | 27.3 | 23.2 |
| L1D | 128 KB, 3 cycles | 64 KB, 3 cycles | 96 KB, 3 cycles |
| L2 | about 1.5 MB private to each core, 12.1 cycles; 20 MB shared with P, about 27 cycles | 20 MB shared with S, about 27 cycles | 8 MB shared by 6 cores, about 16 cycles |
| One more level behind L2 (inferred: the system-level cache) | ring of 32 MB: about 23 ns | about 30 ns | ring of 12 MB: about 26 ns |
| Memory latency (256 MB in random order, TLB misses included) | 85.8 ns | 91 ns | 91.1 ns |
| One core reading memory (512 MB, NEON) | 98.5 GB/s | 94.1 GB/s | 41.5 GB/s |
| Clock | one core 4.58 or 4.79 GHz | one core 4.51 GHz | 2.94 GHz |
| With all 12 cores at work; with SME | 4.48; 4.42 | 4.48; 4.42 | 2.94; 2.94 |

The latencies of the caches and of memory and the number of overlapping accesses were measured in one way only or vary, so that they count as "uncorroborated" by the rules of this project; see the table in section 2.

### 1.2 What this means for HPC code

Everything is for one thread unless stated otherwise; the numbers come from the formal runs.

**The matrix unit (SME)**

1. **Use SME outer products for matrix multiplication, and make the blocks deep.** A double-precision micro-kernel on one S core reaches 522 GFLOPS at a depth of 128 and 559 GFLOPS at a depth of 512; NEON reaches 72 GFLOPS. Every change to another block of the result has a fixed cost, about 50 cycles in double and about 110 in single precision, and only depth spreads it out. Do not let two neighboring columns of the result be an exact multiple of 8 KB apart: with one more cache line (128 bytes) between them, a depth of 128 is 16% faster in double and 23% faster in single precision (control experiment 3).
2. **One thread is enough for SME.** The 6 cores of S and P share one unit: one S thread reaches 517 GFLOPS, two reach 522, all six cores together 502. The 6 E cores have another unit, about a sixth as fast; on E, 3 threads with NEON (104 GFLOPS) already exceed it (section 6).
3. **When the whole chip is free, NEON is about as fast for double-precision matrix multiplication.** 12 cores with NEON reach 553 GFLOPS; one S thread with SME (depth 512) reaches 559 GFLOPS, both units together 591 GFLOPS (depth 128). The advantage of SME is that it occupies only one or two cores and needs only about 0.16 times the energy per flop of NEON (S tier, section 7).
4. **For vector kernels, it depends on where the data are.** With data in L2, SME pays off well: the unit reads L2 directly at about 250 bytes per cycle, and a dot product reaches 136 against 15.8 GFLOPS (SME against NEON), a triad 60.7 against 11.5. With data in memory the bandwidth is the limit, and only pure reading and pure writing still gain: dot 18.3 against 15.4 GFLOPS, a fill with `stnt1d` 148 against 68.4 GB/s. For copy and triad in memory, stay with NEON on S and P, which is fast and steady: ordinary stores in streaming mode are 20% to 40% slower, and `stnt1d` is sometimes fast and sometimes slow. A triad on E is the opposite, 5.18 with SME against 4.34 GFLOPS. Do not use `stnt1d` for data in L2: on S and P a fill is 40% slower and a copy half to two thirds slower. The arithmetic has to go through ZA in groups of vectors: on the 512-bit vector registers alone the rate is only 0.25 operations per cycle.
5. **Do not enter and leave streaming mode for tiny pieces of work.** After a pause of more than about 400 cycles the unit has to wake up again, and one visit then costs about 725 cycles on P and about 612 on E instead of about 160; on S it is 2,100–3,500 while the other S core is idle (after pauses of 500 to 10,000 cycles) and about 710–810 while it is busy (control experiment 21). From these costs one can estimate how long a dot product of cached data has to be before SME pays: about 600 / 350 / 320 elements on S / P / E right after the last use, and about 3,000–8,000 / 1,800 / 1,700 after a pause (the final reduction is not included, and this was not measured directly).

**How to write loops**

6. **Give reductions enough accumulators.** `sum` and `dot` reach their maximum with 8 vector accumulators; beyond that the loads are the limit. Loops with more arithmetic need 16 on S and about 12 on P and E to keep the floating-point units busy (table in section 2). Both compilers (clang 14 and 23) use only 4 for `sum` and `dot`; with data in L1 their `sum` reaches only about 0.47 (S), 0.78 (P) and 0.81 (E) of the hand-written version with 16.
7. **Unroll loops with a very short body; on S and P this helps even with the same number of accumulators.** A pass of a loop takes at least 1 cycle, and the number of taken branches in flight at the end of the loop is limited too (S 114, P 58, E 54). SpMV with 64 nonzeros per row and a single sum processes 0.668 / 0.509 / 0.49 nonzeros per cycle (S / P / E) with one nonzero per pass, 0.915 / 0.583 / 0.487 with two, and 0.97 / 0.646 / 0.646 with four and 4 partial sums. The compiled version (clang 23, two partial sums, pair loads for indices and values) reaches 1.42 / 0.952 / 0.82.
8. **Loops that only write (fills, initialization) get half the memory bandwidth; on S and P they should not advance by more than 128 bytes per pass.** Sustained writes to memory run at about 68.4 GB/s on both S and P; only the first 0.1–0.2 seconds reach twice that (control experiment 1). Advancing by 256 bytes per pass is slower still: 34.9 GB/s on S and 28.6 on P. Loops that read and write do not start fast and slow down, but a copy that advances by 256 bytes per pass is also more than 20% slower.
9. **Neighboring loads should not be a multiple of 256 bytes apart, and on P not a multiple of 128 bytes either.** Loads with exactly this distance run at only 1 per cycle (normally 3 on S, 2 on P and E), for example when one field is read from an array of structures. Two grid rows that are a power of two of bytes apart collide as well, but out-of-order execution hides most of it: reading 4 rows side by side drops from 3 to 2.73 loads per cycle on S, and from 2 to 1.81 on P and 1.92 on E. Another 64 bytes per row nearly restore the rate (2.99 / 1.98 / 2).

**Memory**

10. **Two cores use up the memory bandwidth.** One S core reads 99.8 GB/s, two read 146 GB/s, and all cores together only about 150 GB/s. In memory a triad is at its limit with one thread, a copy with two, a 2D stencil with two or three, a 3D stencil with about four; SpMV still gains a little from all cores, because its limit is how many misses can overlap.
11. **For streaming loops on one thread, blocking for L2 is almost useless.** Except for `sum`, the NEON streaming kernels are at most 10% faster with data in L2 than in memory, and some are slower: with two read streams, one S core gets nearly as much from memory (125 GB/s) as from L2 (136 GB/s). It pays only with several threads, because the bandwidth of L2 grows with the number of cores and that of memory does not. 4 threads (2 on S, 2 on P) read 435 GB/s in a dot product from L2; memory has only about 150 in total.
12. **Walking down a column gains nothing from prefetching.** With one number per cache line, memory (128 MB) takes 17.4–23.8 / 12.5–18.5 / 12.1–14.9 cycles per cache line (S / P / E, strides of 5 cache lines and more), about the same as completely random accesses to 256 MB (13 / 15.1 / 11.5); on S it takes even longer. Sequential reading that uses the whole cache line takes only about 6 / 6 / 9 cycles each. Interchanging loops or blocking is worth it wherever possible.
13. **Accesses that touch many pages are limited by the TLB, the sooner the further apart the pages are.** The first-level TLB covers 160 adjacent pages on S, 128 on P and 192 on E (2–3 MB). With pages 1 MiB apart, only 4–6 of them come without a penalty, and beyond 32–48 pages every access costs 20–40 cycles more; with pages 16 MiB apart, 4–6 is all there is. Stencils over many planes of a large grid and column access to large matrices are of this kind.

**Energy**

14. **For the same computation, the core energy on E is 0.15–0.23 times that on S, and on P 0.6–0.9 times** (section 7). This is what the cores count for themselves, without memory and the rest of the chip, and no other instrument has checked the absolute values.

### 1.3 The model

How many of the hand-written kernels the model predicts from the parameters above with an error of at most 10%:

| Data in | S | P | E |
|---|---|---|---|
| L1 | 29 / 32 | 29 / 32 | 30 / 32 |
| L2 | 20 / 23 | 15 / 23 | 18 / 23 |
| memory | 12 / 14 | 11 / 14 | 12 / 14 |
| all | 61 / 69 | 55 / 69 | 60 / 69 |

No coefficient of the model was fitted to a kernel. Section 7 discusses the larger errors one by one.

## 2. In-core parameters

| Parameter | S | P | E | Corroborated on |
|---|---|---|---|---|
| Pipeline width (instructions/cycle) | 10 / 10 | 7 / 7 | 6 / 6 | S P E |
| Passes of a short loop per cycle | 1 / 1 | 1 / 1 | 1 / 1 | S P E |
| Cost of a misprediction (cycles) | 13.3 | 14.4~ | 13.5~ | uncorroborated |
| Integer adds (per cycle) | 7.09 / 7.16~ | 3.99 / 3.99 | 3.99 / 3.99 | P E |
| 128-bit loads (per cycle) | 3 / 3 | 2 / 2 | 2 / 2 | S P E |
| 128-bit stores (per cycle) | 2 / 2 | 2 / 2 | 1 / 1 | S P E |
| `ldp q` (per cycle) | 1.5 / 1.49 | 1 / 1 | 1 / 0.988 | S P E |
| `stp q` (per cycle) | 1 / 0.998 | 1 / 0.967 | 1 / 1 | S P E |
| Loads and stores together (per cycle) | 4 / 4~ | 3 / 3 | 2 / 2 | P E |
| Vector floating-point operations (per cycle) | 4 / 4 | 3 / 3 | 3 / 3 | S P E |
| Vector divisions (per cycle) | 1 / 1 | 1 / 1 | 0.5 / 0.5 | S P E |
| Load → address (cycles) | 3 / 3 | 3 / 3 | 3 / 3 | S P E |
| Load → scaled index (cycles) | 4 / 4 | 4 / 4 | 4 / 4 | S P E |
| Chain of floating-point adds (cycles) | 2.1 / 2.1 | 2.63~ / 2.62 | 2.54~ / 2.5 | S |
| Chain of floating-point multiplies (cycles) | 3 / 3 | 3 / 3 | 3.53~ / 3.58~ | S P |
| Chain of FMAs through the accumulator (cycles) | 3.09 / 3.07 | 3.68 / 3.63~ | 3.58 / 3.55 | S E |
| Entries of the reorder buffer (inferred; up to 7 instructions each) | 475 / 475 | 217 / 218 | 150 / 150 | S P E |
| Instructions in flight, best mixture (lower bound) | 1,176 / 1,192 | 648 / 664 | 344 / 356~ | S P |
| Integer results in flight | 404 / 412 | 214 / 218 | 182 / 186 | S P E |
| Vector results in flight | 436 / 452 | 332 / 340 | 192 / 206 | S P E |
| Loads in flight behind an unfinished load (on S and P limited by the reorder buffer) | 480 / 484 | 220 / 220 | 62 / 62~ | S P |
| Stores in flight (for E see the remark below) | 138 / 138 | 102 / 102 | 110 / 114~ | S P |
| Results of compares in flight | 174 / 166 | 174 / 168 | 70 / 76 | S P E |
| Branches in flight that are not taken | 194 / 190 | 122 / 122 | 79 / 73 | S P E |
| Taken branches in flight | 114 / 114 | 58 / 58 | 54 / 54 | S P E |
| Integer operations waiting for an operand | 206 / 200 | 114 / 110 | 67 / 67 | S P E |
| Floating-point operations waiting for an operand (effective number for chains of FMAs / adds behind a miss) | 202 / 268 | 111~ / 122 | 59.7 / 60~ | uncorroborated |
| Loads waiting for their address | 67 / 67 | 49 / 49 | 23 / 25 | S P E |
| Random load, 512 KB (cycles) | 12.1 | 27 | 16 | uncorroborated |
| Random load, 4 MB (cycles) | 29.3 | 30.2~ | 17.5~ | uncorroborated |
| Random load, 64 MB (cycles; the two numbers of E are at different clocks and cannot corroborate each other) | 384~ / 409~ | 393 / 399~ | 261 / 276~ | uncorroborated |
| Memory accesses that overlap | 31.5 | 27.3 | 23.2 | uncorroborated |

Two numbers in one cell come from two different ways of measuring. The ways are defined in `PARAMETERS` in `model/machine.py`.

**How the out-of-order resources (the rows "in flight" and "waiting") are measured:** two very long operations, each followed by N instructions of one kind (fillers). While N is small, both long operations run at the same time. Once N exceeds the capacity of some resource, the second one cannot enter the core any more, and at this N the total time suddenly doubles (the step). The two numbers in the table differ only in the long operation: a load whose address depends on a series of divisions (a late load), or a cache miss. If both agree, the long operation does not disturb the count; which resource the step belongs to is inferred from the filler. The row "Floating-point operations waiting for an operand" is an exception, see below. In these tests and in those of single instructions the E tier runs at a low clock (0.97 GHz most of the time), which does not affect numbers in cycles.

Remarks (inferences are marked as such, everything else was measured):

- **Width.** `subs` and the `b.ne` right after it take one place together, so that a loop of N instructions takes max(1, (N − 1) ÷ width) cycles per pass. `ldp` (floating-point registers), `stp q` and post-index `ldrsw` take two places, on S and P `madd` does too; on E every post-index load takes two.
- **Integer.** The 4 units of P and E are measured: every simple operation and every mixture stops at 4, although the pipeline has room for more. For S one can only say at least 8: shifts and logical operations with an immediate reach about 7.7 per cycle, register adds about 7.1, and no test stops at a whole number. Adds with an immediate cannot be used to count units: on P they exceed 4 (4.1–4.4, unsteady); the inference is that some of them do not occupy an integer unit. On P and E, multiplies and `csel` share units with the adds. An add with a shifted operand (index scaling) occupies a unit twice. Moves from integer to floating-point registers (`fmov`, `scvtf`) go through the load pipes and compete with loads.
- **The latencies of floating-point chains are not whole numbers.** The result of an `fadd` reaches other operations after 3 cycles, that of an `fmadd` after 4; the next operation of the same kind gets it one cycle earlier if it happens to land on the same unit. Which unit each link lands on depends on the instructions around it, so that the measured latency is an average of the two (inferred). There are two pieces of evidence. First, when the number of accumulators is a multiple of the number of units, P and E show several states, and the fastest corresponds exactly to the short latency (on E, 3 `fmla` accumulators reach 1.00 per cycle, a latency of 3). Second, when `fadd` and `fmax` take turns in one chain, where `fmax` itself takes 2 cycles, a pair takes exactly 5 / 5 / 5 cycles, and `fmadd` with `fmax` 6 / 6 / 6. **Do not compute the number of accumulators as "units × latency of a single chain"**: the result is too small, most of all on S; use the table below.
- **Reorder buffer.** Inferred: an entry holds up to 7 instructions, a load or a store begins a new entry, and a branch ends one (the last point rests on a single mixture). The evidence: two fillers, one with 7 instructions per entry and one with 8 instructions per two entries, give the same number of entries; an independent reviewer reproduced the entire curves with a simulation of their own that follows these rules, and found 478 / 220 / 152 entries (`docs/review-log.md`, 6th review). In the test of this model another filler, mixed with branches, fitted in a fifth more than expected, which is what showed that a branch does not take an entry of its own (control experiment 9). Ordinary code usually runs out of something else first; the "instructions in flight" of the table are the best of several mixtures and only a lower bound.
- **Loads in flight.** S and P run out of entries of the reorder buffer first (one load per entry), so that the measured 480 and 220 are the reorder buffer; of the load queue we know only that it is not smaller. E is different: behind an unfinished load only about 62 loads are in flight, and that is the queue; behind an unfinished division it is about 150, which again is the reorder buffer.
- **Stores in flight.** The 110 of E in the table are neighboring 8-byte stores, which are merged in pairs; with stores that are apart, or 16 bytes wide, it is only about 57, and that is the size of the queue. S and P do not merge them (control experiment 19).
- **Loads and stores together.** The 4 of S are the usual value, not a hard limit: single samples of `axpy` and `triad` reach 4.3.
- **Branches.** A pass of a loop takes at least 1 cycle because the loop counter itself is a dependent chain. Of taken branches as such, S processes 2 per cycle, P and E also 1. Far fewer taken branches than others can be in flight, and conditional and unconditional ones behave alike (control experiment 17). The branch at the end of a loop is taken every time, so that for a very short body it often decides how many passes can be open at once.
- **Floating-point operations waiting for an operand.** The first number is derived from chains of FMAs that follow each other, and is an effective number for this kind of code; the second comes from adds that wait for a cache miss. Both have side effects, so read them as a range: S about 190–270, P about 100–120, E about 35–65 (the lower end comes from a third way, adds that wait for the result of a division).
- **Mispredictions.** Assuming that half of the branches with a random direction are predicted wrongly gives about 13–15 cycles; another way gives 15–17 (control experiment 11). Take 13–17.

How the latency of floating-point chains changes with the instructions around them (F unrelated vector adds after every link, cycles):

| Operations in between F | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| S `fadd` | 2.1 | 2.22 | 2.39 | 2.37 | 2.55 | 2.73 |
| S `fmul` | 3 | 3 | 3 | 3 | 3 | 3 |
| S `fmadd` | 3.07 | 3.19 | 3.34 | 3.36 | 3.53 | 3.68 |
| P `fadd` | 2.62 | 2.48~ | 2.48 | 2.54 | 2.63 | 2~ |
| P `fmul` | 3 | 3 | 3 | 3 | 3 | 3 |
| P `fmadd` | 3.63~ | 3.26~ | 3.39 | 3.48 | 3.55 | 3.5 |
| E `fadd` | 2.5 | 2.29 | 2.4 | 2.65 | 2.77 | 2.13~ |
| E `fmul` | 3.58~ | 3.26 | 3.05 | 3.58 | 3.71 | 3.29 |
| E `fmadd` | 3.55 | 3.26 | 3.04 | 3.58 | 3.71 | 3.29 |

The figure shows one raw curve for the instructions in flight: N ordinary instructions (a mixture of integer adds, vector adds, compares and stores); the step is where they no longer fit. The smaller step before it, at half the capacity, is an artifact of the method. The table takes the best of three mixtures, so that its number is larger than the step in the figure:

![Out-of-order window](figures/window.svg)

### Number of accumulators

Operations per cycle as a function of the number of accumulators K:

| Accumulators K | 1 | 2 | 3 | 4 | 6 | 8 | 10 | 12 | 16 | 20 | 24 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S `fmla` | 0.323 | 0.63 | 0.92 | 1.18 | 1.66 | 2.07 | 2.41 | 2.87 | 4 | 4 | 3.9~ |
| S `fadd` | 0.478 | 0.92 | 1.3 | 1.67 | 2.2 | 2.62 | 3.17 | 3.67 | 4 | 4 |  |
| P `fmla` | 0.272 | 0.606 | 0.862~ | 1.15 | 1.67~ | 2.16 | 2.6 | 2.98~ | 2.93~ | 2.88~ | 2.89 |
| P `fadd` | 0.378~ | 0.871 | 1.21~ | 1.57 | 2.21~ | 2.75 | 3 | 2.99 | 3~ | 3 |  |
| E `fmla` | 0.279 | 0.659~ | 1~ | 1.19 | 1.77~ | 2.18 | 2.59 | 3 | 3 | 3 | 3 |
| E `fadd` | 0.386~ | 0.972~ | 1.33~ | 1.63 | 2.99~ | 2.83 | 3 | 3 | 3 | 3 |  |

### What the end of an inner loop costs

Rows of constant length (3 instructions per pass, 1 cycle each): how many cycles a row takes beyond N:

| Passes of the inner loop | 4 | 8 | 12 | 16 | 24 | 32 | 48 | 64 | 96 | 128 | 192 | 255 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S | 0.005~ | 0.0045 | 0.0049~ | 3~ | 5~ | 6 | 5~ | 5~ | 6~ | 4.9~ | 19 | 19 |
| P | 0.0051 | 0.0046 | 0.005 | 3.5~ | 6~ | 5~ | 5~ | 6~ | 22~ | 6 | 20 | 19 |
| E | 2 | 2~ | 2~ | 2.5~ | 4~ | 4~ | 4~ | 4 | 4 | 19 | 26 | 28 |

Rows of random length from 1 to 15, 8 on average, in a sequence that repeats after some number of rows: how many cycles a row takes beyond 8:

| Rows until the sequence of lengths repeats | 16 | 64 | 256 | 1,024 | 4,096 | 16,384 | 65,536 |
|---|---|---|---|---|---|---|---|
| S | 3.1~ | 2.9~ | 3.1~ | 3.1 | 3.1 | 3.4~ | 11~ |
| P | 3.6~ | 2.9 | 3.1~ | 3.1 | 3.3~ | 10~ | 16~ |
| E | 2.6~ | 2.9 | 3~ | 3~ | 3.6~ | 10~ | 15~ |

## 3. Instruction by instruction

Latency is the number of cycles per link of a dependent chain; the rate per cycle is measured with independent instructions of the same kind. In this section the E tier runs at a low clock (0.97 GHz most of the time), which does not affect numbers in cycles.

### Integer

| Instruction | latency S | P | E | per cycle S | P | E |
|---|---|---|---|---|---|---|
| `add` (register) | 1 | 1 | 1 | 7.09 | 3.99 | 3.99 |
| `add` (immediate) | 1 | 1 | 1 | 7.95 | 4.23~ | 3.99 |
| `add` (shifted by 3) | 2 | 2 | 2 | 3.52 | 2 | 2 |
| `add` (`sxtw #3`) | 2 | 2 | 2 | 3.52 | 2 | 2 |
| `eor` (register) | 1 | 1 | 1 | 6.98 | 3.99 | 3.99 |
| `eor` (immediate) | 1 | 1 | 1 | 7.67 | 3.99 | 3.99 |
| `lsl` (immediate) | 1 | 1 | 1 | 7.66 | 3.99 | 3.99 |
| `sxtw` | 1 | 1 | 1 | 7.66 | 3.99 | 3.99 |
| `subs` | 1 | 1 | 1 | 3.99 | 3.99 | 3.99 |
| `csel` / `csinc` | 1 | 1 | 1 | 3.8 | 1.99 | 3.97 |
| `mul` | 3 | 3 | 3 | 3 | 2 | 2 |
| `madd` (through a factor) | 4 | 4 | 3 | 2.76 | 1.67~ | 1 |
| `madd` (through the addend) | 1.02 | 1 | 1 |  |  |  |
| `mov` (register) |  |  |  | 9.98 | 6.99 | 5.99 |
| `mov` (immediate) |  |  |  | 9.94~ | 5.58~ | 5.99 |

### Floating point and NEON

| Instruction | latency S | P | E | per cycle S | P | E |
|---|---|---|---|---|---|---|
| `fadd` scalar | 2.1 | 2.62 | 2.5 | 4 | 3 | 3 |
| `fadd` vector | 2.1 | 2.63~ | 2.54~ | 4 | 3 | 3 |
| `fmul` scalar | 3 | 3 | 3.58~ | 4 | 3~ | 3 |
| `fmul` vector | 3 | 3 | 3.53~ | 4 | 3~ | 3 |
| `fmadd` (through the addend) | 3.07 | 3.63~ | 3.55 | 4 | 3 | 3 |
| `fmadd` (through a factor) | 3.06 | 3.67~ | 3.56~ |  |  |  |
| `fmla` vector (through a factor) | 3.07 | 3.64 | 3.54 |  |  |  |
| `fdiv` scalar | 9 | 9 | 10 | 1 | 1 | 1 |
| `fdiv` vector | 9 | 9 | 11 | 1 | 1 | 0.5 |
| `fsqrt` scalar (latency includes one `fmul`) | 15 | 15 | 17 | 0.5 | 0.5 | 0.5 |
| `fsqrt` vector (same) | 15 | 15 | 19 | 0.5 | 0.5 | 0.25 |
| `fabs` vector | 2 | 2 | 2 | 4 | 3 | 3 |
| `fneg` scalar | 2 | 2 | 2 | 4 | 3 | 3 |
| `fmax` vector | 2 | 2 | 2 | 4 | 3 | 3 |
| `faddp` vector | 3 | 3 | 3 | 4 | 3 | 3 |
| `faddp` scalar | 3 | 3 | 3 | 4 | 3 | 3 |
| `fcmp` (latency: with `fcsel`) | 4 | 4 | 4 | 2 | 2 | 2 |
| `fcmgt` (latency: with `bsl`) | 4 | 4 | 4 | 4 | 3 | 3 |
| `eor` vector | 2 | 2 | 2 | 4 | 3 | 3 |
| `dup` element | 2 | 2 | 2 | 4 | 3 | 3 |
| `ext` | 2 | 2 | 2 | 4 | 3 | 3 |
| `zip1` | 2 | 2 | 2 | 4 | 3 | 3 |
| `tbl` | 2 | 2 | 2 | 4 | 3 | 3 |
| `scvtf` / `fcvtzs` (latency: round trip) | 12 | 12 | 10 | 3 | 2 | 2 |
| `fcvtzs` |  |  |  | 1.97 | 2 | 2 |
| `fmov` round trip; `fmov d, x` | 10 | 10 | 8 | 3 | 2 | 2 |

### Loads and stores

| Instruction | latency S | P | E | per cycle S | P | E |
|---|---|---|---|---|---|---|
| load → address of the next load | 3 | 3 | 3 | 3 | 2 | 2 |
| load → scaled index (64-bit) | 4 | 4 | 4 |  |  |  |
| `ldrsw` → scaled index | 4 | 4 | 4 | 3 | 2 | 2 |
| load → `add` → address | 5.48 | 5.48 | 5 |  |  |  |
| `ldr d`; latency includes the `fmov` back to the address | 10 | 10 | 8 | 3 | 2 | 2 |
| `ldr q` |  |  |  | 3 | 2 | 2 |
| `ldr q` post-index |  |  |  | 3 | 2 | 2 |
| `ldp x` |  |  |  | 3 | 2 | 2 |
| `ldp d` |  |  |  | 3 | 2 | 2 |
| `ldp q` |  |  |  | 1.5 | 1 | 1 |
| `ldr q`, neighbors 64 B apart |  |  |  | 2.44 | 1.69~ | 2 |
| `ldr q`, 128 B apart |  |  |  | 1.77 | 1 | 2 |
| `ldr q`, 256 B apart |  |  |  | 1 | 1 | 1 |
| store → load, same address, 64-bit, with one `add`; `str x` | 5.77 | 5.46 | 6.42~ | 2 | 2 | 1.88 |
| the same, `d`, with one `fadd`; `str d` | 9.65~ | 9.16 | 9.5~ | 2 | 2 | 1.88 |
| the same, `q`; `str q` | 9.65 | 9.16 | 9.27~ | 2 | 2 | 1 |
| `stp x` |  |  |  | 2 | 2 | 1 |
| `stp d` |  |  |  | 2 | 2 | 1 |
| `stp q` |  |  |  | 1 | 1 | 1 |

### Mixtures: which operations share a unit

Instructions per cycle in total; "2 × `ldr q` + `str q`" is a group of two loads and one store. If two kinds of operation have nothing to do with each other, the slower of the two decides how many cycles a group takes, and the total is the size of the group divided by that. A total clearly below this number means that they share a unit. For example, S does 4 `fmadd` and 2 `str q` per cycle, so that a 1:1 mixture can reach 4 at most; 4 is what was measured, so they do not share a unit. `fmadd` with `zip1` also stops at 4, and not at 8, so these do. The upper limit is the pipeline width:

| Instructions per group | S | P | E |
|---|---|---|---|
| `add` + `add` (shifted) | 4.64~ | 2.66 | 2.66 |
| `add` + `csel` | 7.18~ | 3.97 | 3.99 |
| `add` + `fmadd` | 8 | 6 | 5.16 |
| `add` + `fmov x, d` | 3.91 | 3.02 | 2.98 |
| `add` + `ldr q` | 5.93~ | 4 | 4 |
| `add` + `ldr x` | 6~ | 4~ | 4 |
| `add` + `mul` | 5.54 | 3.98 | 3.47 |
| `add` + `str q` | 4 | 3.81~ | 2 |
| 2 × `add` + `csel` | 7.14~ | 3.99 | 3.99 |
| 2 × `add` + `fmadd` | 9.98 | 5.98 | 5.98 |
| 2 × `add` + `ldr q` | 8.67~ | 5.98~ | 5.98 |
| 2 × `add` + `mul` | 6.97 | 3.92 | 3.85 |
| 3 × `add` + `mul` | 7.2 | 3.97 | 3.78 |
| `fadd` + `fmadd` | 4 | 3 | 3 |
| `fadd` + `fmul` | 4 | 3 | 3 |
| 11 × `fmadd` + `fdiv` | 3.85 | 2.73 | 2.68 |
| `fmadd` + `eor` vector | 4 | 3 | 3 |
| `fmadd` + `faddp` | 4 | 3 | 3 |
| `fmadd` + `fcmp` | 4 | 3 | 3 |
| `fmadd` + `fmov x, d` | 3.92 | 3 | 3 |
| `fmadd` + `ldr q` | 6 | 4 | 4 |
| `fmadd` + `scvtf` | 6 | 4 | 3.99 |
| `fmadd` + `str q` | 4 | 4 | 2 |
| `fmadd` + `zip1` | 4 | 3 | 3 |
| 2 × `fmadd` + `fcmp` | 4 | 3 | 3 |
| `fmul` + `fmadd` | 4 | 3 | 3 |
| `ldr q` + `scvtf` | 3 | 2 | 2 |
| `ldr q` + `str q` | 4~ | 3 | 2 |
| 2 × `ldr q` + `fmadd` | 4.5 | 3 | 3 |
| 2 × `ldr q` + `fmadd` + `str q` | 5.33 | 4 | 2.67 |
| 2 × `ldr q` + `str q` | 4 | 3 | 2 |
| 3 × `ldr q` + `str q` | 4 | 2.64 | 2 |
| `ldr x` + `ldr q` | 3 | 2 | 2 |
| `ldr x` + `str x` | 3.92~ | 3 | 2 |

## 4. Memory hierarchy

### Latency

Pointer rings in random order; every load waits for the one before. The numbers include TLB misses: rings above 2–3 MB exceed the first-level TLB, which adds up to about 5 cycles; without these, the L2 shared by S and P takes about 27 cycles. Rings of 64 MB and more exceed both levels, which adds up to about 23 / 38 / 24 cycles:

| Footprint | S cycles | P | E | S ns | P | E |
|---|---|---|---|---|---|---|
| 32 KB | 3 | 3 | 3 | 0.654 | 0.665 | 1.02 |
| 64 KB | 3 | 3.9~ | 3 | 0.627 | 0.865~ | 1.02 |
| 96 KB | 3 | 19.9~ | 3.02 | 0.627 | 4.41~ | 1.03 |
| 128 KB | 3.11 | 22.9~ | 14.1~ | 0.652 | 5.07~ | 4.78~ |
| 192 KB | 9.82 | 26.8 | 15.5~ | 2.06~ | 5.93 | 5.27~ |
| 512 KB | 12.1 | 27 | 16 | 2.54 | 5.99 | 5.43 |
| 1 MB | 12.5 | 27.2 | 16 | 2.63 | 6.04 | 5.45 |
| 1536 KB | 18.1~ | 27.3 | 16~ | 3.93~ | 6.04 | 5.45~ |
| 2 MB | 25.3~ | 27.2 | 16 | 5.28~ | 6.04 | 5.45 |
| 4 MB | 29.3 | 30.2~ | 17.5~ | 6.27~ | 6.7~ | 5.97~ |
| 8 MB | 31.4 | 33 | 24.4~ | 6.84~ | 7.31 | 8.29~ |
| 10 MB | 32 | 32.3 | 75.4~ | 6.7 | 7.16 | 25.6~ |
| 12 MB | 32.8 | 32.9 | 75.8~ | 6.86~ | 7.3 | 25.8~ |
| 16 MB | 32.6 | 35.8~ | 95.5~ | 6.8 | 7.93~ | 32.5~ |
| 20 MB | 33.7~ | 88.3~ | 140~ | 7.05~ | 19.6~ | 47.6~ |
| 24 MB | 78.6~ | 96.9~ | 171~ | 16.4~ | 21.5~ | 58.1~ |
| 32 MB | 111~ | 135~ | 252~ | 23.3~ | 29.8~ | 85.6~ |
| 48 MB | 296~ | 323~ | 259 | 61.9~ | 71.7~ | 88 |
| 64 MB | 384~ | 393 | 261 | 80.2~ | 87 | 88.9 |
| 128 MB | 404 | 406 | 266 | 84.4 | 89.9 | 90.4 |
| 256 MB | 411 | 411 | 268 | 85.8 | 91 | 91.1 |

![Latency](figures/latency.svg)

### TLB

One line in every page (16 KB):

| Pages | 128 | 160 | 192 | 256 | 512 | 1024 | 1536 | 2048 | 3072 | 4096 | 8192 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S, adjacent pages | 3 | 3 | 9 | 9~ | 9 | 9 | 9 | 9.33 | 18.6 | 35 | 35.1 |
| P, adjacent pages | 3 | 9 | 9 | 9 | 11~ | 12~ | 36.1 | 35.7 | 67.4~ | 64.8 | 67.1 |
| E, adjacent pages | 3 | 3 | 3 | 8.97 | 8.96 | 8.99 | 9.63 | 22.1~ | 40 | 40 | 40 |
| S, as many lines packed together | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3.01 | 11.5 | 12.2 | 12.5~ |
| P, as many lines packed together | 3 | 3 | 3 | 3 | 3 | 3.43 | 26.5 | 26.9~ | 26.7 | 27.1 | 26.7~ |
| E, as many lines packed together | 3 | 3 | 3 | 3 | 3 | 3 | 3.22~ | 14.7~ | 15.7 | 15.8 | 16 |

The further apart the pages are, the fewer of them come without a penalty:

| Pages 1 MiB apart | 4 | 5 | 6 | 7 | 8 | 16 | 32 | 40 | 48 | 64 | 128 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S | 3 | 3 | 9 | 9 | 9 | 9 | 9 | 9 | 9 | 24~ | 24 |
| P | 3 | 9 | 9 | 9 | 9 | 9 | 9 | 43.6~ | 43~ | 36.2~ | 40~ |
| E | 3 | 3 | 3 | 9 | 9 | 9 | 9 | 25~ | 25 | 25~ | 25~ |

| Pages | 2 | 3 | 4 | 5 | 6 | 8 | 12 | 16 | 24 | 32 |
|---|---|---|---|---|---|---|---|---|---|---|
| S, 4 MiB apart | 3 | 3 | 3 | 3 | 9~ | 9~ | 9 | 24 | 24 | 24~ |
| P, 4 MiB apart | 3 | 3 | 3 | 9 | 9 | 9 | 38~ | 39~ | 46~ | 39~ |
| E, 4 MiB apart | 3 | 3 | 3 | 3 | 3 | 9 | 24~ | 24 | 24~ | 24~ |
| S, 16 MiB apart | 3 | 3 | 3 | 3 | 9 | 24 | 24 | 24 | 24~ | 24~ |
| P, 16 MiB apart | 3 | 3 | 3 | 39~ | 38~ | 38~ | 39 | 39~ | 38~ | 39~ |
| E, 16 MiB apart | 3 | 3 | 3 | 3 | 3 | 24~ | 24~ | 24 | 24 | 24~ |

Inferred: the first level has 32 sets × 5 / 4 / 6 ways (S / P / E, 160 / 128 / 192 entries), the second 512 sets × 6 / 4 / 4 ways (3072 / 2048 / 2048 entries). A miss in the first level costs 6 cycles; a miss in both costs about 15 more on S and E, and 25–37 more on P. The 4 cores of the P tier are not quite the same: on cpu 8 / 9 / 10 / 11 the total is 39 / 46 / 34 / 38 cycles, and the bandwidth from L2 differs as well (about 24.3 / 24.0 / 26.2 / 25.2 bytes/cycle), in every invocation; yet the L2 latency measured directly differs by only 1 cycle. The reason is not known.

### Bandwidth

One core, data in L1 (32 KB):

|  | S bytes/cycle | P | E | S GB/s | P | E |
|---|---|---|---|---|---|---|
| read | 47.7 | 32 | 31.6 | 218 | 144 | 93 |
| write | 31.9 | 30.9 | 32 | 146 | 140 | 94.1 |
| update | 31.6 | 23.8 | 15.9 | 145 | 107 | 46.7 |
| copy | 63.8~ | 45.2 | 31.7 | 292~ | 204 | 93.1 |
| read, SME | 245 | 245 | 128 | 1,094 | 1,079 | 376 |
| write, SME | 64 | 64~ | 58.1~ | 286 | 282~ | 171~ |
| copy, SME | 128 | 128 | 70.6~ | 572 | 565 | 208~ |

"Update" (in place) counts every byte once, although it is read and written, so that the traffic is twice the number; "copy" counts the bytes read and the bytes written.

In L2 (4 MB; for S this is the shared level):

|  | S bytes/cycle | P | E | S GB/s | P | E |
|---|---|---|---|---|---|---|
| read | 28 | 24.1~ | 15.5 | 128~ | 109~ | 45.5 |
| write | 30.6 | 24.1~ | 16 | 141 | 109~ | 47.1 |
| update | 17.4 | 14.3 | 14.1 | 79.7 | 64.5 | 41.4 |
| copy | 30 | 29.5~ | 18.7 | 137 | 133~ | 54.8 |
| read, SME | 253 | 253 | 128 | 1,132 | 1,116 | 375 |
| write, SME | 64 | 64 | 28.8 | 286 | 282 | 84.6 |
| copy, SME | 128 | 128 | 23.4~ | 571 | 563 | 68.8~ |

In memory (512 MB):

|  | S bytes/cycle | P | E | S GB/s | P | E |
|---|---|---|---|---|---|---|
| read | 21.5~ | 20.9 | 14.1~ | 98.5~ | 94.1 | 41.5~ |
| write | 14.8 | 15.2 | 6.46 | 68.4 | 68.5 | 19 |
| update | 12.4~ | 12.4 | 10.8 | 57 | 55.9 | 31.6 |
| copy | 24.9~ | 25 | 15.7 | 114 | 113 | 46 |
| read, SME | 33.2 | 32.9 | 27.1 | 148 | 145 | 79.5 |
| write, SME | 15.5 | 15.5 | 22.5 | 69.5 | 68.6 | 66.2 |
| copy, SME | 20.1 | 20.3 | 10.8~ | 90.1 | 89.6 | 31.8~ |

![Bandwidth](figures/bandwidth.svg)

Ways to write a store loop (memory, 128 MB):

| Code (128 MB) | S GB/s | P | E |
|---|---|---|---|
| `stp`, advancing by 128 bytes per pass | 72.7~ | 71.8~ | 18.8 |
| the same, advancing by 256 bytes | 34.9 | 28.6 | 18.6 |
| starting 8 bytes after the beginning of a line | 69.9~ | 71 | 18.4 |
| `stnp` | 72.5~ | 72.6~ | 33.3 |
| `dc zva`, then write | 24.1 | 15.6 | 17.1~ |
| `dc zva` only | 140~ | 139~ | 68~ |
| read, advancing by 128 bytes | 102~ | 97.2 | 41.7 |
| read, advancing by 256 bytes | 104~ | 97 | 41.7 |
| copy, advancing by 128 bytes | 122~ | 118~ | 46.9 |
| copy, advancing by 256 bytes | 91.9~ | 91.9 | 46.9 |

**Loops that only write start fast and then run at half the speed.** On S and P the first 0.1–0.2 seconds reach about 137–147 GB/s (S) and 110–130 GB/s (P); after that the rate settles at about 70 GB/s and only now and then jumps back to the fast state (control experiment 1). E usually writes 19 GB/s and sometimes 37. The table shows the rate after a warm-up of 0.3 seconds, not the limit of the hardware.

- Inferred: in the fast state the core recognizes that whole lines will be written and does not read them first; in the slow state it reads each line before writing it, which doubles the traffic. In favor of this: with 2–6 threads on S and P, writing alone runs at exactly half the rate of reading alone.
- One thing does not fit: with E cores added (8 threads and more) the writes reach 106–114 GB/s. If every line were read first, the traffic would exceed the specified limit. So it is not excluded either that the memory side slows down.
- It does not matter whether the value written is zero (control experiment 1).
- Loops that read and write, such as copy and triad, do not show this and do not read the lines they write: S copies at 114 GB/s, and if the half that is written had to be read as well, the traffic would be 171 GB/s, more than the specification.
- The ordinary streaming-mode stores on S and P are inferred to read first as well; `stnt1d` does not (section 5).

Several read streams side by side:

| Read streams side by side | 1 | 2 | 3 | 4 | 6 | 8 | 10 | 12 | 14 |
|---|---|---|---|---|---|---|---|---|---|
| S, memory, GB/s | 102~ | 125 | 122 | 122 | 122 | 123 | 122 | 122 | 123 |
| P, memory, GB/s | 97.6 | 119 | 119 | 110~ | 116 | 92.2 | 101~ | 103 | 95.9~ |
| E, memory, GB/s | 41.8 | 45.5 | 45.8 | 44 | 45.8 | 45.8 | 45.8 | 45.8 | 45.7 |

Walking down a column (one number per cache line, independent of each other, 128 MB in memory), cycles per cache line. Strides of 128 and 512 cache lines are exact multiples of a page, so that all accesses have the same position within their page and compete for the same few cache sets:

| Stride (cache lines) | 1 | 5 | 9 | 33 | 129 | 513 | 128 | 512 |
|---|---|---|---|---|---|---|---|---|
| S | 15.1 | 20.4 | 21 | 20.7 | 17.4 | 18.3 | 22.3 | 23.8~ |
| P | 11.1 | 14.3 | 14.5 | 15.1 | 15.8~ | 12.5~ | 18.5 | 16.7 |
| E | 7.39 | 12.1 | 12.2~ | 12.2~ | 14.4~ | 12.4~ | 14.9 | 13.3 |

Dependent loads that walk through 64 MB with a constant stride, cycles per load. In random order it is 260–400, so anything faster shows that prefetching helps. From 8 cache lines on, S and P need only 20–60 cycles when the stride is a power of two, but 150–210 for the strides 12, 24 and 48 that control experiment 20 added; E is fast for all strides up to 48. Neighboring lines brought in by the previous pass are not the reason (same experiment):

| Stride (cache lines) | 1 | 2 | 3 | 4 | 6 | 8 | 16 | 32 | 64 | 128 | 256 | −1 | −2 | −8 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S | 31.1 | 51.8~ | 37.1~ | 98.4~ | 60.3 | 21.2 | 24.1 | 23.2 | 24.3 | 59.6 | 52.4 | 30.3 | 52.7~ | 20.8~ |
| P | 29.7~ | 52.4~ | 46.8~ | 93.8~ | 72~ | 20.2 | 27.4 | 32.8 | 35.4 | 35.4 | 47.9~ | 29.7~ | 51.5~ | 20 |
| E | 8.08 | 18.3~ | 47.7~ | 28.8~ | 27.5~ | 30.1~ | 27.7~ | 23.7 | 52.9~ | 86.1~ | 46 | 8.04 | 18.5 | 30.3~ |

### Misses in flight

| Cycles per random load | S | P | E |
|---|---|---|---|
| 1 MB | 1.78 | 1.94 | 2.42 |
| 1 MB, with two L1 loads beside it | 1.77 | 2.33 | 3.53 |
| 4 MB | 2.21 | 2.01 | 2.67 |
| 4 MB, with two L1 loads beside it | 2.21 | 2.54 | 3.76 |
| 16 MB | 3.17 | 2.25~ | 3.9~ |
| 16 MB, with two L1 loads beside it | 3.16 | 2.76~ | 5.58~ |
| 64 MB | 8.15 | 11.6~ | 9.32 |
| 64 MB, with two L1 loads beside it | 8.17 | 12.4~ | 15.8 |
| 64 MB, with two floating-point adds beside it | 8.18 | 12.1 | 9.51 |
| 256 MB | 13 | 15.1 | 11.5 |
| 256 MB, with two L1 loads beside it | 13 | 15.5 | 17.5 |
| 256 MB, with two floating-point adds beside it | 13 | 15.5 | 11.6 |

| K independent pointer chains, 256 MB, cycles per load | 1 | 2 | 4 | 8 | 12 | 16 | 20 | 24 |
|---|---|---|---|---|---|---|---|---|
| S | 410 | 206 | 104 | 55.2 | 38.1 | 27.7 | 22.4 | 19.1 |
| P | 411 | 207 | 105 | 54.7 | 37.1 | 28.3~ | 23.1 | 19.6 |
| E | 268 | 135 | 68.3 | 34.7 | 23.9 | 18.3 | 15.2 | 13 |

## 5. SME

| Operation | latency S | P | E | per cycle S | P | E |
|---|---|---|---|---|---|---|
| `fmopa` double (8×8) | 4 | 4 | 4 | 1 | 1 | 0.25 |
| `fmopa` single (16×16) | 4 | 4 | 4 | 1 | 1 | 0.25 |
| `fadd z` (512-bit) | 8 | 8 | 8 | 0.25 | 0.25 | 0.25 |
| `fmul z` | 8 | 8 | 8 | 0.25 | 0.25 | 0.25 |
| `fmla z`, 24 accumulators |  |  |  | 0.25 | 0.25 | 0.25 |
| `fmla za` (groups of 4 vectors), 8 groups |  |  |  | 0.5 | 0.5 | 0.5 |
| `ldr z` |  |  |  | 2 | 2 | 1~ |
| `ld1d` 2 vectors |  |  |  | 2 | 2 | 0.998 |
| `ld1d` 4 vectors |  |  |  | 1 | 1 | 0.499~ |
| `ldr za` |  |  |  | 1 | 1 | 1~ |
| `mova` vectors → ZA (groups of 4) |  |  |  | 1 | 1 | 0.5 |
| `mova` ZA → vectors (groups of 4) |  |  |  | 0.25 | 0.25 | 0.25 |

| One visit | S | P | E |
|---|---|---|---|
| `smstart` + `smstop`, nothing in between | 48 | 48 | 40 |
| enter, one `fmopa`, read the result back, leave; after a pause of 0 cycles | 161 | 154~ | 121 |
| enter, one `fmopa`, read the result back, leave; after a pause of 300 cycles | 173 | 167 | 220 |
| enter, one `fmopa`, read the result back, leave; after a pause of 500 cycles | 3,537 | 812 | 672~ |
| enter, one `fmopa`, read the result back, leave; after a pause of 1,000 cycles | 3,041 | 728 | 612~ |
| enter, one `fmopa`, read the result back, leave; after a pause of 3,000 cycles | 2,206~ | 732 | 612 |
| enter, one `fmopa`, read the result back, leave; after a pause of 10,000 cycles | 2,125~ | 725 | 612 |
| enter, one `fmopa`, read the result back, leave; after a pause of 100,000 cycles | 1,460 | 742 | 613 |
| enter, one `fmopa`, read the result back, leave; after a pause of 1,000,000 cycles | 730 | 750 | 620 |

Bandwidth in streaming mode, one core:

| Streaming mode, GB/s | S | P | E |
|---|---|---|---|
| read, 4 MB | 1,132 | 1,116 | 375 |
| write, `st1d`, 4 MB | 286 | 282 | 84.6 |
| write, `stnt1d`, 4 MB | 167~ | 167~ | 83.6~ |
| copy, `st1d`, 4 MB | 571 | 563 | 68.8~ |
| copy, `stnt1d`, 4 MB | 297~ | 197~ | 68.3 |
| read, 128 MB | 148~ | 146 | 79.9~ |
| write, `st1d`, 128 MB | 70.6~ | 71.1~ | 66.4~ |
| write, `stnt1d`, 128 MB | 153 | 154 | 83.7 |
| copy, `st1d`, 128 MB | 72.7~ | 72.3~ | 31.7~ |
| copy, `stnt1d`, 128 MB | 116~ | 114~ | 36.3~ |
| read, 512 MB | 148 | 145 | 79.5 |
| write, `st1d`, 512 MB | 69.5 | 68.6 | 66.2 |
| write, `stnt1d`, 512 MB | 148 | 148 | 83.6 |
| copy, `st1d`, 512 MB | 90.1 | 89.6 | 31.8~ |
| copy, `stnt1d`, 512 MB | 129~ | 126~ | 37.6~ |

- S and P show the same numbers because they use the same unit (section 6). E has its own: outer products are 4 times slower, but operations on 512-bit vectors and `fmla` on groups in ZA (two groups of vectors multiplied) are just as fast.
- The unit takes its data directly from L2 and bypasses L1 (inferred: from 32 KB to 8 MB the streaming loads of S and P run at the same speed, while NEON loses 20% to 50% as soon as the data leave L1). "Data in L1" therefore means nothing for SME.
- **Use `stnt1d` to fill memory.** On S and P it is more than twice as fast, inferred because ordinary streaming stores read the whole cache line first and non-temporal ones do not. On E it is about a quarter faster; there the ordinary stores are inferred not to read first, since the traffic would then be 132 GB/s, and the most ever seen on E is 99. Loops that read and write do not gain reliably: the same copy or triad can differ by a factor of two from one invocation to the next. With data in L2, `stnt1d` is much slower on S and P.
- **After a pause the unit has to wake up.** On S and P pauses of up to 300–400 cycles hardly matter; on E a pause of 300 already costs 100 more. For longer ones the table above gives the total cost of a visit: on P and E it is nearly constant. The numbers of S in the table were measured with the other S core idle. After pauses of 500 and 1,000 cycles, pause and cost add up to exactly 1 microsecond; after longer ones the cost slowly falls to 730 cycles (pause of 1 million cycles). While the other S core is busy it is only 710–810, the same as on P; inferred to be a matter of power management (control experiment 21). Waking the unit again and again also lowers the clock of the core itself, by about 10% on S and P and by 20% to 30% on E.

## 6. Several threads

Operations that the whole team completes per nanosecond; `byte/ns` is GB/s (`update` counts every byte once, the traffic is twice that), `flop/ns` is GFLOPS, one `fmopa` is 128 flop. "all" means that all 12 cores may be used; the threads fill S first, then P, then E.

| Test | Cores | Unit | 1 | 2 | 3 | 4 | 6 | 8 | 10 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|
| `memory.latency.random_1m` | S | load/ns | 0.381 | 0.739 |  |  |  |  |  |  |
| `kernels.gemm.neon_8x6_l1` | S | flop/ns | 71.3 | 142 |  |  |  |  |  |  |
| `kernels.gemm.neon_8x6_l1` | P | flop/ns | 51.8 | 104 | 155 | 207 |  |  |  |  |
| `kernels.gemm.neon_8x6_l1` | E | flop/ns | 34.5 | 69 | 104 | 138 | 207 |  |  |  |
| `kernels.gemm.neon_8x6_l1` | all | flop/ns | 71.4 | 142 | 193 | 244 | 346 | 416 | 485 | 553 |
| `kernels.smegemm.double_16x16_l1` | S | flop/ns | 517 | 522 |  |  |  |  |  |  |
| `kernels.smegemm.double_16x16_l1` | P | flop/ns | 513 | 518 | 501 | 501 |  |  |  |  |
| `kernels.smegemm.double_16x16_l1` | E | flop/ns | 87.5 | 88.5 | 85.4 | 82.2 | 82.2 |  |  |  |
| `kernels.smegemm.double_16x16_l1` | all | flop/ns | 518 | 523 | 503 | 503 | 502 | 591 | 585 | 585 |
| `kernels.smegemm.float_32x32_l1` | S | flop/ns | 1,864 | 1,914 |  |  |  |  |  |  |
| `kernels.smegemm.float_32x32_l1` | P | flop/ns | 1,850 | 1,938 | 1,842 | 1,838 |  |  |  |  |
| `kernels.smegemm.float_32x32_l1` | E | flop/ns | 321 | 334 | 319 | 309 | 309 |  |  |  |
| `kernels.smegemm.float_32x32_l1` | all | flop/ns | 1,868 | 1,916 | 1,848 | 1,863 | 1,853 | 2,186 | 2,172 | 2,180 |
| `incore.sme.fmopa_d_ch_8` | S | op/ns | 4.44 | 4.41 |  |  |  |  |  |  |
| `incore.sme.fmopa_d_ch_8` | P | op/ns | 4.4 | 4.41 | 4.32 | 4.32 |  |  |  |  |
| `incore.sme.fmopa_d_ch_8` | E | op/ns | 0.735 | 0.735 | 0.725 | 0.71 | 0.709 |  |  |  |
| `incore.sme.fmopa_d_ch_8` | all | op/ns | 4.44 | 4.41 | 4.33 | 4.33 | 4.33 | 5.06 | 5.03 | 5.03~ |
| `kernels.smevector.dot_l2` | S | element/ns | 67.5 | 66.1 |  |  |  |  |  |  |
| `kernels.smevector.dot_l2` | P | element/ns | 67.1 | 66.2 | 63.4~ | 36.4~ |  |  |  |  |
| `kernels.smevector.dot_l2` | E | element/ns | 23.4 | 5.05~ | 2.1~ |  |  |  |  |  |
| `kernels.smevector.dot_l2` | all | element/ns | 67.5 | 66.1 | 65.8 | 65.1~ | 10~ | 23.6~ | 12.3~ | 11.6~ |
| `kernels.vector.dot_16_l2` | S | element/ns | 7.77 | 15.8 |  |  |  |  |  |  |
| `kernels.vector.dot_16_l2` | P | element/ns | 5.73 | 12.2~ | 17.8 | 24.5 |  |  |  |  |
| `kernels.vector.dot_16_l2` | E | element/ns | 2.76 | 5.27~ | 5.03~ |  |  |  |  |  |
| `kernels.vector.dot_16_l2` | all | element/ns | 7.75 | 15.8~ | 20.8 | 27.2 | 21.7~ | 30.7~ | 29.6~ | 28.7~ |
| `memory.stream.copy_128m` | S | byte/ns | 121 | 137 |  |  |  |  |  |  |
| `memory.stream.copy_128m` | P | byte/ns | 118 | 137 | 135 | 132 |  |  |  |  |
| `memory.stream.copy_128m` | E | byte/ns | 46.6 | 58.2~ |  |  |  |  |  |  |
| `memory.stream.copy_128m` | all | byte/ns | 121 | 137 | 136 | 133 | 131 | 124 | 125~ | 130~ |
| `memory.stream.load_128m` | S | byte/ns | 99.8 | 146 |  |  |  |  |  |  |
| `memory.stream.load_128m` | P | byte/ns | 93.5 | 143 | 141 | 137 |  |  |  |  |
| `memory.stream.load_128m` | E | byte/ns | 41.6 | 67.1 | 70.5 |  |  |  |  |  |
| `memory.stream.load_128m` | all | byte/ns | 93.5~ | 142 | 143 | 139 | 135 | 148 | 149 | 153 |
| `memory.stream.store_128m` | S | byte/ns | 73.1~ | 72.6~ |  |  |  |  |  |  |
| `memory.stream.store_128m` | P | byte/ns | 75.3~ | 72.2~ | 70.4 | 67.8 |  |  |  |  |
| `memory.stream.store_128m` | E | byte/ns | 19~ | 27.6~ | 27.7~ |  |  |  |  |  |
| `memory.stream.store_128m` | all | byte/ns | 76.2~ | 72.7~ | 69.6~ | 68.7~ | 67.1 | 106 | 108 | 114~ |
| `memory.stream.store_shifted_128m` | S | byte/ns | 72.8~ | 70.7~ |  |  |  |  |  |  |
| `memory.stream.store_shifted_128m` | P | byte/ns | 74.6~ | 72.5 | 70.4 | 67.7~ |  |  |  |  |
| `memory.stream.store_shifted_128m` | E | byte/ns | 18.5~ | 27.6 | 27.7~ |  |  |  |  |  |
| `memory.stream.store_shifted_128m` | all | byte/ns | 74.5~ | 72.7 | 70.2~ | 68.8~ | 67.1 | 106 | 107~ | 113~ |
| `memory.stream.update_128m` | S | byte/ns | 61.4 | 67.8 |  |  |  |  |  |  |
| `memory.stream.update_128m` | P | byte/ns | 59.6 | 68.4 | 69.4 | 68.7 |  |  |  |  |
| `memory.stream.update_128m` | E | byte/ns | 31.6 | 48.3~ | 49.6 |  |  |  |  |  |
| `memory.stream.update_128m` | all | byte/ns | 61.3~ | 67.2 | 68.4 | 67.7 | 66.5 | 67.4 | 68.7 | 72.6~ |
| `kernels.smevector.dot_mem` | S | element/ns | 9.06 | 8.75~ |  |  |  |  |  |  |
| `kernels.smevector.dot_mem` | P | element/ns | 8.95 | 6.19~ | 8.55 | 8.45 |  |  |  |  |
| `kernels.smevector.dot_mem` | E | element/ns | 4.71~ | 4.51~ | 2.1~ |  |  |  |  |  |
| `kernels.smevector.dot_mem` | all | element/ns | 9.04 | 8.79~ | 8.66~ | 8.46~ | 8.29~ | 9.3 | 9.32 | 9.53~ |
| `kernels.smevector.triad_mem` | S | element/ns | 4.19 | 4.08~ |  |  |  |  |  |  |
| `kernels.smevector.triad_mem` | P | element/ns | 4.16 | 4.07~ | 4.04 | 4.01~ |  |  |  |  |
| `kernels.smevector.triad_mem` | E | element/ns | 2.59~ | 2.53~ | 1.98~ |  |  |  |  |  |
| `kernels.smevector.triad_mem` | all | element/ns | 4.18 | 4.05~ | 4.08 | 4.01~ | 3.94 | 4.34 | 4.31 | 4.42 |
| `kernels.smevector.triad_nt_mem` | S | element/ns | 5.07~ | 5.5~ |  |  |  |  |  |  |
| `kernels.smevector.triad_nt_mem` | P | element/ns | 4.29~ | 3.37~ | 5.43 | 5.38 |  |  |  |  |
| `kernels.smevector.triad_nt_mem` | E | element/ns | 1.6~ | 1.4~ | 1.43~ |  |  |  |  |  |
| `kernels.smevector.triad_nt_mem` | all | element/ns | 4.37~ | 5.49~ | 5.43 | 5.34 | 5.12~ | 5.77 | 5.75 | 5.93 |
| `kernels.spmv.rows_random_mem` | S | nonzero/ns | 0.503 | 0.689 |  |  |  |  |  |  |
| `kernels.spmv.rows_random_mem` | P | nonzero/ns | 0.357 | 0.568 | 0.698 | 0.783~ |  |  |  |  |
| `kernels.spmv.rows_random_mem` | E | nonzero/ns | 0.17 | 0.294 | 0.388~ |  |  |  |  |  |
| `kernels.spmv.rows_random_mem` | all | nonzero/ns | 0.49~ | 0.681 | 0.795 | 0.821 | 0.817 | 0.936 | 0.98 | 1.01~ |
| `kernels.stencil.jacobi2d_mem` | S | point/ns | 5.74~ | 8.59 |  |  |  |  |  |  |
| `kernels.stencil.jacobi2d_mem` | P | point/ns | 4.16~ | 6.9~ | 8.61~ | 8.2 |  |  |  |  |
| `kernels.stencil.jacobi2d_mem` | E | point/ns | 2 | 3.48 | 3.52 |  |  |  |  |  |
| `kernels.stencil.jacobi2d_mem` | all | point/ns | 5.37~ | 8.42~ | 8.7 | 8.41 | 8.1 | 7.72 | 7.84 | 8.05~ |
| `kernels.stencil.jacobi3d_mem` | S | point/ns | 3.21~ | 6.18~ |  |  |  |  |  |  |
| `kernels.stencil.jacobi3d_mem` | P | point/ns | 2.08 | 4.01 | 5.92~ | 7.26~ |  |  |  |  |
| `kernels.stencil.jacobi3d_mem` | E | point/ns | 1.01~ | 1.83~ |  |  |  |  |  |  |
| `kernels.stencil.jacobi3d_mem` | all | point/ns | 3.01~ | 5.5~ | 7.07~ | 7.64 | 6.96~ | 7 | 7~ | 7.72~ |
| `kernels.vector.triad_mem` | S | element/ns | 5.33 | 5.48 |  |  |  |  |  |  |
| `kernels.vector.triad_mem` | P | element/ns | 5.24 | 5.35 | 5.3 | 5.29 |  |  |  |  |
| `kernels.vector.triad_mem` | E | element/ns | 2.16~ | 2.53 |  |  |  |  |  |  |
| `kernels.vector.triad_mem` | all | element/ns | 5.1~ | 5.47 | 5.41 | 5.37 | 5.24 | 5.23 | 5.39~ | 5.45~ |

![Memory read bandwidth against the number of threads](figures/scaling-memory.svg)

![Double-precision outer products against the number of threads](figures/scaling-sme.svg)

- Every thread has its own data: 128 MB per thread for `_128m`, 66 MB (2D stencil) to about 200 MB for `_mem`, all much larger than the caches. The dot products in L2 use 4 MB per thread: 6 threads on S and P (24 MB) and 3 threads on E (12 MB) no longer fit into their L2, and the rate drops. The streaming-mode dot product drops earlier, with 4 threads on P and 2 on E, although the data still fit and the NEON version does not drop; the reason is not known.
- **SME**: with 1 to 6 threads on S and P the total rate of plain outer products stays the same (within 3%), so the 6 cores share one unit; only when there are enough threads to reach the E cores does the share of E come on top. In the micro-kernel a second thread adds 5% at most.
- **GEMM with NEON** scales linearly with the number of cores; every core has its own floating-point units.
- **S and P share one L2 of 20 MB.** The NEON dot product on 2 S and 2 P cores (16 MB) comes close to the sum of both; on 2 S and 4 P cores (24 MB) it drops. With an L2 each, it would have to keep growing.
- **Clock.** When S and P work together their clocks are exactly the same and fall slightly with the number of threads: 4.53 GHz for 2 S threads, 4.51 for 3 threads, 4.48 for 6 and more; 4.42 with SME. With many cores S therefore has no advantage in frequency. Some kernels lower the clock further: in the "all" rows, the 3D stencil runs at only 3.7–4.1 GHz, the 2D stencil at 3.9–4.4, the NEON dot product in L2 at 4.3–4.4 from 3 threads on. How they change with the number of threads is partly due to this.
- **The private L2 of S**: two S threads, each on its own ring of 1 MiB, make 1.94 times the accesses of one, so that every core has its own 1.5 MB.
- **Memory bandwidth**: the specified limit is 153.6 GB/s (16 GB model, see section 8). 8 to 12 threads read 148–153 GB/s, close to the limit. The rate of a team is the sum of the average rates of its threads, each over its own time, which comes out a few percent too high for many threads (about 2% for reads with 12 threads, 3%–5% for copies and updates, according to a reviewer's simulation); single samples reach 165 GB/s, above the specification. So one cannot say that 100% of the specification is reached. The 148 GB/s that a single thread reaches with SME reads and non-temporal writes are free of this error and corroborate "about 150".
- The rows that only write memory (`store`, `store_shifted`) show the rate after it has settled, see section 4. Of those that still have a `~`, some jumped back to the fast state on the way, and in others the invocations differ by slightly more than 5%; with 10 and 12 threads the samples scatter, or there were not enough valid ones.
- With few threads, dot and triad in streaming mode can fall into a slow state (little more than half the rate), see section 9.
- On E alone, the tests that access memory were measured only up to 3 threads: with more, threads are often moved off the E cores and too few samples are valid. Even with 3 threads some tests are unusable.
- Threads are placed through QoS classes and cannot be pinned; for the "all" rows, `threads_on` in the results says how many threads were on which tier.

## 7. Kernels: measured and predicted

Hand-written versions. `l1`, `l2` and `mem` say where the data are; error = predicted ÷ measured − 1; `?` means that the prediction rests on a parameter that is uncorroborated or unsteady.

| Kernel | Unit | S per cycle | error | P per cycle | error | E per cycle | error |
|---|---|---|---|---|---|---|---|
| `gemm.neon_8x4_l1` | flop | 14.7 | +9% | 11.8 | -0%? | 11.7 | +2% |
| `gemm.neon_8x4_l2` | flop | 15 | +7% | 11.7 | +0%? | 11.6 | +3% |
| `gemm.neon_8x5_l1` | flop | 16 | +0% | 11.8 | -2%? | 11.5~ | +5% |
| `gemm.neon_8x5_l2` | flop | 16 | +0% | 11.7 | -2%? | 11.7 | +3% |
| `gemm.neon_8x6_l1` | flop | 15.7 | -1%? | 11.5 | +1% | 11.8 | +2% |
| `gemm.neon_8x6_l2` | flop | 15.7 | -1%? | 11.5 | +1% | 11.7 | +3% |
| `smegemm.double_16x16_l1` | flop | 117 | -2% | 117 | -2% | 29.8 | -2%? |
| `smegemm.double_16x16_l2` | flop | 117 | -2% | 117 | -2% | 29.8 | -2%? |
| `smegemm.double_16x16_far_l2` | flop | 117 | -2% | 117 | -2% | 29 | +0%? |
| `smegemm.double_16x16_deep_l2` | flop | 125 | -1% | 125 | -1% | 31.4 | -1%? |
| `smegemm.float_32x32_l1` | flop | 421 | -3% | 421 | -3% | 109 | -2%? |
| `smegemm.float_32x32_l2` | flop | 418 | -2% | 418 | -2% | 109 | -2%? |
| `smegemm.float_32x32_far_l2` | flop | 351 | +17% | 330 | +24% | 107 | +0%? |
| `smegemm.float_32x32_deep_l2` | flop | 485 | -1% | 485 | -1% | 123 | -0%? |
| `smevector.dot_l1` | element | 15.2 | +5% | 15.2 | +5% | 7.98~ | +0%? |
| `smevector.triad_l1` | element | 6.88 | -2% | 6.87 | -2% | 3.2~ | +12%? |
| `smevector.dot_l2` | element | 15.3 | +4% | 15.3 | +4% | 7.98 | -0% |
| `smevector.triad_l2` | element | 6.78 | -6% | 6.73 | -5% | 3.56~ | -62%? |
| `smevector.triad_nt_l2` | element | 4.95~ | -26%? | 4.22~ | -39%? | 1.45~ | -8% |
| `smevector.dot_mem` | element | 2.05 | +1%? | 2.03~ | +2% | 1.61 | +6%? |
| `smevector.triad_mem` | element | 0.95~ | -14%? | 0.952 | -14%? | 0.882 | -36%? |
| `smevector.triad_nt_mem` | element | 0.749~ | +55%? | 1.06~ | +9%? | 0.53~ | +19%? |
| `spmv.rows_of_4_l1` | nonzero | 0.892 | +3% | 0.6 | +3% | 0.559 | -7% |
| `spmv.rows_of_8_l1` | nonzero | 0.93 | +3% | 0.623 | +3% | 0.602 | +2% |
| `spmv.rows_of_16_l1` | nonzero | 0.874~ | -4%? | 0.636 | +3% | 0.626 | +2% |
| `spmv.rows_of_64_l1` | nonzero | 0.668 | +30%? | 0.509 | -2%? | 0.49 | -0%? |
| `spmv.rows_random_l1` | nonzero | 0.711 | +3%? | 0.624 | +3% | 0.604 | +0% |
| `spmv.rows_of_64_by_2_l1` | nonzero | 0.915 | +9% | 0.583 | -1%? | 0.487 | +1%? |
| `spmv.rows_of_64_by_4_l1` | nonzero | 0.97 | +3% | 0.646 | +3% | 0.646 | +2% |
| `spmv.rows_of_8_l2` | nonzero | 0.394 | -5% | 0.3 | +10%? | 0.242 | -10% |
| `spmv.rows_of_64_l2` | nonzero | 0.401 | -5% | 0.296 | +12%? | 0.25 | -12% |
| `spmv.rows_random_l2` | nonzero | 0.394 | -5% | 0.293 | +12%? | 0.24 | -10% |
| `spmv.rows_of_64_by_2_l2` | nonzero | 0.402 | -5% | 0.296 | +12%? | 0.25 | -12% |
| `spmv.rows_of_64_by_4_l2` | nonzero | 0.404 | -6% | 0.298 | +12%? | 0.25 | -12% |
| `spmv.rows_of_8_mem` | nonzero | 0.111 | +3%? | 0.0809~ | -4%? | 0.0584 | +3% |
| `spmv.rows_of_64_mem` | nonzero | 0.115 | +1%? | 0.0816~ | -4%? | 0.0598 | +1% |
| `spmv.rows_random_mem` | nonzero | 0.112 | +3%? | 0.0815~ | -5%? | 0.0582 | +3% |
| `spmv.rows_of_64_by_2_mem` | nonzero | 0.115 | +1%? | 0.0895 | -13%? | 0.0597 | +1% |
| `spmv.rows_of_64_by_4_mem` | nonzero | 0.115 | +1%? | 0.0888 | -12%? | 0.0599 | +0% |
| `stencil.jacobi2d_l1` | point | 1.63~ | -1% | 1.06 | +8% | 0.853 | +4% |
| `stencil.jacobi2d_l2` | point | 1.47~ | +3% | 0.823~ | +25% | 0.679 | +1% |
| `stencil.jacobi2d_mem` | point | 1.44 | +4% | 0.962 | +8% | 0.682 | -0%? |
| `stencil.jacobi3d_l1` | point | 0.842 | -0% | 0.542 | +3% | 0.492 | +8% |
| `stencil.jacobi3d_l2` | point | 0.707 | +15% | 0.427 | +24% | 0.421 | +4%? |
| `stencil.jacobi3d_mem` | point | 0.77~ | -2% | 0.449 | +9% | 0.346 | +2%? |
| `vector.sum_1_l1` | element | 0.849 | +12% | 0.879 | -14%? | 0.831 | -7%? |
| `vector.dot_1_l1` | element | 0.615 | +5% | 0.618 | -12% | 0.635 | -12% |
| `vector.sum_2_l1` | element | 1.72 | +7% | 2 | -13% | 1.77 | +10%? |
| `vector.dot_2_l1` | element | 1.21 | +4% | 1.2 | +1% | 1.26 | +5%? |
| `vector.sum_4_l1` | element | 2.74~ | +22% | 3.13 | -0% | 3.24 | +0% |
| `vector.dot_4_l1` | element | 2.16 | +9% | 1.95 | +3% | 1.96 | +2% |
| `vector.sum_8_l1` | element | 5.7 | -8% | 4 | +0% | 4 | -0% |
| `vector.dot_8_l1` | element | 2.97 | +1% | 2 | +0% | 2 | -0% |
| `vector.sum_12_l1` | element | 5.6 | +7% | 4 | +0% | 4 | -0% |
| `vector.dot_12_l1` | element | 2.94 | +2% | 2 | +0% | 2 | -0% |
| `vector.sum_16_l1` | element | 5.95 | +1% | 4 | +0% | 4 | -0% |
| `vector.dot_16_l1` | element | 2.94 | +2% | 2 | +0% | 2 | -0% |
| `vector.sum_20_l1` | element | 5.88 | +2% | 4 | +0% | 4 | -0% |
| `vector.dot_20_l1` | element | 2.94 | +2% | 2 | +0% | 2 | -0% |
| `vector.axpy_l1` | element | 2.67 | -0%? | 1.98 | +1% | 1.31 | +1% |
| `vector.triad_l1` | element | 2.67~ | -0%? | 1.98 | +1% | 1.31 | +2% |
| `vector.sum_16_l2` | element | 3.7 | -6% | 3.19~ | -4%? | 1.94 | -2% |
| `vector.dot_16_l2` | element | 1.72~ | +8% | 1.43~ | +8% | 0.939~ | +1% |
| `vector.axpy_l2` | element | 1.46~ | -4% | 1.22~ | -1%? | 0.917~ | +1% |
| `vector.triad_l2` | element | 1.25 | +2% | 1.2~ | +2%? | 0.67 | +9% |
| `vector.sum_16_mem` | element | 2.88 | -3% | 2.71~ | -0% | 1.74 | +2% |
| `vector.dot_16_mem` | element | 1.68 | +1% | 1.64 | -6% | 0.964 | -2%? |
| `vector.axpy_mem` | element | 1.34 | -9%? | 1.22 | -3% | 0.884 | -6%? |
| `vector.triad_mem` | element | 1.19 | +1%? | 1.17 | +1%? | 0.739 | -8% |

![Predicted against measured](figures/model.svg)

When reading this table, note:

- **The clock of S falls.** While dense stencils, `axpy` and `triad` run, the clock of S drops from 4.58 to 4.1–4.5 GHz (inferred: a limit on power or temperature). The GFLOPS of S therefore vary by 5%–10%; the numbers per cycle do not.
- **The matrix of `rows_random_l1` has only 128 rows**, so that the branch predictor has learned the sequence of row lengths. In a large matrix whose lengths do not repeat, the end of a row costs 10–16 cycles instead of about 3 (table for "Rows of random length from 1 to 15" in section 2).
- **For SME, `l1` only says that the arrays are small.** The unit reads L2 directly, and the cost of entering and leaving streaming mode is not included (section 5).
- **The stencil grids in L2 and in memory have different shapes**, so that the two rows cannot be compared directly.

Errors above 10%, by cause:

1. **`sum` and `dot` with few accumulators**: the error of `sum_1_l1` is +12% / -14% / -7% (S / P / E), of `dot_1_l1` +5% / -12% / -12%, of `sum_2_l1` +7% / -13% / +10%, of `sum_4_l1` +22% / -0% / +0%. Whether a link of the chain takes 2 or 3 cycles depends on the unit it lands on (section 2). In the kernels there are loads in between, the proportion is not that of the parameter tests, and one number cannot stand for both.
2. **SpMV with long rows on S**: the error of `rows_of_64_l1` is +30%. With two nonzeros per pass, that is half the taken branches, it is +9%, and on P -1%, so that the limit has to do with taken branches. Measured alone, 114 of them can be in flight, but this kernel behaves as if there were only about 70. Neither conditional branches as fillers nor a loop without post-index loads explains it (control experiments 17 and 18).
3. **Stencils in L2**: the error of `jacobi3d_l2` is +15% / +24% / +4%, of `jacobi2d_l2` +3% / +25% / +1%. The 3D stencil loses its time on the stream it writes: with all stores going to one fixed place it comes close to its speed in L1 (control experiment 16). Yet in the loops that measure the cost of a written line, S and P pay almost nothing. The mechanism was not found; it does not depend on the shape of the grid (control experiment 5). The 2D stencil on P also has two states (section 9).
4. **SpMV in L2**: the error of `rows_of_64_l2` is -5% / +12% / -12%. The cost of a random access is taken from an array of 4 MB, but `x` has 2 MB here; and the model adds the time of the read streams to that of the random misses, although they overlap in part. These two points can explain why the predictions for S and E are too low; on P the error has the opposite sign and is not explained.
5. **SpMV in memory on P with 2 or 4 nonzeros per pass**: the errors are -13% / -12%. These loops are about 10% faster than the one with a single nonzero per pass, and the model cannot see the difference: it has one "cost of a random access", whatever else is in the loop.
6. **Matrix multiplication with SME where every column of C lies in its own page** (`far`): in single precision the error is +17% / +24% / +0%; double precision is hardly affected. 32 columns are 32 pages, so the guess is address translation, which the model does not include. But 32 adjacent pages are far fewer than the first-level TLB of the cores holds (160 / 128 entries), so this would require a smaller TLB in the SME unit; not verified.
7. **Triad in streaming mode**: with `stnt1d`, and on E in L1 and L2, both the measured values and the copy tests that the model relies on jump between several states, so that the errors mean nothing. On E in memory (-36%) the measurement is steady and only the copy test jumps. With ordinary stores in memory the errors on S and P are -14% / -14%; the copy of 128 MB behind them is unsteady as well. With the steady copy of 512 MB the error would be +2% (computed by a reviewer); the model was not changed after the fact.

Where the prediction is right but the reason is not quite:

- The model takes the largest of several limits, but this is not a strict lower bound on the time: about a quarter of the 207 predictions are more than 2% slower than the measurement, because some costs were taken from other loops.
- The parameter tests `gather_and_2` and `reload` were designed after the memory accesses of SpMV and the stencils, so that the agreement for these two kinds of kernel is not a fully independent test. The compiled versions were not predicted.
- The model holds the number of accumulators responsible for the speed of matrix multiplication with NEON (`limited_by` in `model/comparison.json`); in fact the floating-point units are simply busy.
- For SpMV, "moving the data" is not an upper limit: in L2 the compiled versions are 4%–33% faster than this term allows. It describes loops with 3 loads per nonzero, not what the cache level can do.
- SpMV in memory is determined almost entirely by the "cost of a random access", and on P that parameter has a `~`.

### GFLOPS, and what compilers reach

The compiled versions are the same kernels in plain C: clang14 = Apple clang 14.0.3 `-O3 -ffast-math -mcpu=apple-m1`, clang23 = LLVM 23.1.8 `-O3 -ffast-math -mcpu=apple-m5`, both with `-falign-functions=64` (without it, the speed depends on the address of the function). Flop per element, point or nonzero: `sum` 1; `dot`, `axpy`, `triad` and SpMV 2; 2D stencil 4; 3D stencil 8.

| GFLOPS | S assembly | clang14 | clang23 | P assembly | clang14 | clang23 | E assembly | clang14 | clang23 |
|---|---|---|---|---|---|---|---|---|---|
| sum_l1 | 27.1 | 12.9~ | 12.9~ | 18 | 14.1 | 14.1 | 11.8 | 9.55 | 9.55 |
| sum_l2 | 17 | 12.6 | 12.5 | 14.4~ | 14.1 | 14.1 | 5.69 | 5.69 | 5.69 |
| sum_mem | 13.2 | 12.3 | 12.4~ | 12.2~ | 12.1~ | 12.2 | 5.12 | 5.21 | 5.21 |
| dot_l1 | 27 | 19.4 | 19.4 | 18 | 17.6 | 17.6 | 11.8 | 11.5 | 11.5 |
| dot_l2 | 15.8~ | 15.7~ | 16.9~ | 12.9~ | 13~ | 12.9~ | 5.52~ | 5.49~ | 5.49 |
| dot_mem | 15.4 | 15.4 | 15.4 | 14.8 | 14.8 | 14.8 | 5.67 | 5.68 | 5.66 |
| axpy_l1 | 23.8~ | 23.7~ | 23.1~ | 17.8 | 17.6 | 17.8 | 7.73 | 7.74 | 7.73 |
| axpy_l2 | 13.4~ | 13.6~ | 12.8~ | 11~ | 9.1~ | 9.97~ | 5.39~ | 5.4 | 5.39~ |
| axpy_mem | 12.2 | 12.3 | 12.2~ | 11 | 11 | 11 | 5.2 | 5.2 | 5.21 |
| triad_l1 | 23.8~ | 23.8~ | 23.1~ | 17.8 | 17.9~ | 17.9 | 7.72 | 7.72 | 7.71 |
| triad_l2 | 11.5 | 11.5 | 11.5 | 10.9~ | 11.1~ | 11.1~ | 3.94 | 3.94~ | 3.94~ |
| triad_mem | 10.9 | 11 | 11 | 10.6 | 10.6 | 10.6 | 4.34 | 4.35 | 4.34 |
| jacobi2d_l1 | 27.8~ | 26.5~ | 26.8~ | 19.1~ | 18.7 | 19.1 | 10 | 9.31 | 9.8 |
| jacobi2d_l2 | 24.7~ | 26.2~ | 25.9~ | 14.8~ | 16.8~ | 15.2~ | 7.98 | 8.24 | 8.29 |
| jacobi2d_mem | 23.8~ | 25.9~ | 25.7~ | 17.3 | 17.4 | 17.3 | 8.01 | 8.29 | 8.32 |
| jacobi3d_l1 | 29.3~ | 23.8~ | 26.1~ | 19.6 | 15.4 | 16.4 | 11.6 | 9.65 | 10.4 |
| jacobi3d_l2 | 25.5 | 21.2~ | 23.5~ | 15.4 | 13 | 13.7 | 9.9 | 8.52 | 9.03 |
| jacobi3d_mem | 27.2~ | 23.6~ | 24.1~ | 16.2 | 14 | 14.3 | 8.14 | 7.53 | 7.64 |
| spmv_rows_random_l1 | 6.51 | 8.86~ | 8.51~ | 5.63 | 7.18~ | 7.48 | 3.55 | 4.13 | 4.27 |
| spmv_rows_random_l2 | 3.61 | 3.68 | 3.67 | 2.65 | 3.07 | 3.08~ | 1.41 | 1.59 | 1.61 |
| spmv_rows_random_mem | 1.03 | 1.02 | 1.02 | 0.736~ | 0.759 | 0.757 | 0.342 | 0.43 | 0.43 |
| spmv_rows_of_64_l1 | 6.12 | 12.5~ | 12.4~ | 4.6 | 8.59 | 8.59 | 2.88 | 5.01 | 4.82 |
| spmv_rows_of_64_l2 | 3.67 | 3.82 | 3.79 | 2.67 | 3.33 | 3.32 | 1.47 | 1.72 | 1.72 |
| spmv_rows_of_64_mem | 1.05 | — | — | 0.736~ | — | — | 0.352 | — | — |
| gemm_8x6_l1 | 72 | 43~ | 42.3~ | 51.9 | 32.4 | 35.7~ | 34.6 | 14.1 | 14.9 |
| gemm_8x6_l2 | 72 | 37.6~ | 38.6~ | 51.8 | 30.9 | 32.5 | 34.3 | 13.7 | 14.3 |
| gemm, SME, double_16x16_l1 | 522 |  |  | 514 |  |  | 87.5 |  |  |
| gemm, SME, double_16x16_l2 | 522 |  |  | 514 |  |  | 87.6 |  |  |
| gemm, SME, double_16x16_far_l2 | 522 |  |  | 514 |  |  | 85.3 |  |  |
| gemm, SME, double_16x16_deep_l2 | 559 |  |  | 551 |  |  | 92.4 |  |  |
| gemm, SME, float_32x32_l1 | 1,883 |  |  | 1,856 |  |  | 321 |  |  |
| gemm, SME, float_32x32_l2 | 1,870 |  |  | 1,843 |  |  | 321 |  |  |
| gemm, SME, float_32x32_far_l2 | 1,570 |  |  | 1,455 |  |  | 314 |  |  |
| gemm, SME, float_32x32_deep_l2 | 2,169 |  |  | 2,138 |  |  | 361 |  |  |
| dot_l1, SME | 136 |  |  | 134 |  |  | 46.9~ |  |  |
| dot_l2, SME | 136 |  |  | 135 |  |  | 46.9 |  |  |
| dot_mem, SME | 18.3 |  |  | 17.9~ |  |  | 9.44 |  |  |
| triad_l1, SME | 61.5 |  |  | 60.7 |  |  | 18.8~ |  |  |
| triad_l2, SME | 60.7 |  |  | 59.4 |  |  | 20.9~ |  |  |
| triad_nt_l2, SME | 44.3~ |  |  | 37.2~ |  |  | 8.54~ |  |  |
| triad_mem, SME | 8.5~ |  |  | 8.4 |  |  | 5.18 |  |  |
| triad_nt_mem, SME | 6.7~ |  |  | 9.39~ |  |  | 3.11~ |  |  |

- The compilers use only 4 accumulators for `sum` and `dot` (checked in the assembly of both), and their speed is that of the hand-written version with 4; S loses the most, on P and E only `sum` is affected.
- When the GEMM micro-kernel is written in C, the compilers do not keep the 48 accumulated values in registers and reach only 40% to 70% of the hand-written version.
- For SpMV it is the other way round, the compiled version is faster while the data are in L1: it processes two nonzeros at a time with two partial sums and one pair load each for indices and values (`ldpsw`, `ldp`), which makes 2 loads per nonzero instead of 3. The hand-written version is there because its instruction sequence is known, not because it is the fastest.
- The compiled `jacobi3d` is 10% to 20% slower; this was not analyzed instruction by instruction.

### Energy

Energy of the core itself (thread counters), without memory. The energy of the SME unit for outer products is included (control experiment 13); whether the shared L2 is included is not known. E was measured in `fill` mode, and at a much lower clock, so that its distance from S is not due to the design alone. "—" means that no number is given: the invocations ran at different speeds, or fewer than 3 of them delivered an energy; `~` means that they differ by more than 10%.

| Kernel | Per | S pJ | P | E | S W | P | E |
|---|---|---|---|---|---|---|---|
| `gemm.neon_8x4_l1` | flop | 118 | 84.7 | 21 | 7.98 | 4.5 | 0.704 |
| `gemm.neon_8x5_l1` | flop | 111 | 81.3 | — | 8.1 | 4.32 | — |
| `gemm.neon_8x6_l1` | flop | 108 | 79 | 20.8 | 7.8 | 4.1 | 0.708 |
| `smegemm.double_16x16_l1` | flop | 16.9 | 14.8 | — | 8.84 | 7.61 | — |
| `smegemm.float_32x32_l1` | flop | 4.59 | 3.98 | — | 8.64 | 7.4 | — |
| `smevector.dot_l1` | element | 87.7 | 73.7 | — | 5.99 | 4.95 | — |
| `smevector.triad_l1` | element | 168 | 136 | — | 5.16 | 4.11 | — |
| `spmv.rows_of_16_l1` | nonzero | — | 1,414 | 354 | — | 4.06 | 0.634 |
| `spmv.rows_of_4_l1` | nonzero | 1,875 | 1,528 | — | 7.19 | 4.13 | — |
| `spmv.rows_of_64_by_2_l1` | nonzero | 1,635 | 1,269 | — | 6.86 | 3.34 | — |
| `spmv.rows_of_64_by_4_l1` | nonzero | 1,580 | 1,222 | — | 7.02 | 3.56 | — |
| `spmv.rows_of_64_l1` | nonzero | 1,970 | 1,439 | 341 | 6.02 | 3.31 | 0.481 |
| `spmv.rows_of_8_l1` | nonzero | 1,733 | 1,444 | 398 | 7 | 4.06 | 0.688 |
| `spmv.rows_random_l1` | nonzero | 2,202~ | 1,510 | — | 7.22 | 4.25 | — |
| `stencil.jacobi2d_l1` | point | — | 1,148 | 310 | — | 5.34 | 0.757 |
| `stencil.jacobi3d_l1` | point | 2,136~ | 1,980 | 478 | 7.75 | 4.84 | 0.68 |
| `vector.axpy_l1` | element | 741 | 588 | 159 | 8.83 | 5.25 | 0.602 |
| `vector.dot_12_l1` | element | 493 | 398 | 88.4 | 6.65 | 3.59 | 0.51 |
| `vector.dot_16_l1` | element | 506 | 402 | 90.3 | 6.82 | 3.63 | 0.521 |
| `vector.dot_1_l1` | element | 1,301 | 944 | 194 | 3.67 | 2.63 | 0.356 |
| `vector.dot_20_l1` | element | 490 | 393 | 87.8 | 6.6 | 3.55 | 0.504 |
| `vector.dot_2_l1` | element | — | 577 | 127 | — | 3.12 | 0.464 |
| `vector.dot_4_l1` | element | 592 | 430 | 95.5 | 5.86 | 3.78 | 0.535 |
| `vector.dot_8_l1` | element | 507 | 416 | 91.6 | 6.85 | 3.76 | 0.529 |
| `vector.sum_12_l1` | element | — | 239 | 54.7 | — | 4.32 | 0.626 |
| `vector.sum_16_l1` | element | 283 | 234 | 56.6 | 7.7 | 4.22 | 0.652 |
| `vector.sum_1_l1` | element | 931 | 610 | 140 | 3.62 | 2.42 | 0.335 |
| `vector.sum_20_l1` | element | 297 | 236 | 56.1 | 8 | 4.26 | 0.648 |
| `vector.sum_2_l1` | element | 565 | 357 | 86.4 | 4.44 | 3.23 | 0.442 |
| `vector.sum_4_l1` | element | — | 276 | — | — | 3.89 | — |
| `vector.sum_8_l1` | element | 304 | 233 | 55.4 | 7.95 | 4.2 | 0.64 |
| `vector.triad_l1` | element | 729 | 595 | 160 | 8.57 | 5.31 | 0.605 |

## 8. Comparison with published data

Against published data on the M6 (links in section 3 of `docs/references/README.md`, checked against the originals on 2026-12-29):

| Item | Published | This project |
|---|---|---|
| L2 | Macworld: 20 MB shared; another 1.5 MB private to each Super core | a random load on S takes 12.5 cycles at 1 MB and 25.3 at 2 MB; two S threads on 1 MB each do not slow each other down, so every core has its own. The shared level reaches to about 20 MB |
| System-level cache | Macworld: 16 MB | visible in the latency curve: beyond its own 8 MB, E is first at about 25.8 ns and only at 32 MB at 85.6 ns; S takes 23.3 ns at 32 MB, against 85.8 ns in memory. The size was not measured separately |
| Limit of the memory bandwidth | Macworld: 153 GB/s for the 16 GB model (9,600 MT/s, 128 bits) | about 150 GB/s reading (148–153 with 8 to 12 threads) |
| STREAM triad | QuantEcon: about 135 GB/s, the same for 1 to 12 threads (arrays of 2 GiB, memory configuration not stated) | one S core 131 GB/s (24 bytes per element), no more with several threads |
| Single-precision peak of SME | Bergach (32 GB model): 2.29 TFLOPS with one thread, `fmopa` latency 0.91 ns | 1 per cycle, 512 flop each, at 4.47 GHz, that is 2.29 TFLOPS; latency 4 cycles, that is 0.895 ns |
| Number of SME units | Bergach: 1 to 6 threads on S and P cores give the same total, inferred that the six cores share one unit; E cores have another, much slower one | the same (section 6) |
| SME reading L2 | Bergach: 286 GB/s into vector registers, 466 GB/s into ZA | 1,132 GB/s with 4 vectors per instruction, and a dot product that really uses the data also reaches 1,092 GB/s. The reason for the difference was not looked into; it may be the number of vectors per instruction |

Against published measurements of the chip two generations earlier (jiegec on the M4, similar methods), to check the methods and to see what has changed:

| Parameter | M4 P core | M6 S tier | M4 E core | M6 E tier |
|---|---|---|---|---|
| Instructions per cycle | 10 | 10 | 5 | 6 |
| L1D | 128 KB | 128 KB | 64 KB | 96 KB |
| 128-bit loads / stores per cycle | 3 / 2 | 3 / 2 | 2 / 1 | 2 / 1 |
| Load-to-use (address / other) | 3 / 4 | 3 / 4 | 3 / 4 | 3 / 4 |
| Integer units | 8 | at least 8 (inferred) | 4 | 4 |
| Floating-point units | 4 | 4 | 3 | 3 |
| Integer results in flight | about 360 | 404 | undetermined | 182 |
| Results of compares in flight | about 175 | 174 | undetermined | 70 |
| First-level data TLB | 160 entries | 160 pages | 192 entries | 192 pages |
| Second-level TLB | 3072 entries | 3072 pages | 1024 (measured) / 2048 (official) | 2048 pages |

## 9. Open questions

### Answers to the questions of the pilot phase

The six questions of `docs/notes/2026-12-29-pilot.md`:

1. *Latencies of floating-point chains that are not whole numbers*: see section 2. Inferred: the result of an add reaches other operations after 3 cycles and the next add on the same unit after only 2; a chain contains both cases, and the average is not a whole number.
2. *Dot products with small K faster than the latency of the chain allows*: inferred to have the same cause; the loads in between change the units on which the FMAs land.
3. *Number of integer units on S*: at least 8. `add` looked slow then because all adds read the same two registers.
4. *`fmla` slower at K = 22*: mostly a matter of the operands, since all `fmla` used the same two factors. With 4 pairs of factors, S at K = 24 and P at K ≥ 20 are still 2%–4% slower (control test `fmla_v_one_pair_ch_K`); the rest is not explained.
5. *Stores on E*: 1 per cycle for 128 bits, 1.88 for 64 bits, and also 1 `stp q` per cycle, which writes 32 bytes at a time.
6. *Out-of-order window, prefetching, write allocation, TLB, SME2*: all measured, see above.

### Still open

1. **Why loops that only write lose half their speed after 0.1–0.2 seconds.** The inference is that the core stops skipping the read of the line, but the rates with E cores added do not fit (section 4). What triggers the change, and why the fast state sometimes returns, is not known either (control experiment 1).
2. **Loops that read and write in streaming mode have several states.** Copy and triad with `stnt1d` differ by up to a factor of two between invocations; the triad in L2 on E runs at 1.46 or 3.56 elements per cycle; the dot product in memory was always in its fast state with one thread this time, but with 2 threads on P and with 3 on E, 2 of 5 invocations ran at half the speed, 2 went back and forth, and only 1 was fast throughout. The distance between the two arrays does not matter (control experiment 2).
3. **The speed at which P reads from L2 varies for two reasons.** One is clear: the 4 cores are not the same, their read bandwidth differs by 10%, in every invocation (section 4). The other is not: `dot` runs at 1.27, 1.43 or 1.65 elements per cycle, all three occur on the same core, and within an invocation the value is steady; `jacobi2d` changes back and forth within an invocation. The suspicion is the relative position of the two arrays or the physical pages, not verified; other computing threads in the background can change the state, too (control experiment 22). The L2 read bandwidth used by the model comes from a layout that is not affected, so that it is optimistic. When P reads four streams that are a multiple of 64 pages minus 1 page apart, sometimes only a fraction of the bandwidth is left, which may be the same thing (a probe during the code review).
4. **Why SpMV with long rows on S is about 30% slower than the model.** Halving the taken branches makes it 37% faster, so it has to do with them; but measured alone, 114 taken branches can be in flight, and with this number the model only comes down to 0.87 nonzeros per cycle, against 0.67 measured. Conditional branches and post-index loads are ruled out (control experiments 17 and 18).
5. **Why the 3D stencil in L2 loses its time on the written stream** (section 7, item 3).
6. **Which strides the prefetchers of S and P recognize.** Powers of two (8 to 256 cache lines) are fast, 3 and 6 are not slow either, 12, 24 and 48 are much worse; no rule is apparent (control experiment 20).
7. **The clock of S is either 4.58 or 4.79 GHz** (4.47 with SME). Light tests nearly always run at 4.79, after dense floating-point work or SME it is mostly 4.58; the exact rule was not found. Results in cycles from within the core are not affected. The memory bandwidth of one core differs by 5%–10% between the two clocks, and while reading is faster at the higher clock, copying is slower.
8. **The memory latency of E is not always 91 ns.** The first round saw 105 and 135 ns, and with a computing load in the background 167 ns occurred, each steady within an invocation. Inferred: the clock of the memory or of the on-chip network follows the demand. All 5 invocations of this round gave 91 ns.
9. **The reference chain is 0.05% slow on S.** A link of a chain of adds mostly takes 1.0005–1.0006 cycles, sometimes 1.0001; on P and E it takes 1.0000. This happens only when the second operand is a register; adds with an immediate take 1.0000.
10. **A few small things do not fit.** One mixture (`mixed2` on P, `mixed1` and `mixed2` on E) runs into a limit that is none of the known ones; on S and P a load followed by an `add` that forms the next address takes 5.48 cycles and not 5; on P and E a mixture of `add` and `fmov x, d` reaches only 3 per cycle; on E the triad is slower with data in L2 than in memory (0.67 against 0.74); on S and P taking one number from every cache line is slower than reading all of it; a ring of 20 MB fits into L2 on S but not on P.
11. The numbers of cache misses and mispredictions are all inferred from times. PMU counts could check them directly, but macOS 27 refuses them even to root (control experiment 23).

## 10. List of runs

All were run on a clean working tree at commit `ef2064a`, on AC power, with low-power mode off, with 5 invocations per tier (from the 2nd on, the tests run in another order), counting cycles with the thread counters (`counters` backend), and with a warm-up before timing. The `env.json` in every directory has the full environment and all options.

| Run directory (in `results/`) | Content | Options of `core/run.py` |
|---|---|---|
| `20261229-101558_mac18-1_incore` | in-core parameters except the out-of-order resources and SME | `--filter 'incore.[!sw]*'` |
| `20261229-101936_mac18-1_sme` | SME unit | `--filter 'incore.sme.*' --e-mode fill` |
| `20261229-110752_mac18-1_window` | out-of-order resources | `--filter 'incore.window.*' --samples 15 --max-spread 0.05` |
| `20261229-091556_mac18-1_memory` | memory hierarchy | `--filter 'memory.*' --samples 15 --max-spread 0.05 --e-mode fill` |
| `20261229-100122_mac18-1_kernels-l1` | kernels, data in L1 | `--filter 'kernels.*_l1*' --e-mode fill` |
| `20261229-100319_mac18-1_kernels-far` | kernels, data in L2 and in memory | `--filter 'kernels.*_[lm][2e]*' --max-spread 0.05 --e-mode fill` |
| `20261229-102101_mac18-1_energy` | energy | `--filter 'kernels.[vsg]*_l1' --energy --e-mode fill` |
| `20261229-102445_mac18-1_team-private-l2` | two S threads, each on a ring of 1 MiB | `--tiers S --threads 1,2 --samples 15 --filter 'memory.latency.random_1m'` |
| `…102510…team-gemm`, `…102544…-all`, `…102618…-e` | threads: matrix multiplication | `--filter 'kernels.*gemm.*[62]_l1'` |
| `…102702…team-fmopa`, `…102730…-all`, `…102800…-e` | threads: double-precision outer products | `--filter 'incore.sme.fmopa_d_ch_8'` |
| `…102830…team-dot-l2`, `…102906…-all`, `…103002…-e` | threads: dot products in L2 | `--filter 'kernels.*vector.dot*_l2'` |
| `…103034…team-stream`, `…103246…-all`, `…104026…-e` | threads: read, write, update, copy | `--window-ms 15 --filter 'memory.stream.[lsuc]*[dey]_128m'` |
| `…104422…team-kernels`, `…104942…-all`, `…110058…-e` | threads: kernels in memory | `--window-ms 15 --filter 'kernels.*[dmt]_mem'` |

The three directories of every thread test: without a suffix it is `--tiers SP --threads 1,2,3,4 --samples 15`, `-all` is `--tiers A --threads 1,2,3,4,6,8,10,12 --samples 15`, `-e` is `--tiers E --e-mode fill --samples 15` with up to 6 threads; with accesses to memory or L2 only up to 3, and with a window of 6 ms for memory.

Before a formal run the framework checks itself and refuses to run if the check fails. In this round 1 start was refused, without producing results, and passed when repeated: on S, `nop` took 3% longer by the reference chain than by the counters, because the clock changed in between (inferred), which does not affect results that use the counters.

The first round of formal runs (commit `d314938`) has been replaced by this one, and its data are not in the repository: the conclusion review found that some of its tests did not measure what they were meant to, see the 4th review in `docs/review-log.md`.
