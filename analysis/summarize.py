#!/usr/bin/env python3
"""Prints the headline number of every test on each core tier, combined over the invocations of m6bench.

    analysis/summarize.py [--all] [RUN_DIR ...]      default: the newest directory under results/
    --all   also show for every number the lowest and highest invocation, how many of them it rests on, and the cpus
"""
import pathlib
import re
import statistics
import sys

from results import NOTES, load, missing_tiers

ROOT = pathlib.Path(__file__).resolve().parent.parent
TIERS = "SPE"
MARKS = {"failed": "!", "short": "<", "slowed": "%", "mismatch": "#", "partial": "*", "unsteady": "~", "varies": "?",
         "few": "'"}


def ranges(numbers):
    """[6, 7, 8, 10] -> '6-8,10'"""
    out, numbers = [], sorted(numbers)
    while numbers:
        end = 0
        while end + 1 < len(numbers) and numbers[end + 1] == numbers[end] + 1:
            end += 1
        out.append(str(numbers[0]) if end == 0 else f"{numbers[0]}-{numbers[end]}")
        numbers = numbers[end + 1:]
    return ",".join(out)


def natural(name):
    """Sort key that puts loop_4 before loop_12."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def cell(combined, full, digits=3):
    if combined is None:
        return ""
    if combined.value is None:
        return "-" + MARKS[combined.status]
    text = f"{combined.headline:.{digits}f}"
    if full and len(combined.values) > 1:
        ends = sorted(1 / v if combined.metric == "ops_per_cycle" and not combined.team else v
                      for v in (combined.low, combined.high))
        text += f" [{ends[0]:.{digits}f},{ends[1]:.{digits}f}] {len(combined.values)}/{len(combined.records)}"
        text += f" cpu {ranges(combined.cpus)}" if combined.cpus else ""
    return text + MARKS.get(combined.status, "")


def print_table(rows, columns, cells, first):
    """rows: {row: label of its unit}; cells: {(row, column): text}."""
    names = sorted(rows, key=lambda r: natural(r if isinstance(r, str) else " ".join(r)))
    text = {r: r if isinstance(r, str) else "  ".join(r) for r in names}
    wide = max([len(t) for t in text.values()] + [len(first)]) + 2
    unit = max(len(u) for u in rows.values()) + 2
    width = max([len(c) for c in cells.values()] + [7]) + 2
    print(f"\n{first:<{wide}}{'unit':<{unit}}" + "".join(f"{str(c):>{width}}" for c in columns))
    for r in names:
        print(f"{text[r]:<{wide}}{rows[r]:<{unit}}" + "".join(f"{cells.get((r, c), ''):>{width}}" for c in columns))


def main():
    full = "--all" in sys.argv[1:]
    run_dirs = [pathlib.Path(a) for a in sys.argv[1:] if a != "--all"]
    if not run_dirs:
        candidates = sorted(p for p in (ROOT / "results").glob("*") if (p / "results.jsonl").is_file())
        if not candidates:
            sys.exit("summarize.py: no run directory under results/")
        run_dirs = [candidates[-1]]
    try:
        runs, single, teams = load(run_dirs)
    except ValueError as problem:
        sys.exit(f"summarize.py: {problem}")
    if not runs:
        sys.exit("summarize.py: no records")
    print(f"{', '.join(d.name for d in run_dirs)}: {runs[0]['chip']}, {runs[0]['model']}, macOS {runs[0]['os_version']} "
          f"({runs[0]['os_build']})\n")
    for d in run_dirs:
        for line in missing_tiers(d):
            print(f"WARNING {line}")

    tiers = [t for t in TIERS if any(key[1] == t for key in single)]
    if tiers:
        print(f"{'tier':<5}{'cpus':<8}{'GHz':>7}  {'placement':<36}{'invocations':>11}{'tests':>7}{'not ok':>8}")
    for tier in tiers:
        of_tier = [r for r in runs if r["tier"] == tier]
        mine = [c for (_, t), c in single.items() if t == tier]
        ghz = [r["freq_ghz"] for c in mine for r in c.records if r["freq_ghz"] is not None]
        placement = of_tier[0]["qos"] + (f" + {of_tier[0]['spinners']} busy threads" if of_tier[0]["spinners"] else "")
        print(f"{tier:<5}{ranges(of_tier[0]['tier_cpus'][tier]):<8}{statistics.median(ghz) if ghz else float('nan'):>7.3f}  "
              f"{placement:<36}{len(of_tier):>11}{len(mine):>7}{sum(c.status != 'ok' for c in mine):>8}")
    limits = sorted({r["max_spread"] for r in runs})
    print(f"\nok = the samples of a test, and its invocations, are at most {' or '.join(f'{100 * x:g}%' for x in limits)} apart")
    if single:
        rows = {test: f"cycles/{c.unit}" if c.metric == "cycles_per_op" else f"{c.unit}/cycle" for (test, _), c in single.items()}
        print_table(rows, tiers, {key: cell(c, full) for key, c in single.items()}, "test")
    if any(c.energy is not None for c in single.values()):
        rows = {test: f"pJ/{c.unit} (W, GHz)" for (test, _), c in single.items() if c.energy is not None}
        cells = {key: f"{c.energy:.1f} ({c.power:.2f}, {c.energy_ghz:.2f})" + ("" if c.energy_range[1] - c.energy_range[0] <= 0.1 * c.energy else "?")
                 for key, c in single.items() if c.energy is not None}
        print_table(rows, tiers, cells, "energy per operation (power); ? = invocations differ by more than 10%")
    if teams:
        rows = {(test, tier): f"{c.unit}/ns" for (test, tier, _), c in teams.items()}
        sizes = sorted({n for _, _, n in teams})
        print_table(rows, sizes, {((test, tier), n): cell(c, full, 2) for (test, tier, n), c in teams.items()},
                    "whole team, by number of threads")
    print()
    for status in {c.status for c in [*single.values(), *teams.values()]} - {"ok"}:
        print(f"{MARKS[status]} {NOTES[status]}")


if __name__ == "__main__":
    main()
