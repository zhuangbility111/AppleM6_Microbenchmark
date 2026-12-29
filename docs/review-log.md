# Review log

The rules are in `CLAUDE.md`, section "Review and corroboration". The commit ids in this file are those after the history was cleaned up before the push; `results/README.md` maps them to the old ones. The raw data of the first round is not in the repository. Each review gets one entry: date, scope, number of findings, and the resolution of each finding.

## 2026-12-29, review 1: framework (code review)

- **Scope**: `core/`, `check/`, the three tests and the setup that were in `incore/` at the time, `analysis/summarize.py`, `Makefile`, `docs/framework.md`. The reviewer was an agent with a fresh context and got a copy without earlier results and notes.
- **Outcome of the first pass**: not passed. 5 findings of severity A (wrong numbers are produced or accepted), 6 of severity B (not robust, or misleading), 3 of severity C, and 3 suspicions.

| No. | Finding | Verification | Resolution |
|---|---|---|---|
| A1 | The clock is read between the two reads of the counters; on S and P this occasionally adds more than ten thousand cycles | Reproduced with a program of our own: on S the median excess is 16894 against 3579 | Valid. The clock reads were moved outside. This does not explain the deviation of 0.06% on S, which is still there after the move |
| A2 | When other processes keep starting child processes, E runs 1–4% slower, yet the samples still count as valid | Reproduced: 1 process 1.07%, 4 processes 3.3% | Valid. The reference chain now runs beside every sample; if it is off by more than 0.3%, the result is marked `slowed` and measured again. The threshold of the self-check is tightened to 0.3% as well |
| A3 | When a run is too short, the number is wrong but the status is still `ok` | The logic holds | The fixed cost of sampling is subtracted; an actual duration below 0.1 ms is marked `short`; `--run-ms` is at least 0.2. The suggestion to measure the sampling cost with an empty kernel was not followed, because that would subtract too much; a very short reference chain is used instead |
| A4 | `ldr_lat_rand` is the latency "to the next address" and does not represent the path in SpMV | Reproduced: 4 cycles with an index, about 4.5 cycles to an `add` | Valid. Description changed, three tests added |
| A5 | `make` can leave stale code behind | The logic holds; verified after the fix that deleting a file or changing an option triggers a rebuild | The build now depends on the Makefile, the headers and the list of source files; formal runs compile from scratch |
| B1 | The generator lets through upper case, `bne`, `.inst` and the like, which can destroy registers of the caller | The logic holds | Matching now ignores case, branch aliases were added, `.inst` is forbidden; kernels are called through a wrapper that saves all registers; time limit of 300 s per test |
| B2 | A failed setup, or a self-check that fails on one tier, does not show in the summary | The logic holds | Failures are recorded too; the summary reports missing tiers; the exit status for `partial` is no longer 0 |
| B3 | A bimodal distribution is still `ok` | The logic holds | An interquartile range above 2% is marked `unsteady` |
| B4 | On E, the tolerance of the self-check for the length of a run is too wide | Valid | Now a lower and an upper limit; `fill` mode added to the self-check |
| B5 | `ldrq_ind` is only the best case, with neighboring addresses | Reproduced: with a distance of 256 bytes all three tiers drop to 1 load per cycle | Description changed; tests with different distances and with several arrays side by side added |
| B6 | In a long loop body, a count that is off by a few instructions goes unnoticed | Valid | Now an absolute tolerance of 100 instructions; the self-check verifies that in a body of 256 an error of 1 is noticed |
| C1–C3 | The description of `pipe.nop`, the description of the calibration, the precision of the raw values | Valid | Fixed |

Suspicions: the effect of buffer alignment is covered by the new tests with several arrays; the possibility that the system cleans up the lock file is not dealt with (a run is far shorter than the interval between cleanups); the path on which `tune()` ended early when disturbed has been removed.

**First re-review (same reviewer, scope extended by the newly written `core/team.c` and `core/call_arm64.s`, streaming mode, `verify`, and the extended self-check)**: not passed. 2 findings of severity A, 5 of severity B, 4 of severity C. The findings of the previous round were confirmed as fixed except for a few loose ends. Both sides agree that the deviation of 0.06% on S has nothing to do with the clock.

| No. | Finding | Verification | Resolution |
|---|---|---|---|
| A1 | Each invocation is steady in itself, but different invocations can be 5%–300% apart | Reproduced; it also turned out that integer operations on S have several self-sustaining states (3.0 / 3.6 / 5.6 adds per cycle) | Valid. 5 invocations per tier; the result is `ok` only if they agree, otherwise `varies` |
| A2 | Measuring an `unsteady` test again amounts to picking results | The logic holds | No longer measured again |
| B1 | E occasionally reports a false `mismatch` | Valid | `slowed` is now checked first; `mismatch` is measured again too, and counts only if it recurs |
| B2 | Multi-threaded results have no limit on their spread | Valid | An interquartile range above 5% is marked `unsteady` |
| B3 | The chunks that are counted are not necessarily all done with the full team present | The logic holds | The window opens only after every thread has finished its first chunk; validity is judged over the whole time |
| B4 | Only the first 256 runs of the reference chain are recorded | Valid | Only the reference values that belong to valid samples are kept |
| B5 | In multi-threaded mode a failed setup leaves no record | Valid | A `failed` record is written |
| C | `auto` falls back to the weaker backend when the machine is busy; `b.first` and the like are not recognized as branches; the self-check passes even when there is no kernel to verify; stale build output when a file is deleted within the same second | Valid | The first three are fixed; the last is not, since formal runs compile from scratch and are not affected |

Suspicions: the time limit per test is raised to 900 s; the disturbing process in the self-check now runs a finite loop.

**Second re-review (same reviewer)**: not passed, with only 1 finding of severity A, 0 of severity B, 3 of severity C and 1 suspicion left.

| No. | Finding | Resolution |
|---|---|---|
| A1 | When invocations are combined, the `unsteady` ones are dropped, so that a test with two states still shows as `ok` | Valid. If the median or a quartile of an `unsteady` invocation differs from the combined value by more than the limit, the result is marked `varies` |
| C | Results with different settings are combined; one cannot see which cpus were used; stale build output when a file is deleted within the same second | The first two are fixed (different settings raise an error; `--all` lists the number of invocations and the cpus); the third stays as it is |
| Suspicion | An interrupted run loses `env.json` | Now written at the very beginning and updated after every invocation |

**Third re-review (same reviewer, with the energy measurement and the plotting script added)**: the framework part passed; the energy table has 1 finding of severity B and 4 of severity C.

| No. | Finding | Resolution |
|---|---|---|
| B1 | The energy table does not mark tests that the framework itself has rejected | Valid. Energy is given only for tests that are `ok` after the invocations are combined |
| C | The clock frequency during the energy run is not recorded; the vertical axis of the latency plot is fixed; `plot.py` is not executable; `env.json` does not record the number of repeats | All four fixed |

**Fourth re-review**: **passed**. 6 findings of severity C, 5 of them fixed (the summary table states the limit on the spread, which is capped at 10%; duplicate labels are rejected; no limit is set when the memory size is unknown; results in an old format get a clear message; the plots state the mode used on E). What the `Makefile` does with files deleted within the same second stays as it is.

## 2026-12-29, review 2: tests of stages 1 and 2 (code review)

- **Scope**: all tests and setup functions that were in `incore/` and `memory/` at the time. The reviewer was another agent with a fresh context.
- **Outcome of the first pass**: not passed. 9 findings of severity A, 9 of severity B, 9 of severity C, and 3 suspicions. Most came with a control experiment that "changes only one thing".

| No. | Finding | Resolution |
|---|---|---|
| A1 | The integer rate on S depends on the operand registers: when all operations read the same two constants, written by `mov #n`, it is low and unsteady | Valid, reproduced. Now 10 source registers, written by adds. The same cause also explains why `fmla` becomes slower at K≥22 (all operations share the same two factors); corrected along with it. One control test is kept for each |
| A2 | `window.mixed` does not measure the capacity of the reorder buffer | Valid. Now three mixtures, taken as a lower bound; the text states that the reorder buffer itself cannot be measured |
| A3 | For the memory structures, the `late` method also counts the queues in front of them | Valid. Both long operations now begin with a load whose value the divisions use, and the results agree with `miss` |
| A4 | The TLB reach holds only for consecutive pages | Valid. Added versions with distances of 8 pages and of 64 pages (1 MiB) |
| A5 | `fwd_x` actually measures the shortcut taken when the store and the load name the same register | Valid. The load now uses another register; the original form is kept as "spill and reload" |
| A6 | The SME store rate is an artifact of rewriting the same 1 KiB again and again | Valid. Moved to `memory/sme.gen.py`, which walks in order through 16 KiB to 512 MiB |
| A7 | `enter_work_leave` does not really wait for the result | Valid. It now reads one result back, and the length of the pause was added as a parameter |
| A8 | A chain of `fmax` on one register partly collapses | Valid. The latency chains now go back and forth between two registers |
| A9 | `pages_16` is value prediction | Valid. Now 15 loads per iteration |
| B1–B9 | TLB misses and L1 misses are mixed up; `paged` is not a latency; a 1:1 mix cannot tell whether units are shared; the description of the `old` tests; the argument about write allocation; on E, writes beyond L2 have two rates; `csel`; the distance between the pointers with post-index addressing; stores to scattered addresses | All valid, all fixed: added `dense`, `sparse`, 2:1 and 3:1 mixes, multi-threaded runs to decide on write allocation, `csinc`, `stride_128` and others |
| C | Finer sampling steps, wording, loop alignment and the like | Fixed |

In addition, found and corrected on our own: when the bandwidth tests advance by 256 bytes per pass of the loop, writes on S and P are up to 2.4 times slower, so they now advance by 128 bytes. Multi-threaded bandwidth is now measured with arrays of 128 MiB, because arrays of 32 MiB partly hit the caches.

**First re-review**: of the 18 findings above, 16 are closed, A9 and B2 are not. New problems and these two together make 4 findings of severity A and 4 of severity B.

| No. | Finding | Resolution |
|---|---|---|
| A1 | The data of `sparse_*` does not in fact leave L2 | Valid. Now 16 lines of every page are used, sizes are labeled by the number of bytes used, and they go up to 64 MiB |
| A2 | `knee()` finds the jump in the wrong place | Valid. The limit for the jump is now 0.4 times the duration of one long operation, searched for within a short distance; the jump is located in each invocation separately, and the median is taken |
| A3 | The row lengths of `rows_random_N` come in complementary pairs, which the predictor can exploit | Valid. The order is now shuffled; same change in `kernels/setup.c` |
| A4 | `pages_5_by_64` is value prediction again | Valid. Now 13 loads per iteration |
| B1 | The pause of `visit_after_N` begins before the result has arrived | Valid. The pause now starts from the result that is read back |
| B2 | The extra cycles of `pages_N` on P come from the position within the page | Valid. Now uses the layout given by the reviewer |
| B3 | `gather_64k` actually measures address generation | Valid. Removed |
| B4 | On P and E, `*_lat_fill_7` and `_8` actually measure a rate | Valid. Now only up to 5 |

**Second re-review**: all 8 findings closed; the new changes brought another 2 findings of severity A and 2 of severity B.

| No. | Finding | Resolution |
|---|---|---|
| A1 | On P, `load_streams_4_128m` and `_8_128m` actually measure the effect of the distance between the streams | Valid. The distance in pages modulo 64 is now 40; another group of tests was added that measures only the effect of the distance |
| A2 | `slots_fmla` actually measures a latency | Valid (already replaced before delivery by `fmadd` without dependencies) |
| B1 | With one pointer per line, the capacities of L1 and of the private L2 on S appear twice as large | Valid. Rings smaller than 4 MiB now have two pointers per line |
| B2 | `dense_N` uses only half of the L1 sets | Valid. Now uses the layout given by the reviewer |
| Risk | Running the 512 MiB tests with several threads exhausts the memory | Valid. `m6_scratch_alloc` now has an upper limit: a third of the physical memory |

**Third re-review**: all of the above closed; 1 finding of severity B. The reviewer stated that once it is handled as below, nothing of severity A or B is left and no further testing is needed.

| No. | Finding | Resolution |
|---|---|---|
| B1 | The result of the new `load_4_streams_apart_*` depends on which tests ran before it in the same process; a formal run would wrongly report that "the distance does no harm" | Valid. This group of tests is deleted; the phenomenon is recorded as an open question, together with the reviewer's data |
| C | The scheduler capacity derived from FMA chains is an effective value; on E the end of a short loop has a cost, too; when the memory limit is exceeded, the whole process exits | The text is changed for the first two; the last stays as it is, since all combinations in formal runs are within the limit |

## 2026-12-29, review 3: kernels and model (code review)

- **Scope**: `kernels/`, `model/`, `memory/mlp.gen.py`, `memory/stream.gen.py`. The reviewer was a third agent with a fresh context.
- **Outcome of the first pass**: not passed. 4 findings of severity A, 12 of severity B, 4 of severity C, and 4 suspicions.

| No. | Finding | Resolution |
|---|---|---|
| A1 | `load_streams_K` actually measures conflicts in the L1 sets | Valid. The streams are now offset by another 5 lines |
| A2 | The random accesses of SpMV are charged at the cost of a pure gather, which is too low | Valid. Added a test with "two L1 loads beside every random access", which the model now uses |
| A3 | Writing back a line that has been read is charged as a new write; the costs of reading and writing do not simply add up | Valid. Added the `update` tests; the cost of a new write is now obtained as `copy` minus `load` |
| A4 | On S, the number of misses that overlap depends on bit 6 of the address; with all pointers at the start of a line the measurement is incomplete | Valid. The pointers are now at irregular positions within the lines |
| B1 | `predict.py` crashes as soon as one item of the data is missing | Valid. Rewritten; it now says what is missing |
| B2 | `fma_rate` draws on results of the kernels and is not a pure prediction | Valid. After the cause of the slowdown at K≥22 was found and the test corrected, this rule was deleted |
| B3 | Some of the "two methods" are not independent | Valid. For the L2 latency only one is kept, marked uncorroborated; for the memory latency the second is now the baseline of the window tests |
| B4 | The detection of the knee can step across missing points or take noise for a knee | Valid. The distance and the height of the jump are now constrained, and the search is done in each invocation separately |
| B5 | Doubtful parameters silently affect the predictions | Valid. Each of them is now marked |
| B6 | Some of the "upper bounds" are not upper bounds | Valid. Each resource is now summed over the whole kernel before the maximum is taken; the slowdown for reading several streams applies only to arrays with the same row pitch |
| B7 | The overlap in SpMV with long rows on S cannot be explained | Valid. Three groups of tests added (FMA chains one behind the other, loads behind divisions, the ends of rows of fixed length), and the model now uses a simulation; this explains P and E, while part of it remains unexplained on S and is listed as an open question |
| B8 | S has a private L2; 1 MiB of data is not in the shared L2 | Valid. The kernels and parameters for L2 were changed to 2–4 MiB |
| B9 | Three planes of a large three-dimensional grid do not fit into L1 | Valid. Layer condition added to the model |
| B10 | Grids whose row pitch is a power of 2 are 3–8% slower | Valid. The row pitch is now an odd number of lines |
| B11 | The inner loops are not aligned, which leaves 10–18% of the result to chance | Valid. The generator now starts the innermost loop on a 64-byte boundary |
| B12 | The hand-written version is not an upper bound for the compiled version | Valid. The stencils no longer load the same data repeatedly; the description now states that the hand-written version is there so that the instruction sequence is known |
| C | `cmp` does not take an integer register; `ldp q` and others take two places in the pipeline; `stp q` on E; `gather_64k` | Fixed; added `pipe.slots_*`, which measures how many places each instruction takes |

**First re-review** (besides checking the changes, the reviewer ran the model from scratch on short runs of its own): of 16 findings, 14 are closed; A2 is closed only for E, B7 is not closed for S; 1 new finding of severity B and 5 of severity C.

| No. | Finding | Resolution |
|---|---|---|
| A2 | The two accompanying loads of `gather_and_2` write integer registers, so that every random access takes two more of them; the number of overlapping misses on P and S is therefore too low, and the predictions for SpMV are 17–37% too low | Valid. They now write vector registers; every random access takes 3 integer registers, as in SpMV |
| B7 | The model for long rows uses the capacity for branches that are "never taken", but the branch at the end of the loop is taken every time, and far fewer of those can be in flight | Valid. Added `incore.window.taken_*`, which the model now uses. S shows two steps (at about 60 and 116); only the 116 that the method gives is used, 60 is not picked for the sake of a better match; the remaining difference is listed as an open question |
| New B | GEMM on SME is charged at the L2 bandwidth of NEON | Valid (already fixed during the re-review). Kernels in streaming mode use the costs from `memory.sme.*` |
| C1 | When a pass of the loop has several FMAs, the unit of the scheduler capacity is wrong | Valid, fixed |
| C2 | On S, the scheduler capacity derived from the chains is limited by the number of vector registers | Valid, stated in a comment |
| C3 | On P, rows that are 128 bytes apart conflict as well (1.87 against 2.0 loads per cycle) | Valid, not changed; the error of `jacobi2d_l1` on P, about 8%, most likely comes from this; noted in the description of the results |
| C4 | When an entry is missing in a table, a neighboring value is used silently | Valid, fixed |
| C5 | `docs/framework.md` says that only numbers that are `ok` are used; in fact doubtful ones are used too, and marked | Valid, text changed |

After that, `kernels/smevector.gen.py` (dot and triad in streaming mode) and the corresponding part of the model were added and given to the same reviewer for re-review.

**Second re-review**: all earlier findings closed (SpMV with long rows on S is accepted as a documented open question); the new part has 1 finding of severity B and 2 of severity C.

| No. | Finding | Resolution |
|---|---|---|
| B | On E, streaming loads and stores share a data path, so that their times should be added, but the model takes the larger one; `store_32k` on E is sometimes only half as fast, and the agreement for `triad_l1` is a coincidence | Valid. The ratio of the time of `copy` to the times of `load` and `store` gives the degree to which the two run in parallel, and an upper bound for "loads plus stores" was added; the store rate is now taken at 64 KB |
| C1 | triad uses the `fmla` that multiplies by a single vector, whose rate differs from that of multiplying two groups of vectors | Valid. Added the test `fmla_za_vgx4_by_vector_ch_8` |
| C2 | Writing into ZA shares the unit with `fmla`, so that the times should be added | Valid, fixed |

**Third re-review**: **passed**. 2 findings of severity C: `smevector.triad_l2` on E rests on `copy_4m`, which is unsteady; if it still carries a `~` in the formal run, it will not be cited. One sentence in `docs/framework.md` claimed more than the code does; fixed.

With this, `core/`, `check/`, `incore/`, `memory/`, `kernels/`, `analysis/` and `model/` have all passed code review. The first commit was made after that.


## 2026-12-29, review 4: formal results of the first round (conclusion review)

- **Scope**: commit `d314938`, 18 run directories. Three agents with fresh contexts looked at one part each: in-core parameters; memory, multi-threading and energy; SME, kernels and model. They were given the raw results, the test code and `docs/framework.md`, but no conclusions. No measurements were allowed at this stage; whatever needed an experiment was written up as a proposal, and the main agent carried out the proposals one by one.
- **Procedure**: they first derived numbers and explanations independently, which were then compared with the draft. Where the two disagreed, control experiments were done; they are recorded in `docs/notes/2026-12-29-control-experiments.md` ("experiment N" below).

Findings that overturned or corrected the draft:

| Source | Finding | Decision and resolution |
|---|---|---|
| In-core | The "load queue" of 480 / 220 on S and P is most likely the number of entries of the reorder buffer; each entry holds at most 7 instructions and at most one load or store | Valid. Tested with three new fillers: for two of them the prediction matches exactly, the third shows that a branch can share an entry with a load or store (experiment 9). Added to `window.gen.py`, and the model now uses it |
| In-core | There is no evidence on S for the explanation of why floating-point latencies are not whole numbers; how many cycles a result takes to reach a different kind of instruction was not measured | The first half is valid; experiment 10 was added: on all three tiers a result takes 3 cycles to reach a different kind of operation (4 for FMA). Made into a regular test |
| In-core | The cost of a misprediction depends on the assumption that "exactly half are mispredicted" | Valid. Measured again with other probabilities (experiment 11); the conclusion is now a range of 13–17 cycles |
| In-core | For the floating-point scheduler and the number of integer units on S, only a range or a lower bound can be given | Valid, changed accordingly |
| Memory | Rings larger than L2 were measured before they had been walked through once; `random_32m` on P is marked `ok` although it is cold | Valid. The framework now warms up according to the amount of data, and the self-check tests this; the whole memory part was measured again |
| Memory | The tests run in the same order in every invocation, so that agreement between the invocations does not rule out an effect of the preceding test | Valid. From invocation 2 on, the order is shuffled |
| Memory | The rates of writing to memory cluster around two values; giving only one is not enough | Valid (experiment 1), described as two states |
| Memory | "The 1.5 MB L2 on S is private to each core" was never tested | Valid. Measured with two threads: the rate doubles (experiment 14); also included in the formal runs |
| Memory | E has another level of cache beyond L2; the draft says that none can be seen | Valid. It shows clearly after warm-up (experiment 15) |
| Memory | With many threads, the counting window is shorter than a single chunk; in `team-kernels` the clock frequency dropped during the run, so that the single-thread values are too low | Valid. The window is now 15 ms; runs on a single tier are separate from those on all cores and come first |
| Memory | The first-level TLB on P covers only 128 pages (the draft says 160–192 for all three tiers); the further apart the pages are, the fewer it covers | Valid, fixed. Larger page distances were measured as well, from which the numbers of sets and ways of both levels were inferred (experiment 6) |
| Memory | The highest bandwidths cited in the draft carry a `~` or include a part that comes from the caches | Valid; the text now cites a value whose status is `ok`, 151 GB/s (10 threads, reading) |
| Memory | There is no reference for the absolute values of the energy; whether SME is included is unknown | The first half is valid, and the documentation uses the values for comparison only; for the second half experiment 13 was done: SME is included |
| Memory | `memory/README.md` says that the private L2 keeps the two halves of a line apart; the data does not support this | Valid, fixed |
| Kernels | Matrix multiplication on SME has a fixed overhead per tile; the `l1` test updates the same tile again and again, and the column distance in `l2` is 8 KB | Valid (experiment 3). The tests were changed, and two variants added: depth 512, and every column in a page of its own |
| Kernels | Whether SpMV with long rows on S is limited by taken branches or by something else | Experiment 4 supports the former and was made into a regular test; why the limit looks like only about 70 branches is still open |
| Kernels | Whether stores in streaming mode read the line before writing it, or the data path is slow in any case | The former (experiment 2). Added tests and a triad that use `stnt1d` |
| Kernels | Three-dimensional stencil in L2: whether prefetching breaks off at the plane boundaries, or every line has a cost | The latter (experiment 5). The model now uses the measured cost of a written line, which made the errors on S and P larger, not smaller; the mechanism was not found and is listed as an open question |
| Kernels | Streaming-mode dot on data in memory has two states; which tier is faster depends on which invocations are picked | Valid (the last part of experiment 2 rules out the distance between the arrays). The documentation states that there is no conclusion |
| Kernels | With all cores in use, double-precision matrix multiplication on NEON is on a par with SME | Valid, included in the recommendations |
| Kernels | The "data movement" term of the model is not an upper bound for SpMV: the compiled version is even faster than that | Valid, stated in section 7 |

For the remaining numbers, nothing was found that contradicts the draft. There was no disagreement that the user had to decide.

## 2026-12-29, review 5: changes for the second round (code review)

- **Scope**: all changes since `d314938`. Two agents with fresh contexts worked in parallel: one on `core/`, the self-check and `docs/framework.md`, the other on the tests, kernels and model. They were given only the code, the changes and `docs/framework.md`, no numbers and no expectations.
- **Outcome of the first pass**: neither part passed.

**Tests, kernels and model**: 6 findings of severity B, 7 of severity C, all valid and fixed.

| No. | Finding | Resolution |
|---|---|---|
| B1 | Both methods for the reorder buffer have exactly one load in every entry; a load queue of the same size would explain them as well, so they do not corroborate each other | The second now uses "1 load + 7 `nop`", where each group takes two entries |
| B2 | The adds that accompany the random accesses take additional integer registers, so that one cannot tell where the limit comes from | Replaced by adds that write floating-point registers; the reasoning behind the conclusion was rewritten as well |
| B3 | In the walks down a column, the strides of 128 and 512 lines are whole multiples of the page size, which brings in address conflicts | The strides are now odd numbers of lines; 128 and 512 are listed separately, as a case of their own |
| B4 | The description of the matrix multiplication does not state the column distance of C, so that old and new results cannot be told apart | Now stated in `what` |
| B5 | On S, the loop that measures the cost of a written line comes close to the bandwidth limit | Every vector is now loaded 8 times; the cost of a line that is read still comes from the loop with 4 (decided in the re-review according to the actual number of loads in the kernels) |
| B6 | The description names the wrong limiting structure | Changed to "load queue and the reorder buffer" |
| C1–C7 | The rule for entries should read "a load or a store begins a new entry"; in one place the mark for doubtful values is lost; some numbers lack the tier and the date; the private L2 on S does keep the two halves of a line apart | Fixed; a unit test was added for the rule and another for the mark |

First re-review: passed, with 4 suggestions of severity C, which were adopted. Second re-review: **passed**.

**Framework**: 1 finding of severity A, 5 of severity B, 4 of severity C, all valid and fixed.

| No. | Finding | Resolution |
|---|---|---|
| A1 | Loops that write without reading are twice as fast in the first 0.1–0.2 s; with the default number of samples this beginning is what gets measured, yet the status is `ok` | Large arrays are now warmed up too, for at most 0.3 s; the documentation states that what is measured is the sustained speed |
| B1 | On S and P the new self-check does not detect a failing warm-up: the ring does not really become cold, and the second round then overwrites the cold result | The large block of memory is now read once more after it is written, and only one round is measured; with the warm-up removed, the check fails on all three tiers |
| B2 | The warm-up has a cutoff at 96 MiB of allocated memory, but some tests allocate much and walk through little | The cutoff is gone; instead the warm-up is capped at 0.3 s; tests that miss on purpose declare in their setup that they are not warmed up |
| B3 | On E in `background` mode, 3 ms per MiB is not enough for two passes | Now 6 ms |
| B4 | The upper limit for warming up again is in fact 10 times the wanted time, so that one test on E takes several seconds longer | Now 3 times; bringing the data back takes at most 10 ms each time |
| B5 | Results with different warm-up rules are combined silently | The rules are written into the `run` record; combining results with different rules is refused |
| C1–C4 | The time recorded is the planned one, not the actual one; the differences for multi-threading and `refchain` are not stated | Fixed |

First re-review: the framework part passed, but it turned out that the speed of a compiled kernel changes with its address in the program (SpMV on S: 1.42 against 0.93), which does not show because every invocation uses the same program. The kernels are now compiled with `-falign-functions=64`; a unit test that did not in fact test its target was corrected as well. Second re-review: **passed**. This was followed by commit `ef2064a`, on which the second round of formal runs was made.

## 2026-12-29, review 6: formal results of the second round (conclusion review)

- **Scope**: commit `ef2064a`, 23 run directories. Again three agents with fresh contexts: in-core parameters; memory and multi-threading; kernels, SME, energy and model. They were given the raw results, the test code and `docs/framework.md`, but no conclusions, and were not allowed to measure.
- **Result**: the main numbers agree with the draft, and there was no disagreement that the user had to decide. For the five questions that an experiment could answer, control experiments were done (`docs/notes/2026-12-29-control-experiments.md`, sections 17–21).

| Source | Finding | Decision and resolution |
|---|---|---|
| In-core | The store queue on E may be off by a factor of two: neighboring 8-byte stores are merged | Valid (experiment 19): about 57 entries, not 110. The documentation is corrected; the filler of the test is to be replaced later |
| In-core, kernels | The 114 taken branches on S do not explain SpMV with long rows: perhaps the limit for conditional taken branches is lower, perhaps post-index loads take more entries | Neither explanation is valid (experiments 17 and 18). Still an open question |
| In-core | On S, the cost of using SME after a pause looks like a fixed time; it may depend on the power state | Valid (experiment 21): while the other S core is busy, it is the same as on P |
| In-core | The lower limit of 1 cycle in `loop_N` comes from the loop counter and says nothing about the rate of taken branches | Valid, text changed; S can handle 2 taken branches per cycle |
| In-core | The organization of the reorder buffer can be inferred: at most 7 instructions per entry, a load or a store begins a new entry, a branch ends one. The reviewer's simulation reproduces the whole curve on this basis and gives 478 / 220 / 152 entries | Accepted. The formal parameter table uses our own method, 475 / 217 / 150 |
| In-core | The two methods "late load" and "cache miss" use the same fillers and cannot prove for each other which resource a step belongs to | Valid; what "corroborated" means here is now stated |
| Memory | The results of `stride_*` could also come from neighboring lines that stayed in L2, so they do not prove that there is stride prefetching | Not valid (experiment 20). The same experiment showed that on S and P prefetching works much less well for strides of 12, 24 and 48 |
| Memory | The several states of L2 on P are mostly a matter of which core the thread lands on | Partly valid: from core to core the bandwidth differs by a tenth and a TLB miss costs 34–46 cycles, the same every time; the three values of `dot` have nothing to do with the core and remain unexplained |
| Memory | There is evidence against "reads the line before writing it" for the slow state of writing to memory | Valid; now stated to be an inference, with the evidence against it listed |
| Memory | The total for 12 threads is a few percentage points too high | Valid; the documentation says "about 150 GB/s" (8 to 12 threads: 148–153) and states the error |
| Memory | The 4 MB ring includes first-level TLB misses; taken directly as the L2 latency, it is too high | Valid; the number after subtracting them is given as well |
| Kernels | The "L1" numbers for SME do not represent a single small call | Valid; an estimate of the break-even length was added |
| Kernels | With their data in L2, NEON streaming kernels are only 0–10% faster than in memory | Valid, written up as a recommendation |
| Kernels | `rows_random_l1` has only 128 rows, and the predictor remembers the row lengths | Valid, stated in the description |
| Kernels | When compute-intensive kernels run on S, the clock frequency drops and the GFLOPS fluctuate | Valid, stated in the description |
| Kernels | The model is not a strict lower bound; some of the parameter tests are designed after the shape of the kernels | Valid, stated in the description of the model |
| Kernels | A few runs started under a high system load of unknown origin | Not valid: at night, with nobody using the computer, the load is just as high after the same tests; the screen was off all the time during this round |
| Kernels | A comment says that a column distance of 8 KiB is 2–3 times slower, but there is no result to support it | Not valid: the comment is about the time to load and store the result tile (about 50 → 137 cycles), see experiment 3 |

**Check of the documentation.** After the documentation was written, two other agents with fresh contexts checked it sentence by sentence against the raw data (one took `docs/results.md`, sections 1–5; the other took sections 6–10, sections 17–22 of the control experiments, the README and the plan). All table cells, about 1,300, were recomputed and found correct. On the text, more than 40 findings were raised; after verification the text was changed for all of them and given back to the two agents for one re-review, and the remaining twenty or so places have been corrected as well. Those that changed conclusions:

| Finding | Resolution |
|---|---|
| The "first step" at 57 taken branches on S is an artifact of the method: on all three tiers, the various fillers all show this small step at half the capacity | Valid, verified with the formal results. The limit on S is 114; the inference drawn from the step was deleted |
| "S and P recognize only strides that are powers of 2" goes too far: 3 and 6 work, too | Valid; now only the strides that were measured are listed |
| `stnt1d` on data in L2 "seems to write the data straight to memory": the fill still reaches 167 GB/s, more than the memory bandwidth | Valid, inference deleted; the number was corrected as well |
| "Ordinary streaming stores read the whole line first" does not hold for E | Valid; kept only for S and P, marked as an inference |
| For triad on data in memory, SME is faster than NEON on E | Valid, added |
| `sum` and `dot` already reach their maximum with 8 accumulators | Valid, recommendation rewritten |
| "Numbers in cycles do not depend on the clock frequency" does not hold for memory | Valid, the instructions for reading the numbers were rewritten |
| With several threads, the clock frequency drops a lot for the stencils | Valid, now stated |
