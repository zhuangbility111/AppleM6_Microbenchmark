# CLAUDE.md

HPC microbenchmarks for the Apple M6: measure HPC kernels, measure the in-core and memory parameters that explain them, and check the explanation by predicting the kernels from the parameters.

Before starting, read `README.md` (goal, scope, machine) and `docs/plan.md` (current stage, pending decisions). Before writing tests or touching the framework, read `docs/framework.md`.

## Common commands

```sh
make                                   # generate and compile build/m6bench
make check                             # self-check of the framework
build/m6bench --list                   # list the test declarations
core/run.py --filter 'incore.*' --tag trial --results-dir <directory outside the project>   # trial run
core/run.py                            # formal run on three tiers, results go to results/
analysis/summarize.py                  # summarize the latest run
```

## How to work

1. **Plan first, then act.** Before adding a new kind of test or changing the framework or the result format, explain the plan in the conversation and get the user's consent. Before starting a stage, list its tests and have the list confirmed. Do not add files to the project in passing while answering a question.
2. **Throwaway things stay out of the project.** Small probe programs and results of trial runs go into the temporary directory of the session; conclusions worth keeping go into `docs/notes/` (with the date in the file name).
3. **These need consent first:** installing software (Homebrew included), using sudo, `git push`, deleting or changing runs in `results/`. `git commit` only after a code review has passed (see "Review and corroboration"); at any other time it needs consent as well.
4. **Only call commands that are known to exist.** This machine has only the Command Line Tools; many developer tools in `/usr/bin` are mere stubs that open the system's installation dialog when called (`dyld_info` is one). Known to work: `clang`, `make`, `git`, `nm`, `python3`, `sysctl`, `pmset`, `ioreg`, `caffeinate`, and the tools in `/opt/homebrew/opt/llvm/bin` (LLVM 23 from Homebrew, installed on 2026-12-29 with the user's consent).
5. **Language.** Reply to the user in Chinese. Everything in the repository is in English: documents (decided by the user on 2026-12-29), code, comments, identifiers, commit messages and result fields.

## Scope

- Every test in `incore/` and `memory/` must state in `explains` which behavior of which HPC kernel it explains. If that cannot be stated, the test does not belong here.
- No measurements that are pure reverse engineering (internals of predictors, side channels and the like), no GPU, no Neural Engine.
- SME (including SME2) is in scope: its tests are in `sme*.gen.py` and are assembled by the clang from Homebrew.
- PMU events cannot be counted: macOS 27 refuses all of them even to root (tried on 2026-12-29 with the user's consent, control experiment 23). Do not lower the security settings of the system for this.

## Key facts about the machine

- Three tiers of cores: S (Super) cpu 6–7, P (Performance) cpu 8–11, E (Efficiency) cpu 0–5. The device tree calls them P, M and E: its P is our S.
- macOS has no thread pinning. Placement relies on QoS and spinner threads, and is a preference, not a guarantee.
- The toolchain is Apple clang 14 (no SME2, no OpenMP), plus LLVM 23 from Homebrew, used only for the SME tests and the second compilation of the kernels.

## Rules for writing tests

- A test is a declaration plus a kernel function; `m6bench` runs all of them. Do not write your own timing loop and do not bypass `core/`.
- Naming, suffixes (`_lat`, `_ind`, `_ch_K`) and register rules are in section 4 of `docs/framework.md`. A test `<group>.<area>.<name>` must be defined in `<group>/<area>.gen.py` or `<group>/<area>.c`.
- `ops` must match the loop body. After a trial run, check `instr_per_iter` in the result: it should be the number of instructions in the loop body plus 2.
- The setup must be deterministic; it gets its memory from `m6_scratch_alloc()`.

## Rules for measuring

Every one of these comes from a mistake that really happened on this machine.

1. **Check the tier for every sample; looking at the cpu number before and after a run is not enough.** About 10% of the 1.5 ms runs on S visited another tier in between, and most of these began and ended on an S core. Formal results use the `counters` backend; results that used `refchain` must say so.
2. **Report in cycles.** Quantities in units of time must come with the clock; on E they are measured with `--e-mode fill`.
3. **Do not measure load latency with a chain whose values can be predicted.** S and P predict load values, and a chain through a pointer that points to itself takes only about 0.5 cycles per load. Use rings in random order.
4. **Count units with independent instructions**, not with several dependent chains, which give too low a number.
5. **A result whose `status` is not `ok` is no basis for a conclusion.** Look for the reason first when `partial` or `failed` appears.
6. **Conditions for formal measurements:** AC power, low-power mode off, unnecessary programs closed. `core/run.py` warns about these and records them in `env.json`.
7. **When a number is not as expected, suspect the test first.** Latencies that are not whole numbers, or results that disagree with published data or with the last run, call for a control experiment. What cannot be explained goes into `docs/notes/` as an open question; do not pick the data that fit, and do not tune parameters until they do.
8. **Keep "measured" and "inferred" apart.** Quote data of others with their source, and separately from the measurements of this project.
9. **A measurement needs the machine to itself.** Only one agent may measure at a time; during formal runs all other agents stop, including compiling and trial runs. Spinner threads would compete for cores, and when something else uses the shared L2 or the memory bandwidth, the samples still pass the tier check although the numbers may already be off.

## Dividing work among agents

- Suited for delegation: reviews (required by the rules anyway), kernels that are independent of each other, looking things up. While a reviewer checks one batch, the next may be written, but not measured.
- Not suited: changes to `core/`, measurements, tracking down anomalies.
- Code written by a subagent has to pass review like any other.

## Review and corroboration

Two invariants:

1. Code that has not passed an independent review does not produce formal results in `results/`.
2. A number that is not corroborated is not written down as a conclusion (parameter tables, model input, statements in documents); if it has to be written down, it is marked "uncorroborated".

Four safeguards, each with its own trigger:

1. **Self-check of the framework, `make check`.** A set of cases with known answers: the statistics functions, one cycle per `add` and 10 instructions per iteration in the reference chain, agreement of the two timing backends, the rules by which the generator refuses code. `core/run.py` runs it before every formal run and refuses to run if it fails.
2. **Code review.** Before a formal run, all code that can affect a number and has changed since the last review goes to an agent with a fresh context (one that does not inherit the conversation). It covers `core/`, the tests and their setup, and the parts of `analysis/` and `model/` that compute something.
3. **Corroboration of results.** For every entry of the parameter table there are either two independent ways of measuring that agree, or one way plus a check at the level of a kernel; otherwise the table marks it "uncorroborated".
4. **Conclusion review.** Before a batch of results becomes conclusions, the raw results and the test code go to another agent with a fresh context, which derives numbers and explanations on its own and looks for other explanations in particular. Where it disagrees with existing conclusions, control experiments decide.

Comparing the predictions of `model/` with the measurements is the last safeguard beyond these four.

The brief for a reviewer:

- It gets the code and `docs/framework.md`, for a conclusion review also the raw results. It gets no expected values and no existing conclusions.
- It gets a copy with nothing but this material, in a temporary directory. `README.md`, `docs/plan.md` and `docs/notes/` contain earlier numbers and are left out of the copy, and the brief says not to read them in the project directory.
- It may compile, run and write tests, but only in the temporary directory, never in the project directory. Everything above that needs consent needs it here too, and the brief says so.
- Every finding must come with a reproducible failure scenario: which input or state gives which wrong result. For every test it answers the question "does it measure what `what` says?".

Dealing with findings:

- Verify every finding first: if it is valid, fix it and repeat the measurements it affects; if not, write down why. A finding is a hypothesis, not a verdict.
- **The reviewer decides that a review has passed, not the side that wrote the code.** After the changes, the diff and the answer to every finding go back to the same reviewer; the review has passed only when it confirms that nothing is left.
- Disagreements that no experiment can settle (the author holds a finding to be invalid, the reviewer insists) are reported to the user with the reasons of both sides and not decided alone; until the user has decided, the part concerned is not committed.
- After a code review has passed, commit once locally (authorized by the user on 2026-12-29), without pushing. Formal runs happen only on a committed, clean working tree, so that every result belongs to a reviewed version of the code.
- Every review gets an entry in `docs/review-log.md`: date, scope (files, and commit ids where they exist), number of findings, how each was resolved.
- Skipping any safeguard needs the user's consent first.

No review is needed for documents, trial runs, changes that affect only the display, and throwaway probes. But once a number from a probe is written into a document, it is treated as a conclusion.

Status (2026-12-29): `core/`, all tests, the kernels, `analysis/` and `model/` have passed code review, and the conclusions have passed conclusion review; `docs/review-log.md` has the records. The valid formal results are those of the second round (from `results/20261229-091556` on, commit `ef2064a`), listed in section 10 of `docs/results.md`. The first round (`20261229-051920` to `20261229-064356`) and `20261229-020536_mac18-1_framework-check` have been replaced; they stay on this machine only and are not in git. Commit ids changed when the history was tidied up before the push; `results/README.md` has the old and the new ones.

## Results and documents

- `results/` is append-only; running again creates a new directory.
- Result files and documents must not contain host name, user name, serial number, email address or absolute paths.
- Numbers of this project that are quoted in a document must either be traceable to a run in `results/` (with the name of its directory) or carry their date and origin (such as "pilot phase" or "probe while building the framework").
- When the meaning of a result field changes, increase `M6_SCHEMA` in `core/core.h` by one and update section 6 of `docs/framework.md`.
- New references go into `docs/references/README.md`; third-party PDFs stay on this machine and out of git.
- When the state of a stage changes or a pending decision is made, update `docs/plan.md`.

## Code conventions

- C11 and generated assembly; Python with the standard library only, compatible with 3.9; the Makefile is the only build system. No third-party dependencies and no other build systems.
- Code that depends on the operating system lives only in `core/platform_darwin.c`.
- Compilation stays free of warnings (`-Wall -Wextra`).
