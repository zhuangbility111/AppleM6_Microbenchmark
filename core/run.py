#!/usr/bin/env python3
"""Runs the tests on the requested core tiers and stores the records with a description of the machine.

Each invocation creates one directory results/<local date-time>_<model>[_<tag>]/ with
    results.jsonl   for every start of m6bench a "run" record followed by one "result" record per test
    env.json        machine, OS, power state, load, toolchain and the m6bench arguments of every tier

    core/run.py                                     all tests on S, P and E
    core/run.py --tiers S --filter 'incore.*'       a subset
    core/run.py --tiers PA --threads 1,2,4 --filter 'memory.stream.load_32m'     teams of threads, A = all cores
    core/run.py --tag trial --results-dir DIR       keep a trial run out of results/

m6bench is started --repeats times on every tier, all tiers in turn, because some tests settle at another value
from one start to the next. A number counts only if the invocations agree (analysis/results.py).

A run into results/ is one for the record: it needs committed code (docs/ and results/ do not matter) and a
passing `make check`. Trial runs need neither.
"""
import argparse
import datetime
import json
import pathlib
import platform
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BENCH = ROOT / "build" / "m6bench"
CODE = ("Makefile", "core", "check", "incore", "memory", "kernels", "model", "analysis")  # what can change a number
LEVEL_KEYS = ("name", "physicalcpu", "logicalcpu", "l1icachesize", "l1dcachesize", "l2cachesize", "cpusperl2")


def capture(*cmd):
    """Output of a command, or None when it cannot be run or fails."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
                           timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def sysctl(name, number=False):
    value = capture("/usr/sbin/sysctl", "-n", name)
    if number:
        return int(value) if value and value.isdigit() else None
    return value


def power_state():
    """Power source, battery charge and low-power mode; the battery's identifier is left out on purpose."""
    batt = capture("/usr/bin/pmset", "-g", "batt") or ""
    settings = capture("/usr/bin/pmset", "-g") or ""
    source = re.search(r"drawing from '([^']+)'", batt)
    charge = re.search(r"(\d+)%", batt)
    low = re.search(r"lowpowermode\s+(\d)", settings)
    return {
        "source": source.group(1) if source else None,
        "battery_percent": int(charge.group(1)) if charge else None,
        "low_power_mode": bool(int(low.group(1))) if low else None,
    }


def git_state():
    """The commit, and whether any file that can change a number differs from it."""
    commit = capture("git", "-C", str(ROOT), "rev-parse", "HEAD")
    status = capture("git", "-C", str(ROOT), "status", "--porcelain", "--", *CODE)
    return {"commit": commit, "dirty": bool(status) if status is not None else None}


def environment():
    """Nothing that identifies the user or this particular machine goes in here: no host name, user name,
    serial number or absolute path."""
    levels = []
    for i in range(sysctl("hw.nperflevels", number=True) or 0):
        level = {}
        for key in LEVEL_KEYS:
            level[key] = sysctl(f"hw.perflevel{i}.{key}", number=key != "name")
        levels.append(level)
    therm = capture("/usr/bin/pmset", "-g", "therm") or ""
    compiler = capture("clang", "--version")
    return {
        "chip": sysctl("machdep.cpu.brand_string"),
        "model": sysctl("hw.model"),
        "os_version": sysctl("kern.osproductversion"),
        "os_build": sysctl("kern.osversion"),
        "kernel": sysctl("kern.version"),
        "memory_bytes": sysctl("hw.memsize", number=True),
        "page_bytes": sysctl("hw.pagesize", number=True),
        "cacheline_bytes": sysctl("hw.cachelinesize", number=True),
        "perf_levels": levels,
        "power": power_state(),
        "thermal": [line.replace("Note: ", "").strip() for line in therm.splitlines() if line.strip()],
        "load_average": [float(x) for x in re.findall(r"[\d.]+", sysctl("vm.loadavg") or "")],
        "compiler": compiler.splitlines()[0] if compiler else None,
        "python": platform.python_version(),
        "git": git_state(),
    }


def main():
    ap = argparse.ArgumentParser(description="Run the m6bench tests on the given core tiers and store the results.")
    ap.add_argument("--tiers", default="SPE",
                    help="tiers to measure, in this order; with --threads also A, all cores (default: SPE)")
    ap.add_argument("--filter", default="*", help="shell-style pattern on test names (default: all)")
    ap.add_argument("--repeats", type=int, default=5, help="how often m6bench is started per tier (default: 5)")
    ap.add_argument("--samples", type=int, default=25, help="valid samples per test and start (default: 25)")
    ap.add_argument("--run-ms", type=float, default=1.5, help="target duration of one timed run (default: 1.5)")
    ap.add_argument("--max-spread", type=float, default=0.02,
                    help="how far the samples, and later the invocations, may be apart relative to the value; memory "
                         "beyond the caches needs 0.05 (default: 0.02)")
    ap.add_argument("--backend", choices=("auto", "counters", "refchain"), default="counters",
                    help="auto falls back to the weaker refchain without the counters (default: counters)")
    ap.add_argument("--e-mode", choices=("background", "fill"), default="background",
                    help="how to reach the Efficiency tier (default: background)")
    ap.add_argument("--energy", action="store_true", help="also measure the energy per operation (200 ms per test)")
    ap.add_argument("--threads", help="measure teams of these sizes, e.g. 1,2,4; sizes beyond the number of cores "
                                       "of a tier are left out")
    ap.add_argument("--window-ms", type=float, default=3.0, help="time over which a team counts its work (default: 3)")
    ap.add_argument("--tag", default="", help="short label appended to the directory name")
    ap.add_argument("--results-dir", default=str(ROOT / "results"), help="where to create the run directory")
    args = ap.parse_args()

    tiers = args.tiers.upper()
    if not tiers or any(t not in "SPEA" for t in tiers) or len(set(tiers)) != len(tiers):
        ap.error("--tiers takes each of S, P, E and A at most once")
    if args.repeats < 1:
        ap.error("--repeats must be at least 1")
    if not 0 < args.max_spread <= 0.1:
        ap.error("--max-spread must be above 0 and at most 0.1")
    if "A" in tiers and not args.threads:
        ap.error("tier A (all cores) needs --threads")
    if args.threads and not re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*", args.threads):
        ap.error("--threads takes numbers separated by commas")
    if args.tag and not re.fullmatch(r"[A-Za-z0-9-]+", args.tag):
        ap.error("--tag may contain letters, digits and '-' only")

    for_the_record = pathlib.Path(args.results_dir).resolve() == ROOT / "results"
    if for_the_record:
        git = git_state()
        if not git["commit"] or git["dirty"] is not False:
            sys.exit("run.py: a run into results/ needs committed code; use --results-dir for a trial run")
    make = ["make", "-C", str(ROOT), "--no-print-directory"]
    if for_the_record and subprocess.call(make + ["clean"]) != 0:
        sys.exit("run.py: cannot remove the old build")
    if subprocess.call(make) != 0:
        sys.exit("run.py: the build failed")
    if for_the_record and subprocess.call(make + ["check"]) != 0:
        sys.exit("run.py: the self-check of the framework failed; no run for the record")

    env = environment()
    now = datetime.datetime.now().astimezone()
    model = re.sub(r"[^a-z0-9]+", "-", (env["model"] or "unknown").lower()).strip("-")
    name = "_".join(part for part in (now.strftime("%Y%m%d-%H%M%S"), model, args.tag) if part)
    out_dir = pathlib.Path(args.results_dir) / name
    out_dir.mkdir(parents=True)
    env["run_id"] = name
    env["started_local"] = now.isoformat(timespec="seconds")

    power = env["power"]
    if power["source"] and power["source"] != "AC Power":
        print(f"run.py: warning: running on {power['source']}; results for the record need AC power", file=sys.stderr)
    if power["low_power_mode"]:
        print("run.py: warning: low-power mode is on; results for the record need it off", file=sys.stderr)

    options = ["--filter", args.filter, "--samples", str(args.samples), "--run-ms", str(args.run_ms), "--max-spread", str(args.max_spread),
               "--backend", args.backend, "--e-mode", args.e_mode]
    if args.energy:
        options.append("--energy")
    env["m6bench_options"] = options
    env["repeats"] = args.repeats
    env["runs"] = []

    def save_env():
        with open(out_dir / "env.json", "w") as f:
            json.dump(env, f, indent=2)
            f.write("\n")

    save_env()  # at the start, so that a run that is cut short still says where it comes from
    cores = {level["name"][0]: level["logicalcpu"] for level in env["perf_levels"]}
    cores["A"] = sum(cores.values())
    for invocation in range(1, args.repeats + 1):
        for tier in tiers:
            team = []
            if args.threads:
                sizes = [n for n in args.threads.split(",") if int(n) <= cores.get(tier, 0)]
                if not sizes:
                    continue
                team = ["--threads", ",".join(sizes), "--window-ms", str(args.window_ms)]
            status = subprocess.call([str(BENCH), "--tier", tier, *options, *team, "--run-id", name, "--invocation",
                                      str(invocation), "--out", str(out_dir / "results.jsonl")])
            env["runs"].append({"tier": tier, "invocation": invocation, "team_options": team, "exit_status": status})
            save_env()

    print(f"\nresults: {out_dir}", flush=True)
    subprocess.call([sys.executable, str(ROOT / "analysis" / "summarize.py"), str(out_dir)])
    sys.exit(0 if all(r["exit_status"] == 0 for r in env["runs"]) else 1)


if __name__ == "__main__":
    main()
