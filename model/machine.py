#!/usr/bin/env python3
"""Turns measurements into the parameters of the machine, one set per core tier.

    model/machine.py RUN_DIR [RUN_DIR ...]      prints the parameter table and writes model/machine.json

Every parameter is derived in one or more ways. It counts as corroborated when two independent ways agree
within the tolerance given here and rest on numbers that are ok over all invocations (analysis/results.py).
Some quantities have no single value, for example because it matters which unit an operation lands on. Such a
number is given all the same, marked as doubtful, and the parameter stays uncorroborated.
"""
import json
import math
import pathlib
import re
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
from results import load  # noqa: E402

TIERS = "SPE"
PER_ENTRY = 7  # instructions in an entry of the reorder buffer


class Missing(Exception):
    """A test this parameter needs has no usable result."""


class Results:
    """All numbers of one tier, looked up by test name; remembers which doubtful ones have been used."""

    def __init__(self, tier, runs):
        _, single, _ = load(runs)
        mine = {test: c for (test, t), c in single.items() if t == tier and c.value is not None}
        self.values = {test: c.value for test, c in mine.items()}
        self.sure = {test for test, c in mine.items() if c.status == "ok"}
        self.doubtful = set()
        self.by_invocation = {}  # invocation -> {test: cycles per operation}
        for test, c in mine.items():
            for r in c.records:
                if r["status"] in ("ok", "unsteady"):
                    self.by_invocation.setdefault((r["run_id"], r["invocation"]), {})[test] = r["cycles_per_op"]["median"]

    def cycles(self, test):
        """Cycles per operation: the median over the invocations."""
        if test not in self.values:
            raise Missing(test)
        if test not in self.sure:
            self.doubtful.add(test)
        return self.values[test]

    def rate(self, test):
        return 1.0 / self.cycles(test)

    def sweep(self, prefix):
        """{N: cycles} of all tests named <prefix><N>; doubtful points do not count as used."""
        out = {int(test[len(prefix):]): value for test, value in self.values.items()
               if test.startswith(prefix) and test[len(prefix):].isdigit()}
        if len(out) < 2:
            raise Missing(prefix + "*")
        return dict(sorted(out.items()))


# beginnings of test names
I, F, L, B, M, W = "incore.int.", "incore.fp.", "incore.ldst.", "incore.branch.", "incore.mix.", "incore.window."
ST, LA, ML = "memory.stream.", "memory.latency.", "memory.mlp."


def knee(curve):
    """The N at which the time of a window test jumps, because the two long operations stop overlapping: where it
    rises most steeply by at least 0.4 of the time of one long operation within a short distance."""
    ns = list(curve)
    one = statistics.median(curve[n] for n in ns[:4])
    best = None
    for i, before in enumerate(ns):
        for after in ns[i + 1:]:
            if after - before > max(16, 0.15 * after):
                break
            rise = curve[after] - curve[before]
            if rise >= 0.4 * one and (best is None or rise / (after - before) > best[0]):
                best = (rise / (after - before), before, after)
    return (best[1] + best[2]) / 2 if best else None


def held(r, kind, chain):
    """How many fillers of this kind the core holds in flight, according to one of the methods (chain: the long operation,
    a regular expression): the median of the jumps found in each invocation; doubtful if these are more than 10% apart."""
    prefix = f"{W}{kind}_{chain}_"
    points, found = re.compile(re.escape(W + kind) + f"_{chain}_(\\d+)"), []
    for values in r.by_invocation.values():
        curve = {int(m[1]): v for test, v in values.items() if (m := points.fullmatch(test))}
        if len(curve) >= 8:
            found.append(knee(dict(sorted(curve.items()))))
    where = [n for n in found if n is not None]
    if not where:
        raise Missing(prefix)
    if len(where) < max(3, len(found)) or max(where) - min(where) > 0.1 * statistics.median(where):
        r.doubtful.add(prefix + "*")
    return statistics.median(where)


def waiting_fmas(r):
    """How many FMAs can wait for their operand, from the time that chains of N dependent FMAs take when they follow
    each other (incore/window.gen.py explains the formula). On S the vector registers, one per FMA until it retires, keep
    the result below about 250 whatever the size of the scheduler."""
    latency, found = r.cycles(F + "fmadd_d_a_lat"), []
    for n in (64, 96, 128, 192, 256):
        shift = r.cycles(f"{W}fma_chains_{n}") / latency  # by how many links two successive chains are apart
        k = max(1, math.ceil(n / shift) - 1)
        found.append(k * n - shift * k * (k + 1) / 2)
    return statistics.median(found)


def fmla_best(r):
    return max(1 / c for c in r.sweep(F + "fmla_v_ch_").values())


def miss_time(r):
    return statistics.median(r.cycles(f"{W}{kind}_miss_{n}") for kind in ("nop", "int", "fp") for n in (16, 32, 48))


def capacity(kind):
    return [("behind late loads", lambda r: held(r, kind, "late")), ("behind cache misses", lambda r: held(r, kind, "miss"))]


# name: (unit, meaning, tolerance, [(how, function of Results), ...]); the first way gives the value
PARAMETERS = {
    "width": ("instr/cycle", "pipeline width", 0.01, [
        ("stream of nops", lambda r: r.rate("incore.pipe.nop") * 1023 / 1024),
        ("growth of the loop time with its length", lambda r: 12 / (r.cycles(B + "loop_28") - r.cycles(B + "loop_16")))]),
    "taken_branches": ("1/cycle", "taken branches", 0.01, [
        ("loop of 4 instructions", lambda r: r.rate(B + "loop_4")), ("loop of 6 instructions", lambda r: r.rate(B + "loop_6"))]),
    "mispredict": ("cycles", "cost of a mispredicted branch", 0.1, [
        ("random against constant direction", lambda r: 2 * (r.cycles(B + "follows_random") - r.cycles(B + "follows_constant")))]),
    "int_add": ("1/cycle", "register adds", 0.12, [
        ("independent adds", lambda r: r.rate(I + "add_rr_ind")),
        ("best mix with nops", lambda r: max(r.rate(t) for t in r.values if t.startswith(I + "add_of")))]),
    "loads": ("1/cycle", "128-bit loads, neighbouring addresses", 0.02, [
        ("128-bit loads", lambda r: r.rate(L + "ldrq_ind")), ("64-bit integer loads", lambda r: r.rate(L + "ldrx_ind"))]),
    "stores": ("1/cycle", "128-bit stores", 0.02, [
        ("128-bit stores", lambda r: r.rate(L + "strq_ind")), ("stores beside FMAs", lambda r: r.rate(M + "fma1_stq1") / 2)]),
    "load_pairs": ("1/cycle", "pair loads of two 128-bit vectors", 0.05, [
        ("pair loads", lambda r: r.rate(L + "ldpq_ind")), ("reading 32 KiB in order", lambda r: r.rate(ST + "load_32k") / 32)]),
    "store_pairs": ("1/cycle", "pair stores of two 128-bit vectors", 0.05, [
        ("pair stores", lambda r: r.rate(L + "stpq_ind")), ("writing 32 KiB in order", lambda r: r.rate(ST + "store_32k") / 32)]),
    "memory_ops": ("1/cycle", "loads and stores together", 0.05, [
        ("2 loads per store", lambda r: r.rate(M + "ldq2_stq1")), ("1 load per store", lambda r: r.rate(M + "ldq1_stq1"))]),
    "fp_ops": ("1/cycle", "vector floating-point operations", 0.02, [
        ("adds", lambda r: r.rate(F + "fadd_v_ind")), ("FMAs with the best number of accumulators", fmla_best)]),
    "fdiv": ("1/cycle", "vector divisions", 0.05, [
        ("double precision", lambda r: r.rate(F + "fdiv_v_ind")), ("single precision", lambda r: r.rate(F + "fdiv_v4s_ind"))]),
    "latency_load_address": ("cycles", "load to the address of the next load", 0.02, [
        ("random ring in L1", lambda r: r.cycles(L + "ldr_lat_rand")),
        ("ring of 32 KiB, all lines", lambda r: r.cycles(LA + "random_32k"))]),
    "latency_load_index": ("cycles", "load to a scaled index", 0.02, [
        ("64-bit indices", lambda r: r.cycles(L + "ldr_idx_lat_rand")), ("32-bit indices", lambda r: r.cycles(L + "ldrsw_idx_lat_rand"))]),
    "latency_fadd": ("cycles", "add chain", 0.05, [
        ("vector", lambda r: r.cycles(F + "fadd_v_lat")), ("scalar", lambda r: r.cycles(F + "fadd_d_lat"))]),
    "latency_fmul": ("cycles", "multiply chain", 0.05, [
        ("vector", lambda r: r.cycles(F + "fmul_v_lat")), ("scalar", lambda r: r.cycles(F + "fmul_d_lat"))]),
    "latency_fma": ("cycles", "FMA chain through the accumulator", 0.05, [
        ("vector, 1 accumulator", lambda r: r.cycles(F + "fmla_v_ch_1")), ("scalar", lambda r: r.cycles(F + "fmadd_d_a_lat"))]),
    # An entry takes up to seven instructions; a load or a store begins a new one (incore/window.gen.py). A load queue of the same
    # size would explain the first way as well, but not the second.
    "reorder_buffer": ("entries", "entries of the reorder buffer", 0.1, [
        ("groups of a load and six nops, one entry each", lambda r: held(r, "load_6_nops", r"div\d+") / PER_ENTRY),
        ("groups of a load and seven nops, two entries each", lambda r: held(r, "load_7_nops", r"div\d+") / 4)]),
    "window": ("instr", "instructions in flight in the best of three mixtures: a lower bound", 0.15, [
        ("behind late loads", lambda r: max(held(r, f"mixed{i}", "late") for i in (1, 2, 3))),
        ("behind cache misses", lambda r: max(held(r, f"mixed{i}", "miss") for i in (1, 2, 3)))]),
    "int_registers": ("entries", "integer results in flight", 0.15, capacity("int")),
    "vector_registers": ("entries", "vector results in flight", 0.15, capacity("fp")),
    # on S and P as many as the reorder buffer has entries, so that their load queue may be larger
    "load_queue": ("entries", "loads in flight behind an unfinished load", 0.15, capacity("load")),
    "store_queue": ("entries", "stores in flight", 0.15, capacity("store")),
    "flag_registers": ("entries", "results of compares in flight", 0.15, capacity("flags")),
    "branches_in_flight": ("entries", "branches in flight that are not taken", 0.15, capacity("branch")),
    "taken_in_flight": ("entries", "taken branches in flight", 0.15, capacity("taken")),
    "int_scheduler": ("entries", "integer operations waiting", 0.2, capacity("wait_int")),
    # The first way gives the effective size for chains of FMAs, which is what the model needs. Not behind late loads,
    # whose divisions wait in the same scheduler.
    "fp_scheduler": ("entries", "floating-point operations waiting", 0.2, [
        ("chains of FMAs", waiting_fmas), ("behind cache misses", lambda r: held(r, "wait_fp", "miss"))]),
    "load_scheduler": ("entries", "loads waiting for their address", 0.2, capacity("wait_load")),
    "latency_near_l2": ("cycles", "random load from 512 KiB (on S the private L2)", 0.1, [
        ("ring over all lines", lambda r: r.cycles(LA + "random_512k"))]),
    "latency_l2": ("cycles", "random load from 4 MiB", 0.1, [("ring over all lines", lambda r: r.cycles(LA + "random_4m"))]),
    # the second way is the time of the window tests with few fillers: another ring, two misses side by side
    "latency_memory": ("cycles", "random load from 64 MiB, at the clock of the tier", 0.1, [
        ("ring over all lines", lambda r: r.cycles(LA + "random_64m")), ("base line of the window tests", miss_time)]),
    "misses_in_flight": ("misses", "memory accesses that overlap", 0.35, [
        ("latency over time per independent random load", lambda r: r.cycles(LA + "random_256m") / r.cycles(ML + "gather_256m"))]),
}
# Tables the model uses as they are: name -> (function of Results, tests it rests on). Bytes and lines are those of the
# program; the footprints stand for the levels: 4 MiB for L2 (on S beyond its private 1.5 MB), 128 MiB for memory.
def cost(*tests):
    """tests: (factor, test), ... added up."""
    return (lambda r: sum(factor * r.cycles(test) for factor, test in tests)), [test for _, test in tests]


COSTS = {}
for level, size in (("l2", "4m"), ("mem", "128m")):
    COSTS["write_new_" + level] = cost((2, f"{ST}copy_{size}"), (-1, f"{ST}load_{size}"))  # per byte, while reading as much
    COSTS["write_back_" + level] = cost((1, f"{ST}update_{size}"), (-1, f"{ST}load_{size}"))  # per byte that was read anyway
    # what a loop that is limited by its loads takes longer for every line it reads (than with the data in L1), and for every
    # line it writes to another array (than the same loop without the stores)
    COSTS["line_" + level] = cost((128, f"{ST}reload_{size}"), (-128, f"{ST}reload_32k"))
    COSTS["line_written_" + level] = cost((256, f"{ST}reload_copy_{size}"), (-128, f"{ST}reload_8_{size}"))
    # the same for the SME unit, which reads L2 without going through L1
    COSTS["sme_read_" + level] = cost((1, f"memory.sme.load_{size}"))
    COSTS["sme_write_new_" + level] = cost((2, f"memory.sme.copy_{size}"), (-1, f"memory.sme.load_{size}"))
    COSTS["sme_write_nt_" + level] = cost((2, f"memory.sme.copy_nt_{size}"), (-1, f"memory.sme.load_{size}"))  # non-temporal
# streaming loads and stores side by side: the time of a copy over the sum of the times of its loads and its stores
COSTS["sme_side_by_side"] = ((lambda r: 2 * r.cycles("memory.sme.copy_64k") / (r.cycles("memory.sme.load_64k") + r.cycles("memory.sme.store_64k"))),
                             [f"memory.sme.{kind}_64k" for kind in ("copy", "load", "store")])
COSTS["random_l2"] = cost((1, ML + "gather_and_2_4m"))
COSTS["random_mem"] = cost((1, ML + "gather_and_2_64m"))
RATES = {  # operations with a rate of their own, per cycle
    "fmopa": ("incore.sme.fmopa_d_ch_8", 1), "sme_loads": ("incore.sme.ldr_z_ind", 1),
    # stores from a footprint at which E is steady; around 32 KiB it is up to two times slower in some invocations
    "sme_store_vectors": ("memory.sme.store_64k", 1 / 64), "sme_load_slices": ("memory.sme.load_tile_columns_32k", 1 / 64),
    "sme_store_slices": ("memory.sme.store_tile_columns_32k", 1 / 64),
    # on groups of four vectors in ZA; the second factor of an fmla is another group or one vector
    "sme_fmla": ("incore.sme.fmla_za_vgx4_ch_8", 1), "sme_fmla_by_vector": ("incore.sme.fmla_za_vgx4_by_vector_ch_8", 1),
    "sme_to_za": ("incore.sme.mova_za_z_x4_ind", 1),
    "sme_from_za": ("incore.sme.mova_z_za_x4_ind", 1),
}


def tables(r):
    """All tables of a tier: {table: {key: {"value", "steady"}}}."""
    def entry(function, tests, digits=6):
        if any(t not in r.values for t in tests):
            return None
        return {"value": round(function(r), digits), "steady": all(t in r.sure for t in tests)}

    def one(test, function=None):
        return entry(function or (lambda r: r.cycles(test)), [test])

    out = {
        "costs": {k: entry(*v) for k, v in COSTS.items()},
        "streams_l2": {k: one(f"{ST}load_streams_{k}_4m") for k in range(1, 15)},
        "streams_mem": {k: one(f"{ST}load_streams_{k}_128m") for k in range(1, 15)},
        "rates": {k: one(t, lambda r, t=t, per=per: r.rate(t) * per) for k, (t, per) in RATES.items()},
        "fma_accumulators": {k: one(f"{F}fmla_v_ch_{k}", lambda r, k=k: r.rate(f"{F}fmla_v_ch_{k}")) for k in range(1, 25)},
        "add_accumulators": {k: one(f"{F}fadd_v_ch_{k}", lambda r, k=k: r.rate(f"{F}fadd_v_ch_{k}")) for k in range(1, 25)},
        # loads from K rows in L1 side by side that lie alike
        "load_streams": {k: one(f"{L}ldrq_streams_{k}_skew_0_ind", lambda r, k=k: r.rate(f"{L}ldrq_streams_{k}_skew_0_ind"))
                         for k in (2, 3, 4)},
        # what the end of an inner loop costs: with N passes in every row; with 1 to 15 passes, 8 on average, in a random
        # sequence that repeats after N rows
        "row_end": {n: one(f"{B}rows_of_{n}", lambda r, n=n: r.cycles(f"{B}rows_of_{n}") - n)
                    for n in (4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 255)},
        "row_end_random": {n: one(f"{B}rows_random_{n}", lambda r, n=n: r.cycles(f"{B}rows_random_{n}") - 8)
                           for n in (4 ** k for k in range(2, 9))},
        # places in the pipeline: a group of the instruction and NOPS nops takes (NOPS + places) / width cycles
        "slots": {},
    }
    width = r.rate("incore.pipe.nop") * 1023 / 1024 if "incore.pipe.nop" in r.values else None
    for test in r.values:
        if width and test.startswith("incore.pipe.slots_"):
            out["slots"][test[len("incore.pipe.slots_"):]] = one(test, lambda r, test=test: float(round(r.cycles(test) * width - 19)))
    return {name: {str(k): v for k, v in table.items() if v is not None} for name, table in out.items()}


def l1_sizes(runs):
    """{tier: bytes of the L1 data cache} as the system reports them (env.json)."""
    for run in runs:
        try:
            with open(pathlib.Path(run) / "env.json") as f:
                return {level["name"][0]: level["l1dcachesize"] for level in json.load(f)["perf_levels"]}
        except (OSError, KeyError, ValueError):
            continue
    return {}


def machine(runs):
    out = {"runs": [pathlib.Path(r).name for r in runs], "tiers": {}}
    for tier in TIERS:
        r = Results(tier, runs)
        if not r.values:
            continue
        params = {}
        for name, (unit, meaning, tolerance, ways) in PARAMETERS.items():
            found = []
            for how, function in ways:
                r.doubtful.clear()
                try:
                    value = function(r)
                except (Missing, ValueError):
                    continue
                found.append({"how": how, "value": round(value, 4), "doubtful": sorted(r.doubtful)})
            if not found:
                continue
            values = [f["value"] for f in found]
            agree = (len(values) > 1 and (max(values) - min(values)) / min(values) <= tolerance
                     and not any(f["doubtful"] for f in found))
            params[name] = {"value": values[0], "unit": unit, "meaning": meaning, "ways": found, "corroborated": agree}
        out["tiers"][tier] = {"parameters": params, "l1_bytes": l1_sizes(runs).get(tier, 0), **tables(r)}
    return out


def print_table(m):
    print("runs: " + ", ".join(m["runs"]) + "\n")
    names = [n for n in PARAMETERS if any(n in t["parameters"] for t in m["tiers"].values())]
    print(f"{'parameter':<22}{'unit':<13}" + "".join(f"{t:>24}" for t in m["tiers"]) + "   (second value: the other way)")
    for name in names:
        cells = []
        for t in m["tiers"].values():
            p = t["parameters"].get(name)
            text = "" if not p else (" / ".join(f"{w['value']:.4g}" + ("~" if w["doubtful"] else "") for w in p["ways"])
                                     + ("" if p["corroborated"] else " ?"))
            cells.append(f"{text:>24}")
        print(f"{name:<22}{PARAMETERS[name][0]:<13}" + "".join(cells))
    print("\ntables for the model (cycles per byte, line, access or row; operations per cycle; places in the pipeline)")
    first = next(iter(m["tiers"].values()))
    for table in [k for k, v in first.items() if isinstance(v, dict) and k != "parameters"]:
        keys = sorted({k for t in m["tiers"].values() for k in t[table]}, key=lambda k: (not k.isdigit(), int(k) if k.isdigit() else 0, k))
        for key in keys:
            cells = [t[table].get(key) for t in m["tiers"].values()]
            print(f"{table + ' ' + key:<35}" + "".join(
                f"{'' if c is None else format(c['value'], '.4g') + ('' if c['steady'] else '~'):>24}" for c in cells))
    print("\n~ = rests on a number that is not the same in all invocations")
    print("? = uncorroborated: only one way, or the ways disagree, or one of them is doubtful")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    m = machine(sys.argv[1:])
    print_table(m)
    with open(ROOT / "model" / "machine.json", "w") as f:
        json.dump(m, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
