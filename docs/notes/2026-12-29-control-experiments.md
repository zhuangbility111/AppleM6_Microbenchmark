# 2026-12-29 Control experiments

After the first round of formal runs, three conclusion reviewers raised a number of questions that only experiments could answer; more came up after the second round (from section 17 on). This note records the experiments made for them: tests were added to a temporary copy of the project and run with the same `m6bench`, with 2–5 invocations per tier and 9–100 samples per invocation. **These are not formal results**; the important ones were later turned into tests of the project, and the formal numbers are in `docs/results.md`.

Numbers in groups of three are always in the order S / P / E. Unless noted otherwise, E ran in `fill` mode (2.94 GHz). The window tests in sections 17 and 19 used `background` mode (1–2.3 GHz). The clock does not affect the position of a step, but with the method that uses cache misses the number of cycles changes with it, so the miss column for E is unsteady there.

## 1. Writing to memory has two states

One core writes 128 or 512 MiB in order, and every test takes 100 samples in a row (1.5 ms or more each). Three kinds of values were written: all 0, all 1.0, and a different value in every pass over the array.

- With the loop advancing 64 or 128 bytes per pass, the rate switches back and forth between two values. The switch happens while the test is running, and each state lasts for dozens of samples. The fast state is about 28–31 (S) and 24–29 (P) bytes/cycle, which is 137–147 GB/s on S and 110–130 GB/s on P; the slow state is 14.3–15.5, which is 68–70 GB/s, the same on both tiers.
- With the loop advancing 192 or 256 bytes per pass, the fast state was never seen; the rate is about 10–12 bytes/cycle on S and about 8 or 12 on P.
- The value written does not matter.

Explanation (inferred): in the slow state the core reads each line before writing it, which doubles the traffic to memory; in the fast state it recognizes that the whole line will be written and skips the read. What triggers the switch is unclear.

Addendum (same day, found in the code review): the fast state appears mainly in the first 0.1–0.2 seconds of a test. After that the rate settles in the slow state and only occasionally jumps back. Several threads behave the same way (two S threads drop from 146 to 68 GB/s). `stnp` is no different; copy, in-place update and triad do not show this. The sustained speed of writing to memory is therefore the slow one, and for this reason the framework now includes large arrays in the warm-up as well (0.3 seconds at most).

## 2. Non-temporal stores in streaming mode

128 MiB, bytes/cycle:

| Variant | S | P | E |
|---|---|---|---|
| `st1d` with 1, 2 or 4 vectors per instruction, 64–512 bytes per pass of the loop | 15.7–16.1 | 15.7–16.2 | 16.8–22.7 |
| `stnt1d` with 2 or 4 vectors per instruction | 35.2–35.6 | 35.5–36.0 | 28.4 |
| Copy, `ld1d` + `st1d` | 19.9–20.2 | 19.9–20.2 | 19.6–20.3 |
| Copy, `ld1d` + `stnt1d` | 30.5–30.7 | 30.6–31.2 | 19–23, unsteady |

Inferred: on S and P, ordinary stores in streaming mode read the line first and non-temporal stores do not. On E the two differ by only about a quarter, so ordinary stores presumably do not read the line first there.

The number of pages between two streams that are read (modulo 64: 0, 1, 8, 16, 32, 40, 48, 63) has no effect on the bandwidth: 33 / 30–33 / 26 bytes/cycle. So the two states of the streaming-mode dot in memory are not caused by the distance between its two arrays; the cause is still unclear.

## 3. Matrix multiplication with SME

Micro-kernel of 16×16 (double precision) or 32×32 (single precision), floating-point operations per cycle:

| | Double precision S / P / E | Single precision S / P / E |
|---|---|---|
| Depth 64 | 84 / 84 / 27 | 308 / 308 / 95 |
| Depth 128 | 101 / 101 / 29 | 384 / 384 / 109 |
| Depth 256 | 113 / 113 / 31 | 439 / 439 / 118 |
| Depth 512 | 120 / 120 / 31 | 473 / 473 / 123 |
| Depth 128, 64 panels, columns of C 8 KB apart | 101 / 101 / 29 | 341 / 341 / 106 |
| Same, columns 8 KB + 128 bytes apart | 117 / 117 / 30 | 418 / 418 / 109 |

- The first four rows update the same block of C every time. A block takes exactly 4 × depth + 134 cycles (double precision) or + 170 (single precision).
- With the columns 8 KB apart, loads and stores of the different columns of C conflict with each other, which adds about 87 cycles per block. With the columns one cache line further apart, the fixed cost falls to about 50 (double precision) and 115 (single precision).
- The fixed cost in the first four rows is also too high. The inferred reason is that a block of C that has just been written back is read again at once and has to wait for the writes to finish. A real matrix multiplication does not do this; in the second round the tests were changed to update several blocks in turn.

## 4. SpMV with long rows on S

64 nonzeros per row and a single sum, with 1, 2 or 4 nonzeros per pass of the loop: S 0.69 / 0.91 / 0.93, P 0.51 / 0.58 / 0.58, E 0.49 / 0.49 / 0.49 nonzeros/cycle. On S, halving the number of taken branches is enough to make it a third faster, so the limit is the number of taken branches in flight at the same time.

## 5. Stencils in L2 and the shape of the grid

Seven-point stencils of the same size (about 2 MB per grid) and different shapes, with 3–9 cache lines per row and 6–65 rows per plane: S 0.67–0.71, P 0.43–0.46, E 0.38–0.42 points/cycle, almost independent of the shape. So the slowdown does not come from prefetching that breaks off at plane boundaries; instead, every cache line of data has a fixed cost. The model originally did not include the time for which "written lines" occupy L1.

On P, the two-dimensional stencil varies between two values, 0.80 and 0.99, regardless of the shape.

## 6. Sets and ways of the TLBs

Pointer rings with pages 4 MiB (256 pages) and 16 MiB (1024 pages) apart; number of pages that come without extra cost:

| | S | P | E |
|---|---|---|---|
| First level | 5 pages | 4 pages | 6 pages |
| Second level, 4 MiB apart | 12 pages | 8 pages | 8 pages |
| Second level, 16 MiB apart | 6 pages | 4 pages | cannot be told apart (the first level already holds 6 pages) |

Inferred from this and from the results of the formal runs at distances of 1, 8 and 64 pages: first level 32 sets × 5 / 4 / 6 ways, second level 512 sets × 6 / 4 / 4 ways.

## 7. Walking down a column

One number per cache line, independent of each other, 128 MiB of data, cycles per line:

| Stride (lines) | 1 | 2 | 4 | 8 | 32 | 128 | 512 |
|---|---|---|---|---|---|---|---|
| S | 15.4 | 17.1 | 18.3 | 19.5 | 20.0 | 22.2 | 24.1 |
| P | 10.9 | 12.7 | 12.7 | 13.3 | 14.7 | 18.8 | 16.5 |
| E | 7.5 | 9.5 | 12.1 | 12.9 | 12.8 | 14.7 | 13.1 |

Completely random, independent accesses (256 MiB) take 13.2 / 15.0 / 11.4. In other words, prefetching gains nothing in this kind of loop; the speed is decided by how many misses the core can overlap on its own.

## 8. Random accesses with two other instructions each

256 MiB, cycles per random access:

| Accompanying instructions | S | P | E |
|---|---|---|---|
| None | 13.2 | 15.0 | 11.4 |
| Two loads that hit L1 | 13.3 | 15.3 | 16.8 |
| Two integer adds | 13.6 | 18.4 | 12.7 |
| Two floating-point adds | 13.3 | 15.2 | 11.4 |

E slows down only when the accompanying instructions are loads, so what limits it is the load queue (62 entries), not the out-of-order window.

## 9. Reorder buffer

From the data of the first round, a conclusion reviewer derived a model: an entry holds at most 7 instructions, at most one of them a load or a store; the number of entries is about 484 on S, about 222 on P and about 152 on E. Its predictions for the fillers below were written down before the experiment was run:

| Filler (after a chain of divisions) | Predicted step S / P / E | Measured step |
|---|---|---|
| 1 load + 6 `nop` | 3390 / 1550 / 1060 | 3290–3430 / 1512–1554 / 1050–1085 |
| 1 load + 7 `nop` | 1940 / 890 / 610 | 1840–1960 / 848–912 / 600–640 |
| 4 loads + 1 store + 1 branch | 484 / 222 / 152 | 572–584 / 258–264 / 174–186 |

The first two rows agree. The third is higher by a factor of 1.2: 6 instructions take up 5 entries, which shows that a branch can share an entry with the load or store before it. If the limit were a separate load queue of 480 / 220 entries, the third row would be at about 726 / 330.

## 10. Floating-point latencies and units

Two operations take turns in one chain, cycles per pair:

| | S | P | E |
|---|---|---|---|
| `fadd` + `fneg` | 5.00 | 5.00 | 3.61 |
| `fmadd` + `fneg` | 6.00 | 6.00 | 6.00 |
| `fmul` + `fneg` | 5.00 | 5.00 | 4.61 |
| `fadd` + `fmul` | 5.04 | 5.52 | 6.00 |

`fneg` alone takes 2, so the result of an `fadd` reaches other operations after 3 cycles and that of an `fmadd` after 4. Each takes one cycle less only when the result goes to the next addition of the same kind and that one lands on the same unit. On E, two of the pairs with `fneg` are faster, as if `fneg` were merged with the operation next to it; this was not looked into.

Other results:

- `ldr q` and `scvtf` (or `fmov d, x`) mixed 1:1 reach 3 / 2 / 2 per cycle in total, exactly as many as loads alone: moves from integer to floating-point registers go through the load pipes.
- `add` with a shift of 3 and plain `add` mixed 1:1 reach 4.6 / 2.67 / 2.67 in total: an add with a shift occupies an integer unit twice.
- When 8 of every 10 instructions are `lsl`, S executes 7.75 `lsl` per cycle: there are at least 8 integer units, but it still cannot be said that there are exactly 8.
- On P, scalar multiplications sometimes reach only 2.5 per cycle when the multiplier is in `v29`; with the multiplier in `v30` they reach a steady 3. Rewriting `v29` every 60 instructions does not help. The reason is unclear.

## 11. Mispredictions and sequences of row lengths

- Branches with a random direction, each direction half of the time: compared with branches of constant direction, a misprediction costs 13.3 / 14.5 / 13.4 cycles. With the directions split 1/4 to 3/4, and assuming that only the 1/4 in the rarer direction is predicted wrongly, the result is 15.0 / 17.4 / 14.6. The predictor is not necessarily that good, so the second set of numbers is too high; the true cost is roughly 13–17 cycles.
- How long a random sequence of row lengths can be and still be remembered: on S, up to 32,768 rows still take only 12.3 cycles/row, and from 49,152 rows on it gets worse; on P, 12,288–16,384 rows are already unsteady; on E, 12,288 rows can no longer be remembered.

## 12. Using SME after a pause

Cycles needed to enter streaming mode, do one outer product, read the result back and leave (pause already subtracted):

| Pause (cycles) | 0 | 300 | 400 | 500 | 1,000 | 2,000 | 10,000 | 100,000 | 200,000 |
|---|---|---|---|---|---|---|---|---|---|
| S | 161 | 173 | 178 | 3,538 | 3,042 | 2,220 | 2,119 | 1,473 | 726 |
| P | 154 | 167 | 912 | 812 | 728 | 728 | 729 | 741 | 743 |
| E | 121 | 220 | 768 | 716 | 612 | 565 | 612 | 567 | 574 |

- Pauses of less than 300–400 cycles (about 0.1 microseconds) do not matter; after longer ones the unit has to wake up again.
- On S, for pauses from 500 to 1,500 cycles, "pause + cost" is always about 4,040 cycles, that is 1.0 microseconds: it looks as if at least 1 microsecond has to pass between two wake-ups.
- Without touching ZA (`smstart sm`) the cost is the same. Doing the same with NEON takes only about 40 cycles after a pause.
- While the unit is woken up again and again, the clock of the core itself drops as well: S 4.47 → 4.04 GHz, P 4.41 → 4.00 GHz.

## 13. The energy counter includes the SME unit

Micro-kernel for matrix multiplication (depth 512): of the 4 outer products in each step, 1, 2 or 4 are kept and the others are replaced by integer adds; the cycles per step, the instructions per cycle and the clock stay the same. Power: S 4.9 / 6.0 / 8.4 W, P 4.0 / 5.0 / 7.4 W. Every additional outer product adds about 1.1–1.2 W, so at least the energy of the outer products themselves is charged to the calling thread. On E there was mostly no reading.

## 14. The 1.5 MB L2 of the S tier is private to each core

Two S threads walk at random, each around a 1 MiB ring of its own: 0.38 → 0.73 accesses per nanosecond. If the two cores shared one 1.5 MB cache, the two rings would not fit into it and there should be hardly any increase.

## 15. There is another cache level between L2 and memory

The ring is walked until it is warm and only then measured (60 samples per test); ns per random load:

| Size of the ring | 8 MB | 10 MB | 12 MB | 16 MB | 20 MB | 24 MB | 32 MB | 48 MB | 64 MB | 128 MB |
|---|---|---|---|---|---|---|---|---|---|---|
| S | 7 | 7 | 7 | 7 | 7–8 | 12–17 | 24–30 | 53–60 | 75–81 | 84 |
| P | 7 | 7 | 7–8 | 10–13 | 18–20 | 14 | 35–42 | 77 | 87 | 90 |
| E | 9 | 26 | 26 | 35–40 | 35–55 | 50–65 | 85 | 53–87 | 88 | 90 |

Beyond its own 8 MB, E does not go straight to memory: the rings of 10 and 12 MB both take about 26 ns, which shows that almost every access hits in the next level. On S and P, the ring of 32 MB is also much faster than memory. An L2 of 20 MB plus a system-level cache of about 16 MB (according to Macworld) is consistent with these numbers.

In the first round of formal runs, the points at 10–48 MB were mostly cold: the calibration took place before the data had reached the cache. For this reason the framework got a warm-up in proportion to the amount of data, see section 3.3 of `docs/framework.md`.

## 16. The three-dimensional stencil in L2 loses its time on the stream it writes

Seven-point stencil, data in L2 (about 2 MB per grid), one change at a time, points/cycle (3 invocations per tier, the same every time):

| Change | S | P | E |
|---|---|---|---|
| None | 0.707 | 0.43 | 0.42 |
| All stores go to the same place | 0.825 | 0.51 | 0.48 |
| Same loop, data in L1 | 0.842 | 0.54 | 0.49 |
| All floating-point operations removed | 0.718 | 0.43 | 0.43 |
| Same as the previous row, and all stores go to the same place | 0.842 | 0.51 | 0.48 |
| Loads of the left and right neighbors replaced by aligned ones | 0.720 | 0.44 | 0.43 |

Without the write stream, the speed is close to that with the data in L1; the difference amounts to 3.2 / 6.1 / 4.3 cycles per written line. It has nothing to do with the floating-point operations or the unaligned loads. Spreading the stores out or grouping them, and the position of the two grids relative to each other, were tried as well and have no effect. On S, the same change to the two-dimensional stencil makes almost no difference (0.08 cycles per line). In the loops made to measure the cost of written lines (`memory.stream.reload_copy_*`), S and P show almost no cost either. No reason was found why only the three-dimensional stencil has to pay this cost.

## 17. Taken branches: conditional and unconditional

The window test originally used the unconditional branch `b` as filler, whereas a loop ends with a compare and a conditional branch. Four kinds of conditional branches were tried instead: `cbz`; `b.eq` that all share one compare; pairs of `cmp` and `b.eq`; groups of three, `add`, `cmp` and `b.eq`. Number of taken branches at the step (the same in all three invocations):

| | S | P | E |
|---|---|---|---|
| Unconditional | 56–60, then 112–116 | 56–60 | 52–56 |
| The four conditional kinds | 56–58, then 112–114 | 56–58 | 52–56 |

- There is no difference, so "conditional branches have a lower limit" does not hold.
- At 57 branches, S has another, small step of 38 cycles. It is an artifact of the method: every iteration contains two groups of fillers, and once one group exceeds half the capacity, the long operation of the next iteration comes in a little later. All fillers show such a small step on all three tiers, always at half the capacity (noticed when the documents were checked, and verified with the formal results). So the limit on S is 114 branches.

## 18. SpMV with long rows on S: post-index addressing is not the problem

64 nonzeros per row, a single sum, data in L1, nonzeros/cycle:

| Variant | S | P | E |
|---|---|---|---|
| Two post-index loads (as in the project) | 0.668 | 0.509 | 0.490 |
| One post-index load | 0.687 | 0.511 | 0.468 |
| No post-index load, one counter instead | 0.687 | 0.503 | 0.472 |
| Two nonzeros per pass of the loop | 0.915 | 0.583 | 0.487 |

Removing the post-index loads makes it only 3% faster, halving the taken branches makes it 37% faster, so the limit has to do with taken branches. In the simulation of the model, however, the measured limit of 114 taken branches in flight gives 0.87; it takes a limit of about 70 to arrive at the measured 0.668. This difference is not explained.

## 19. The store queue of the E tier

The fillers are now stores that cannot be merged; number of stores at the step:

| Filler | S, late / miss | P | E |
|---|---|---|---|
| 8 bytes, adjacent (as in the project) | 136–140 / 136–140 | 100–104 / 100–104 | 108–116 / 108–116 |
| 8 bytes, each in a cache line of its own | 136–140 / 136–140 | 100–104 / 100–104 | 56–58 / unsteady, 40–60 |
| 16 bytes, adjacent | 136–140 / 136–140 | 100–104 / 100–104 | 56–58 / unsteady, 52–64 |

E merges two adjacent 8-byte stores into one; its queue really has only about 57 entries. On S and P the three fillers agree, so 138 and 102 are the sizes of the queues. When they follow divisions, stores that are apart reach 144–152 on E, exactly the number of entries of the reorder buffer.

## 20. Prefetching with a constant stride

`memory.latency.stride_*` walks through 64 MiB with a constant stride; after one pass comes the next, one line further on. A reviewer pointed out that the adjacent lines brought in along with the previous pass may still be in L2, which would look as if the prefetcher had recognized the stride. Here the order of the passes was shuffled so that a third of all passes lie between two passes over adjacent lines; strides that are not powers of 2 were measured in addition. Cycles per load (median of three invocations; in random order it is 384 / 393 / 261):

| Stride (lines) | 2 | 3 | 4 | 6 | 8 | 12 | 16 | 24 | 32 | 48 | 64 | 96 | 128 | 256 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S, original order | 58 | 39 | 113 | 70 | 23 | – | 25 | – | 25 | – | 27 | – | 56 | 57 |
| S, kept apart | 58 | 41 | 112 | 74 | 23 | 178 | 25 | 176 | 25 | 209 | 29 | 98 | 55 | 57 |
| P, original order | 56 | 52 | 113 | 87 | 22 | – | 27 | – | 33 | – | 36 | – | 39 | 41 |
| P, kept apart | 56 | 49 | 107 | 86 | 22 | 187 | 27 | 187 | 33 | 155 | 36 | 80 | 39 | 38 |
| E, original order | 19 | 49 | 30 | 30 | 32 | – | 32 | – | 24 | – | 60 | – | 91 | 46 |
| E, kept apart | 19 | 51 | 32 | 33 | 34 | 32 | 32 | 27 | 25 | 66 | 60 | 91 | 89 | 46 |

- Keeping the passes apart does not make it slower, so this really is prefetching and not adjacent lines left in L2.
- On S and P, prefetching is very effective for strides that are powers of 2 (8 to 256 cache lines) and also effective for 3 and 6; for 12, 24 and 48 it helps much less, and these are only twice as fast as random order. No rule is apparent.
- On E, it is effective for all strides up to 48 lines, whether they are powers of 2 or not.
- Whether the loop contains 1 or 13 loads makes no difference.

## 21. SME after a pause on S depends on whether the other S core is busy

As in section 12, cycles with the pause subtracted:

| Pause (cycles) | 0 | 300 | 500 | 1,000 | 3,000 | 10,000 | 100,000 | 1,000,000 |
|---|---|---|---|---|---|---|---|---|
| Other S core idle | 161 | 173 | 3,320–3,540 | 2,710–3,040 | 2,130–2,210 | 1,510–2,120 | 740–1,470 | 730 |
| Other S core busy (spinner thread) | 161 | 173 | 808 | 712 | 712 | 713 | 722 | 730 |

So what section 12 describes, "at least 1 microsecond between two wake-ups", is not inherent in the S core or the SME unit. It occurs only while a single core is at work in the whole S tier; inferred to be a matter of power management. When P is measured, spinner threads occupy both S cores, so this does not show up there.

## 22. The effect of background load

The user asked: do other applications affect the results when they are open? This was measured with controlled loads: 1 or 4 threads of normal priority (default QoS) that only compute, or 1 or 2 threads that keep reading 256 MiB each. 2–3 invocations per case; change in speed compared with a quiet machine (by time; in square brackets by cycles):

| Test | Tier | Computing, 1 thread | Computing, 4 threads | Reading memory, 1 thread | Reading memory, 2 threads |
|---|---|---|---|---|---|
| In L1: dot, NEON matrix multiplication | S | −5% [−1%] | −7% [−1%] | −6% to −8% [0] | −8% to −13% [0 to −2%] |
| | P, E | 0 | −1% to 0 | 0 | −1% to 0 |
| SME matrix multiplication | S, P | −1% | −1% | −1% to −2% | −27% to −29% |
| | E | 0 | 0 | 0 | −1% |
| In L2: dot, three-dimensional stencil | S | −1% to −5% [0] | −3% to −6% [0] | −9% to −12% [−1% to −2%] | −12% to −14% [−3% to −4%] |
| | P, E | 0 | −2% to +1%; dot on P +20% | −2% to 0 | −6% to −1% |
| L2 latency (4 MB) | S, P | −5% to +2% [0 to +2%] | −4% to −2% | −14% [−9% to −14%] | −25% to −30% |
| | E | unchanged | unsteady | unsteady | unsteady (7.8 ns once, 101 ns once; 6.0 when quiet) |
| Memory latency (256 MB) | S, P | −4% to −1% [+1%] | −4% to 0 [+2%] | −17% to −20% | −24% to −27% |
| | E | −45% in 2 of 3 invocations | −45% in 1 of 2 invocations | −14% | −20% |
| Reading and copying memory (512 MB) | S, P | −4% to +2% | −8% to +1% | −25% to −33% | −48% to −54% |
| | E | −4% to −10%, unsteady | −3% to −9%, unsteady | −15% | −31% to −40% |
| SpMV in memory | all | −1% to −6% | −1% to −5% | −17% to −24% | −24% to −33% |
| Two S threads reading memory together | S | no valid samples | none | none | none |

- **Results in cycles from within the core are hardly affected**, 2% at most. Measured by time, S is 5%–13% slower, and all of that is the clock: of the three quiet invocations, two ran at 4.79 GHz and one at 4.58; with computation in the background it was 4.54 (1 thread) and 4.48 (4 threads), with memory reads in the background 4.2–4.5. Compared with the invocation at 4.58 GHz, computation in the background makes it only 1%–3% slower.
- **What is affected is what is shared**: memory bandwidth and latency, L2, and the path on which the SME unit reads its data. Background threads that read memory have the largest effect; two of them take away half the bandwidth.
- **The framework cannot detect this kind of effect**: in most cases in the table the status is still `ok`. Only tests with several threads that need all cores of a tier end up without valid samples. So programs that read or write a lot of memory have to be closed for formal measurements.
- The memory latency of E has a second state, about 167 ns (normally 91): it appeared in 3 of the 5 invocations with a computing load in the background, each time with the status `ok`; it was not seen on a quiet machine or with memory reads in the background.
- On P, the dot in L2 is actually a fifth faster with 4 computing threads in the background; it lands in the faster of its states (see the open questions in the results of the second round).

During the formal measurements of the second round the screen was off all the time, and the system load was 1.8 at the start. The numbers differ by less than 5% from those of the quiet machine here: reading memory 98.5 / 94.1 / 41.5 against 103 / 92.6 / 42.4 GB/s, memory latency 86 / 91 / 91 against 84 / 91 / 92 ns, NEON matrix multiplication on S 72 against 75 GFLOPS (clock 4.58 against 4.79 GHz). The exception is the dot in L2 on P, 6.5 against 5.7 elements per nanosecond; it has several states anyway.

## 23. Hardware events cannot be counted on this system

The hardware event counters could check directly what the results only infer from times, such as where a load gets its data or how many branches are mispredicted. The private frameworks kperf and kperfdata give access to them, for root only. With the user's consent this was tried on macOS 27.0 (26A8425):

- Root may take the counters (`kpc_force_all_ctrs_set`), and an empty configuration is accepted.
- Every real event is refused with "Operation not permitted": all 134 configurable events of the system's own table for this chip (`/usr/share/kpep`), counted in user code only as well as in user and kernel code.
- `kern.cpc.secure` is 1. According to Apple's published kernel sources, the kernel then admits only events on a list of its own; on this system that list appears to be empty for this chip (inferred).

So the counts are not available without lowering the security settings of the system, which was not done.
