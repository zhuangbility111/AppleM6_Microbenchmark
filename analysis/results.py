"""Reads run directories and decides which numbers may be used.

core/run.py starts m6bench several times per tier, because a test can settle at different values from one start
to the next (which core of the tier it got, how the memory lies). A number is the median over the invocations that
are ok on their own, and it is only "ok" if there are enough of them, they agree with each other, and no other
invocation shows a second value: an unsteady one that spreads to elsewhere counts as a disagreement. Invocations
that failed for reasons that have nothing to do with the value (slowed, mismatch, ...) are left out.
"""
import json
import pathlib
import statistics

MIN_INVOCATIONS = 3  # that are ok on their own
# How far the invocations may be apart: as far as the samples of one of them, the max_spread of its run record.
# What makes a number unusable, most serious first. The first five come from m6bench (core/core.h).
SEVERITY = ("failed", "short", "slowed", "mismatch", "partial", "unsteady", "varies", "few", "ok")
NOTES = {
    "failed": "too few valid samples or a failed setup",
    "short": "the timed runs were too short",
    "slowed": "something slowed the core down while it was measured",
    "mismatch": "the kernel did not execute the declared number of instructions",
    "partial": "fewer valid samples than requested",
    "unsteady": "the samples of an invocation spread widely",
    "varies": "the invocations do not agree with each other",
    "few": f"fewer than {MIN_INVOCATIONS} usable invocations",
}


class Combined:
    """One test on one tier (and team size) over all invocations."""

    def __init__(self, records, limit):
        self.records = records
        self.metric = records[0]["metric"]
        self.unit = records[0]["unit"]
        self.team = records[0]["type"] == "team"
        good = [r for r in records if r["status"] == "ok"]
        self.good = len(good)
        # An unsteady test still has a median that shows the trend; the others have no number worth showing.
        shown = good or [r for r in records if r["status"] == "unsteady"]
        self.values = [self._value(r) for r in shown]
        self.value = statistics.median(self.values) if self.values else None
        self.low, self.high = (min(self.values), max(self.values)) if self.values else (None, None)
        if good:
            limit *= self.value
            agree = self.high - self.low <= limit and not any(
                abs(self._stats(r)[k] - self.value) > limit
                for r in records if r["status"] == "unsteady" for k in ("median", "q1", "q3"))
            self.status = "varies" if not agree else "ok" if len(good) >= MIN_INVOCATIONS else "few"
        else:
            found = {r["status"] for r in records}
            self.status = next(s for s in SEVERITY if s in found)
        # Energy is a second quantity of the same records. It is given only for tests that are ok: an unsteady invocation
        # has none, so that a second state of the test would go unnoticed.
        measured = [r for r in good if r.get("energy_pj_per_op") is not None] if self.status == "ok" else []
        enough = len(measured) >= MIN_INVOCATIONS
        energy = [r["energy_pj_per_op"] for r in measured]
        self.energy = statistics.median(energy) if enough else None
        self.energy_range = (min(energy), max(energy)) if enough else None
        self.power = statistics.median(r["power_w"] for r in measured) if enough else None
        self.energy_ghz = statistics.median(r["energy_ghz"] for r in measured) if enough else None

    def _stats(self, rec):
        """Statistics of the cycles per operation, or of the operations per ns of a team."""
        return rec["ops_per_ns" if self.team else "cycles_per_op"]

    def _value(self, rec):
        return self._stats(rec)["median"]

    @property
    def cpus(self):
        """The cpus the usable samples ran on."""
        return sorted({int(cpu) for r in self.records if r["status"] == "ok" for cpu in r.get("cpus", {})})

    @property
    def ns(self):
        """Time per operation: the median over the invocations that also give the value; None for teams."""
        times = [r["ns_per_op"] for r in self.records if not self.team and r.get("ns_per_op")
                 and r["status"] == ("ok" if self.good else "unsteady")]
        return statistics.median(times) if times else None

    @property
    def headline(self):
        """The number the test is about: cycles per operation, or operations per cycle (per ns for teams)."""
        if self.value is None:
            return None
        return self.value if self.team or self.metric == "cycles_per_op" else 1.0 / self.value


SETTINGS = ("backend", "e_mode", "run_ms", "window_ms", "max_spread", "warm_ms_per_mib", "warm_ms_max")


def load(run_dirs):
    """Returns ([run records], {(test, tier): Combined}, {(test, tier, threads): Combined}) of all given directories.
    Raises ValueError if they contain the same test measured with different settings."""
    runs, single, teams, settings, seen = [], {}, {}, None, {}
    for run_dir in run_dirs:
        with open(pathlib.Path(run_dir) / "results.jsonl") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec["type"] == "run":
                    if "max_spread" not in rec:
                        raise ValueError(f"{pathlib.Path(run_dir).name} was written by an early version of the framework "
                                         f"(schema {rec.get('schema')}) and cannot be read any more")
                    runs.append(rec)
                    settings = {k: rec.get(k) for k in SETTINGS}
                    continue
                if rec["type"] not in ("result", "team"):
                    continue
                key = (rec["test"], rec["tier"]) + ((rec["threads"],) if rec["type"] == "team" else ())
                (teams if rec["type"] == "team" else single).setdefault(key, []).append(rec)
                if seen.setdefault(key, settings) != settings:
                    raise ValueError(f"{' '.join(map(str, key))} was measured with different settings: {seen[key]} and {settings}")
    combine = {key: Combined(records, seen[key]["max_spread"]) for key, records in [*single.items(), *teams.items()]}
    return runs, {k: combine[k] for k in single}, {k: combine[k] for k in teams}


def missing_tiers(run_dir):
    """What run.py asked for but m6bench did not deliver, according to env.json."""
    try:
        with open(pathlib.Path(run_dir) / "env.json") as f:
            asked = json.load(f)["runs"]
    except (OSError, ValueError, KeyError):
        return []
    return [f"tier {r['tier']}, invocation {r.get('invocation', 1)}: m6bench ended with exit status {r['exit_status']}, "
            "results are missing" for r in asked if r["exit_status"] not in (0, 1)]
