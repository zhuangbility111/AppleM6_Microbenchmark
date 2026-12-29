#!/usr/bin/env python3
"""Predicts the time of the assembly kernels from the machine parameters and compares it with the measurement.

    model/predict.py RUN_DIR [RUN_DIR ...]      needs model/machine.json and a build (make); writes model/comparison.json

The model reads the real code of every kernel (build/gen/kernels/*.json: pieces of code and how often each is executed)
and adds up what the whole kernel needs of every resource. The time is the largest of these bounds:

    pipeline width      places in the pipeline; a compare and the branch behind it take one, a pair of vectors two
    loads, stores, loads+stores, fp, int, taken branches, sme loads, ...
                        operations over the number of them a cycle can start; loads from several rows that lie alike
                        in L1 start slower
    accumulators        FMAs or adds over the rate that this number of accumulators was measured to reach
    ZA                  GEMM: outer products and the moves of the tile between memory and ZA. All of them work on the
                        same tiles one after the other, so that their times add up.
    sme ...             streaming mode: loads, stores, both together (E does them one after the other, S and P side by side
                        for the most part), arithmetic on groups of vectors in ZA with the moves that fill them, and the
                        moves out of ZA
    loads and lines     every line that is read into L1, and every line that is written to another array, takes time from the
                        loads. (Writing back lines that were read does too, but no kernel here is limited by that.)
    data from ...       every byte read, written anew, written back or fetched at random costs what the memory tests
                        measured for that level; the costs add up

    rows                SpMV only: every row is a chain of FMAs. How far successive rows overlap follows from a small
                        simulation (row_time) of what the core can hold in flight and how many FMAs can wait.
    pipeline width, taken branches
                        for SpMV also what the ends of its rows cost the front end, which was measured for rows of constant
                        and of random length

All parameters come from incore.* and memory.* tests; none is adjusted to the kernels. "?" behind the limiting bound says
that it rests on a parameter that is uncorroborated or has no steady value.
"""
import heapq
import json
import pathlib
import random
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model"))
from machine import PER_ENTRY, Results  # noqa: E402

ARITHMETIC = ("fadd", "fmul", "fmla", "fmadd")
LINE = 128


class Missing(Exception):
    """The model needs a parameter that was not measured."""


def classify(line):
    """Which resource an instruction uses, and how much of it."""
    op, _, args = line.partition(" ")
    if op.startswith(("ld1", "st1", "stnt1")) or (op in ("ldr", "str") and args.startswith("z")):
        if args.startswith("{za"):  # one row or column of a tile
            return ("sme_store_slices" if op[0] == "s" else "sme_load_slices"), 1
        found = re.match(r"\{z(\d+)\.\w-z(\d+)", args)
        vectors = int(found[2]) - int(found[1]) + 1 if found else 1
        # loads go by the instruction, up to two vectors each; stores by the vector
        return ("sme_store_vectors", vectors) if op[0] == "s" else ("sme_loads", (vectors + 1) // 2)
    if op in ("ldp", "stp"):
        return ("load" if op[0] == "l" else "store") + ("_pair" if args.startswith("q") else ""), 1
    if op.startswith(("ldr", "ldur")):
        return "load", 1
    if op.startswith(("str", "stur")):
        return "store", 1
    if op == "fmopa":
        return "fmopa", 1
    if op == "mova":
        return ("sme_to_za" if args.startswith("za") else "sme_from_za"), 1
    if op == "fmla" and args.startswith("za"):
        return ("sme_fmla" if args.endswith("}") else "sme_fmla_by_vector"), 1
    if op == "b" or op.startswith("b."):
        return "branch", 1
    if op in ("mov", "movz", "movk", "movi", "nop"):
        return "no unit", 1
    return ("fp" if op.startswith("f") else "int"), 1


def form(line):
    """The form under which incore.pipe.slots_* measured the places in the pipeline, or None for one place."""
    op, _, args = line.partition(" ")
    post = "], #" in line
    if op in ("ldp", "stp") and args.startswith("q"):
        return op + "_q"
    if op == "ldrsw" and post:
        return "ldrsw_post"
    if op == "ldr" and post and args[0] in "qd":
        return f"ldr_{args[0]}_post"
    return None


def accumulators(code):
    """The operations that both read and write a vector register that nothing else in the code writes, so that it carries
    a value from one pass to the next."""
    written, chained = {}, []
    for line in code:
        op, _, args = line.partition(" ")
        targets = args.split("[")[0] if op.startswith("ld") else args.split(",")[0]
        for r in re.findall(r"\b[vqd](\d+)\b", targets) if op.startswith(("ld", "movi")) or op in ARITHMETIC else ():
            written[r] = written.get(r, 0) + 1
    for line in code:
        op, _, args = line.partition(" ")
        regs = re.findall(r"\b[vqd](\d+)\b", args)
        if op in ARITHMETIC and regs:
            if (regs[0] in regs[1:] or op == "fmla") and written[regs[0]] == 1:
                chained.append(op)
    return chained


class Bounds:
    """Cycles by the name of the bound, and which doubtful parameters each rests on."""

    def __init__(self):
        self.cycles, self.doubts = {}, {}

    def add(self, name, value, *inputs):
        self.cycles[name] = self.cycles.get(name, 0.0) + value
        self.doubts.setdefault(name, set()).update(i for i in inputs if i)

    def largest(self):
        return max(self.cycles, key=self.cycles.get)


class Tier:
    def __init__(self, data):
        self.data = data

    def p(self, name):
        """A parameter: (value, its name if it is doubtful)."""
        if name not in self.data["parameters"]:
            raise Missing(name)
        found = self.data["parameters"][name]
        return found["value"], None if found["corroborated"] else name

    def t(self, table, key):
        """An entry of one of the tables of costs and rates, likewise."""
        found = self.data[table].get(str(key))
        if found is None:
            raise Missing(f"{table}[{key}]")
        return found["value"], None if found["steady"] else f"{table}[{key}]"

    def nearest(self, table, n):
        """The key of a table that comes closest to n, by ratio; at most a factor of 2 away, but for n beyond the table,
        where its last entry holds: a sequence of rows that is too long to be remembered."""
        n = min(n, max(map(int, self.data[table]), default=n))
        close = [k for k in self.data[table] if 0.5 <= int(k) / n <= 2]
        if not close:
            raise Missing(f"{table}[{n}]")
        return min(close, key=lambda k: max(int(k) / n, n / int(k)))

    def nonzeros_in_flight(self, code):
        """How many passes of this loop fit between the oldest unfinished instruction and the newest one that has
        entered the core, and the structure that decides. The oldest one is arithmetic, so that loads leave their queue."""
        used = {"reorder_buffer": 0, "int_registers": 0, "vector_registers": 0, "taken_in_flight": 0, "flag_registers": 0}
        for line in code:
            kind, _ = classify(line)
            target = line.partition(" ")[2].split(",")[0].strip()
            used["taken_in_flight"] += kind == "branch"  # the only branch closes the loop
            used["flag_registers"] += line.startswith("cmp")
            used["int_registers"] += target[:1] in "xw" and kind in ("load", "int") and not line.startswith("cmp")
            used["int_registers"] += "], #" in line  # the updated pointer
            used["vector_registers"] += target[:1] in "dvq" and kind in ("load", "fp")
        used["reorder_buffer"] = entries(code)
        return min((self.p(k)[0] / n, k) for k, n in used.items() if n)


def entries(code):
    """Entries of the reorder buffer per pass of a loop: up to PER_ENTRY instructions each, and a load or a store begins a new one.
    Pairs of loads or stores were not measured and are treated like other instructions."""
    passes, count, room = 100, 0, 0
    for line in code * passes:
        if room == 0 or classify(line)[0] in ("load", "store"):
            count, room = count + 1, PER_ENTRY
        room -= 1
    return count / passes


def row_time(lengths, latency, pace, window, waiting, delay):
    """Cycles per pass of the loop over a sequence of rows, each of them a chain of FMAs with one link per pass. The core
    takes in the passes in order, one in `pace` cycles at best. It holds `window` of them between the oldest unfinished
    one and the newest, and `waiting` that have not started. A link can start `delay` cycles after it came in, and when
    the link before it in the same row is done."""
    clock = finished = 0.0
    done, starts, marks = [], [], []  # starts: the latest `waiting` start times
    for n in lengths:
        ready = 0.0
        for _ in range(n):
            clock += pace
            if len(done) >= window:
                clock = max(clock, done[-window])
            if len(starts) >= waiting:
                clock = max(clock, heapq.heappop(starts))
            start = max(clock + delay, ready)
            heapq.heappush(starts, start)
            ready = start + latency
            finished = max(finished, ready)
            done.append(finished)  # it leaves when everything before it is finished, too
        marks.append(clock)
    half = len(lengths) // 2  # the first rows fill the core
    return (marks[-1] - marks[half - 1]) / sum(lengths[half:])


def of_the_code(kernel, tier, bounds):
    """What the instructions need, all pieces of the kernel together."""
    data, need = kernel["data"], {}
    pieces = sorted(kernel["loops"], key=lambda piece: -piece[0])
    for i, (times, code) in enumerate(pieces):
        for line in code:
            kind, units = classify(line)
            if kind != "branch":
                need[kind] = need.get(kind, 0) + times * units
            places = tier.t("slots", form(line))[0] if form(line) else 1
            need["places"] = need.get("places", 0) + times * places
        fused = sum(a.split()[0] in ("cmp", "subs") and b.startswith("b.") for a, b in zip(code, code[1:]))
        need["places"] -= times * fused
        if any(classify(line)[0] == "branch" for line in code):  # taken except when the loop is left
            need["branch"] = need.get("branch", 0) + times - (pieces[i + 1][0] if i + 1 < len(pieces) else 0)
        found = accumulators(code) if "rows" not in data else []
        if found:
            table = {("fmla",): "fma_accumulators", ("fadd",): "add_accumulators"}[tuple(sorted(set(found)))]
            rate, doubt = tier.t(table, len(found))
            bounds.add("accumulators", times * len(found) / rate, doubt)

    def rated(name, *used):
        inputs = [(need[kind] * factor, *tier.p(parameter)) for kind, factor, parameter in used if need.get(kind)]
        if inputs:
            bounds.add(name, sum(n / rate for n, rate, _ in inputs), *(doubt for _, _, doubt in inputs))

    rated("pipeline width", ("places", 1, "width"))
    rated("loads", ("load", 1, "loads"), ("load_pair", 1, "load_pairs"))
    rated("stores", ("store", 1, "stores"), ("store_pair", 1, "store_pairs"))
    rated("loads+stores", ("load", 1, "memory_ops"), ("load_pair", 2, "memory_ops"), ("store", 1, "memory_ops"),
          ("store_pair", 2, "memory_ops"))
    rated("fp", ("fp", 1, "fp_ops"))
    rated("int", ("int", 1, "int_add"))
    rated("taken branches", ("branch", 1, "taken_branches"))
    alike = min(data.get("alike", 1), 4)
    if alike > 1:
        rate, doubt = tier.t("load_streams", alike)
        bounds.add("loads", bounds.cycles["loads"] * (tier.p("loads")[0] / rate - 1), doubt)
    for name, kinds in (("sme loads", ("sme_loads",)), ("sme stores", ("sme_store_vectors",)), ("sme from ZA", ("sme_from_za",)),
                        ("sme arithmetic", ("sme_to_za", "sme_fmla", "sme_fmla_by_vector")),
                        ("ZA", ("fmopa", "sme_load_slices", "sme_store_slices"))):
        for kind in kinds:
            if need.get(kind):
                rate, doubt = tier.t("rates", kind)
                bounds.add(name, need[kind] / rate, doubt)
    if "sme loads" in bounds.cycles and "sme stores" in bounds.cycles:
        share, doubt = tier.t("costs", "sme_side_by_side")
        bounds.add("sme loads+stores", (bounds.cycles["sme loads"] + bounds.cycles["sme stores"]) * share, doubt,
                   *bounds.doubts["sme loads"], *bounds.doubts["sme stores"])


def of_the_rows(kernel, tier, bounds):
    """SpMV: the ends of the rows, and the chains of FMAs within them, which overlap with those of other rows."""
    data, (passes, inner) = kernel["data"], kernel["loops"][0]
    rows, length = data["rows"], passes // data["rows"]
    cost, doubt = tier.t("row_end_random", tier.nearest("row_end_random", rows)) if data["irregular"] else tier.t("row_end", length)
    for name in ("pipeline width", "taken branches"):
        bounds.add(name, rows * max(0.0, cost), doubt)
    if data["irregular"]:  # 1 to 15 nonzeros, 8 on average, as in kernels/setup.c
        draw = random.Random(1)
        lengths = [n for _ in range(200) for n in (lambda first: (first, 16 - first))(draw.randint(1, 15))]
        draw.shuffle(lengths)
    else:
        lengths = [length] * max(24, 4000 // length)
    (latency, doubt), (waiting, unsure), (load, _) = tier.p("latency_fma"), tier.p("fp_scheduler"), tier.p("latency_load_index")
    window, decides = tier.nonzeros_in_flight(inner)
    limit = bounds.cycles[bounds.largest()]
    # a pass may have FMAs of several chains, which wait side by side, and several of one chain, which follow each other
    sums = [line.split()[1] for line in inner if line.startswith("fmadd")]
    links = max(sums.count(s) for s in sums)
    time = passes * row_time(lengths, links * latency, limit / passes, int(window), max(1, int(waiting / len(sums))), 2 * load)
    if time > 1.02 * limit:
        bounds.add("rows", time, doubt, unsure, tier.p(decides)[1])


def of_the_data(kernel, tier, bounds):
    """What it takes to move the data that does not fit into L1."""
    data, level = kernel["data"], kernel["data"]["level"]
    if level == "l1":
        return
    read, new, back, nt, random = (data.get(k, 0) for k in ("read", "write_new", "write_back", "write_nt", "random"))
    name = "data from " + ("L2" if level == "l2" else "memory")
    if data.get("sme"):
        moves = ((read, "costs", "sme_read_" + level), (new, "costs", "sme_write_new_" + level), (nt, "costs", "sme_write_nt_" + level))
    else:
        if nt:
            raise Missing("the cost of non-temporal stores outside streaming mode")
        moves = ((read, "streams_" + level, data["streams"]), (new, "costs", "write_new_" + level),
                 (back, "costs", "write_back_" + level), (random, "costs", "random_" + level))
        if "loads" in bounds.cycles:
            bounds.add("loads and lines", bounds.cycles["loads"], *bounds.doubts["loads"])
            for amount, key in ((read, "line_" + level), (new, "line_written_" + level)):
                if amount:
                    per_line, doubt = tier.t("costs", key)
                    bounds.add("loads and lines", amount / LINE * max(0.0, per_line), doubt)
    for amount, table, key in moves:
        if amount:
            cost, doubt = tier.t(table, key)
            bounds.add(name, amount * cost, doubt)
    if level == "mem" and 4 * data.get("plane", 0) > tier.data["l1_bytes"]:
        # The neighbouring planes have left L1 and come back from L2: two more streams of the same length.
        cost, doubt = tier.t("streams_l2", 2)
        bounds.add(name, 2 * read * cost, doubt)
        per_line, doubt = tier.t("costs", "line_l2")
        bounds.add("loads and lines", 2 * read / LINE * max(0.0, per_line), doubt)


def predict(kernel, tier):
    """(cycles per operation, name of the limiting bound, doubtful parameters behind it)."""
    bounds = Bounds()
    of_the_code(kernel, tier, bounds)
    if "rows" in kernel["data"]:
        of_the_rows(kernel, tier, bounds)
    of_the_data(kernel, tier, bounds)
    name = bounds.largest()
    return bounds.cycles[name] / kernel["ops"], name, sorted(bounds.doubts[name])


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    with open(ROOT / "model" / "machine.json") as f:
        machine = json.load(f)
    kernels = {}
    for path in sorted((ROOT / "build" / "gen" / "kernels").glob("*.json")):
        with open(path) as f:
            kernels.update(json.load(f))
    if not kernels:
        sys.exit("predict.py: no kernel code found, run make first")
    print(f"operations per cycle, predicted from the parameters of {', '.join(machine['runs'])}")
    print("error = predicted / measured - 1; ~ = the measured value is not steady; ? = rests on a doubtful parameter\n")
    rows = []
    for letter, data in machine["tiers"].items():
        tier, results = Tier(data), Results(letter, sys.argv[1:])
        print(f"tier {letter:<32}{'predicted':>10}{'measured':>10}{'error':>8}   limited by")
        for name, kernel in kernels.items():
            if name not in results.values:
                continue
            short = name[len("kernels."):]
            try:
                cycles, limit, doubts = predict(kernel, tier)
            except Missing as missing:
                print(f"  {short:<35}no prediction, {missing} was not measured")
                continue
            measured, steady = results.cycles(name), name in results.sure
            error = measured / cycles - 1
            rows.append({"tier": letter, "kernel": name, "level": kernel["data"]["level"], "predicted": round(1 / cycles, 5),
                         "measured": round(1 / measured, 5), "steady": steady, "limited_by": limit, "doubtful_parameters": doubts})
            print(f"  {short:<35}{1 / cycles:>9.3f}{1 / measured:>10.3f}{'' if steady else '~':<1}{100 * error:>+7.0f}%   "
                  f"{limit}{' ?' if doubts else ''}")
        print()
    with open(ROOT / "model" / "comparison.json", "w") as f:
        json.dump({"parameters_from": machine["runs"], "kernels_from": [pathlib.Path(r).name for r in sys.argv[1:]],
                   "kernels": rows}, f, indent=1)
        f.write("\n")
    print(f"{'tier, data in':<16}{'kernels':>8}{'within 10%':>12}   largest error")
    for letter in machine["tiers"]:
        for level in ("l1", "l2", "mem"):
            mine = [(abs(r["predicted"] / r["measured"] - 1), r["kernel"]) for r in rows if r["tier"] == letter and r["level"] == level]
            if mine:
                worst, name = max(mine)
                print(f"{letter + ', ' + level:<16}{len(mine):>8}{sum(e <= 0.1 for e, _ in mine):>12}   {100 * worst:.0f}% "
                      f"({name[len('kernels.'):]})")


if __name__ == "__main__":
    main()
