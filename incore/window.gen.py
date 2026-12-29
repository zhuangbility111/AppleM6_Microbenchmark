"""The out-of-order window: how many instructions of each kind a core holds in flight.

    A                       a long operation (chained to the A of the previous iteration)
    N fillers
    B                       another long operation, independent of A (chained to the previous B)
    N fillers

While A and N fillers fit into the core, B starts beside A and an iteration takes one long operation; when
they do not, B has to wait for A and it takes two. The N at which the time jumps is the number of these fillers
that the core holds in flight, beyond whatever the architectural state takes. Two kinds of long operation:

    late    a load that hits L1, then 24 chained divisions that need its value, and another load from L1 whose
            address depends on them. Its duration is exact, but the divisions occupy up to 24 entries of the
            floating-point scheduler.
    miss    one load that misses all caches, around a random ring of 64 MiB: a single instruction. Every run
            goes on where the last one stopped; started over, it would find its first cells in the L2 cache.

Both begin and end with a load on purpose. They begin with one because fillers that wait for a place in the
load or store pipes also hold up the next load: without it, late would count the queues in front of the structure
as well. They end with one because stores leave the store queue past an unfinished division, but not past an
unfinished load; on E the same holds for loads and their queue. The third kind of long operation, div, is a chain of
divisions without these loads. It is used for the fillers with loads and stores only, to show the difference: what waits in
SpMV or in a sum is arithmetic.

How many operations can wait for an operand is also measured with chains of FMAs, one behind the other, as in the
rows of a sparse matrix (fma_chains_N). The links of a chain wait in the scheduler; a chain can start as soon as all
of the chains before it fits there. With a scheduler of Q places, chains of N links and k = ceil(N / u) - 1, where
u = time per chain / latency, Q = k N - u k (k + 1) / 2.

The reorder buffer. Most mixtures of instructions run out of one of the other structures first, so that the number of
instructions in flight (mixed1 to mixed3) is a lower bound. What the buffer itself holds shows with fillers that need nothing
else: one load and six nops in turn, and one load and seven nops. That the second fit in clearly smaller numbers than the
first is explained by entries that hold up to seven instructions and by loads and stores that each begin a new entry: a group of
seven takes one entry, a group of eight takes two. Measured are the numbers of instructions; the entries are the inference. The
first filler alone does not show it, a load queue of this size would give the same number. Loads alone, behind an unfinished
division, then take one entry each; behind an unfinished load, E runs out of places in its load queue first. A mixture of four
loads, a store and a branch shows whether these three share entries.
"""
from m6gen import Emitter, LOOP_INSTR

e = Emitter(__file__)

DIVS = 24
GROW = 0x3FF000001AD7F29B  # 1.0000001, keeps the chains of divisions in range
CONST = [
    "mov x3, #5", *(f"add x{r}, x3, #{r}" for r in range(19, 29)), "fmov v30.2d, #1.0", "fmov v31.2d, #1.25", "fmov d0, #1.5", "fmov d1, #1.5",
    f"movz x9, #{GROW & 0xffff}", *(f"movk x9, #{(GROW >> s) & 0xffff}, lsl #{s}" for s in (16, 32, 48)), "fmov d29, x9",
]
# late: x1 = the buffer. miss: x1 = {the buffer, position in ring 1, position in ring 2}; then x1 and x2 are the
# positions, and x9 keeps the address they are stored back to. x10 = a small buffer in L1.
CHAINS = {
    "late": dict(setup="m6_setup_small_buffer", init=CONST + ["mov x10, x1", "str d30, [x10, #2040]"], fini=[],  # 1.0
                 # what waits for the long operation waits for x11, the last quotient, and not for the loaded
                 # value: that is always the same, and a core that predicts load values would not wait for it
                 a=["ldr d2, [x10, #2040]", "fmul d0, d0, d2"] + ["fdiv d0, d0, d29"] * DIVS
                   + ["fmov x11, d0", "eor x12, x11, x11", "ldr x12, [x10, x12]"],
                 b=["ldr d2, [x10, #2040]", "fmul d1, d1, d2"] + ["fdiv d1, d1, d29"] * DIVS
                   + ["fmov x11, d1", "eor x12, x11, x11", "ldr x12, [x10, x12]"],
                 a_int=[], b_int=[], a_fp="v0", b_fp="v1", to_fp=[]),
    # only for fillers with loads and stores, to show the difference described above
    "div":  dict(setup="m6_setup_small_buffer", init=CONST + ["mov x10, x1"], fini=[],
                 a=["fdiv d0, d0, d29"] * DIVS, b=["fdiv d1, d1, d29"] * DIVS, a_int=[], b_int=[], a_fp="v0", b_fp="v1", to_fp=[]),
    "miss": dict(setup="incore_setup_two_far_rings",
                 init=CONST + ["mov x9, x1", "ldr x10, [x9]", "ldp x1, x2, [x9, #8]"], fini=["stp x1, x2, [x9, #8]"],
                 a=["ldr x1, [x1]"], b=["ldr x2, [x2]"],
                 a_int=["mov x11, x1"], b_int=["mov x11, x2"], a_fp="v2", b_fp="v2", to_fp=["fmov d2, {x}"]),
}
IREG = [4, 5, 6, 7, 8, 13, 14, 15, 16, 17]  # x3 is the constant input of the fillers, x11 and x12 serve the chains
VREG = list(range(3, 8)) + list(range(16, 28))

NAMES = {"late": "late loads", "div": "chains of divisions", "miss": "cache misses"}
MLP = ("how many cache misses overlap: the loads of later iterations of SpMV or a gather start early only if "
       "everything in between fits into the core")


def add(i):
    return f"add x{IREG[i % 10]}, x{19 + i % 10}, x{19 + (3 * i + 1) % 10}"


def fadd(i):
    return f"fadd v{VREG[i % 17]}.2d, v30.2d, v31.2d"


def store(i):
    return f"str x3, [x10, #{1024 + 8 * (i % 64)}]"


def mixture(*ops):
    """Filler that goes through the given kinds of instruction in turn."""
    make = {"int": add, "fp": fadd, "store": store, "flags": lambda i: "cmp x3, x3", "branch": lambda i: "cbnz xzr, 9f",
            "load": lambda i: f"ldr xzr, [x10, #{8 * (i % 64)}]"}
    return lambda i, dep: make[ops[i % len(ops)]](i)


# kind: (filler as a function of its number i and the register that depends on the long operation, what it waits for,
#        what the fillers are, what they fill)
FILLERS = {
    "nop":    (lambda i, dep: "nop", None, "nops", "core (nops do not take up a place each)"),
    "int":    (lambda i, dep: add(i), None, "integer adds", "registers for integer results"),
    "fp":     (lambda i, dep: fadd(i), None, "vector adds", "registers for vector results"),
    "flags":  (lambda i, dep: "cmp x3, x3", None, "compares", "registers for the flags"),
    # half of the loads write integer registers and half vector registers, so that neither runs out first
    "load":   (lambda i, dep: f"ldr {'x' if i % 2 else 'd'}{IREG[i % 10] if i % 2 else VREG[i % 17]}, [x10, #{8 * (i % 64)}]",
               None, "loads that hit L1", "load queue and the reorder buffer"),
    "store":  (lambda i, dep: store(i), None, "stores that hit L1", "store queue"),
    "branch": (lambda i, dep: "cbnz xzr, 9f", None, "branches that are never taken", "branches in flight"),
    "taken":  (lambda i, dep: "b .+4", None, "taken branches (to the next instruction)", "taken branches in flight"),
    "memory_branch": (mixture("load", "load", "load", "load", "store", "branch"), None,
                      "instructions (4 loads without a result, a store and a branch in turn)", "load queue and the reorder buffer"),
    "mixed1": (mixture("int", "fp", "int", "fp", "int", "fp", "int", "fp", "flags", "store"), None,
               "instructions (40% integer adds, 40% vector adds, 10% compares, 10% stores)", "core"),
    "mixed2": (mixture("int", "fp", "flags", "fp", "int", "fp", "store", "fp", "int", "branch"), None,
               "instructions (30% integer adds, 40% vector adds, 10% each of compares, stores and branches)", "core"),
    "mixed3": (mixture("int", "fp", "load", "int", "fp", "load", "flags", "int", "fp", "load",
                       "int", "fp", "load", "flags", "int", "fp", "load", "store", "load", "branch"), None,
               "instructions (25% integer adds, 25% vector adds, 30% loads without a result, 10% compares, 5% each of "
               "stores and branches)", "core"),
    "wait_int": (lambda i, dep: f"add x{IREG[i % 10]}, x11, x3", "int",
                 "integer adds that wait for the long operation", "integer scheduler"),
    "wait_fp": (lambda i, dep: f"fadd v{VREG[i % 17]}.2d, {dep}.2d, v31.2d", "fp",
                "vector adds that wait for the long operation", "floating-point scheduler"),
    "wait_load": (lambda i, dep: f"ldr x{IREG[i % 10]}, [x11, #{8 * (i % 64)}]", "address",
                  "loads whose address waits for the long operation", "load scheduler"),
}
COARSE = [16, 32, 48, 64, 80, 96, 128, 160, 192, 224, 256, 320, 384, 448, 512, 640, 768, 896, 1024]
MORE = [1152, 1280, 1408, 1536]
LONG = {"nop": MORE + [2048, 3072], "mixed1": MORE, "mixed2": MORE, "mixed3": MORE}
# Finer steps around the capacity seen in trial runs, for the tier concerned only.
FINE = {
    "S": {"int": (384, 440, 8), "fp": (416, 512, 8), "flags": (156, 188, 4), "load": (456, 512, 8), "store": (120, 164, 4),
          "branch": (176, 208, 4), "taken": (52, 132, 4), "memory_branch": (536, 632, 8), "mixed1": (944, 1056, 16), "mixed2": (1040, 1168, 16), "mixed3": (1200, 1440, 32),
          "wait_int": (188, 248, 4), "wait_fp": (216, 320, 8), "wait_load": (56, 92, 2)},
    "P": {"int": (196, 228, 4), "fp": (312, 360, 8), "flags": (156, 188, 4), "load": (200, 248, 8), "store": (88, 124, 4),
          "branch": (104, 136, 4), "taken": (44, 76, 4), "memory_branch": (232, 296, 8), "mixed1": (496, 576, 16), "mixed2": (592, 688, 16), "mixed3": (560, 672, 16),
          "wait_int": (96, 124, 4), "wait_fp": (84, 132, 4), "wait_load": (40, 70, 2)},
    "E": {"int": (172, 196, 4), "fp": (180, 220, 4), "flags": (60, 80, 2), "load": (52, 108, 4), "store": (96, 144, 4),
          "branch": (66, 86, 2), "taken": (40, 72, 4), "memory_branch": (80, 112, 4), "mixed1": (256, 400, 8), "mixed2": (256, 400, 8), "mixed3": (208, 336, 8), "wait_int": (58, 80, 2),
          "wait_fp": (22, 60, 2), "wait_load": (16, 42, 2)},
}
FINE_DIV = {"E": {"load": (136, 168, 4), "memory_branch": (160, 208, 8)}}  # where div differs

for kind, (filler, waits, fills, structure) in FILLERS.items():
    for chain, c in CHAINS.items():
        if chain == "div" and kind not in ("load", "store", "memory_branch") or chain == "miss" and kind == "memory_branch":
            continue
        points = {n: "SPE" for n in COARSE + LONG.get(kind, [])}
        for tier in FINE:
            fine = FINE_DIV if chain == "div" and kind in FINE_DIV.get(tier, {}) else FINE
            for n in range(*fine[tier].get(kind, (0,))):
                points[n] = points.get(n, "") if points.get(n) == "SPE" else points.get(n, "") + tier
        for n, tiers in sorted(points.items()):
            body = []
            for long_op, as_int, as_fp in ((c["a"], c["a_int"], c["a_fp"]), (c["b"], c["b_int"], c["b_fp"])):
                body += long_op
                if waits in ("int", "address"):
                    body += as_int
                if waits == "address":  # an address in L1 that depends on the long operation
                    body += ["eor x11, x11, x11", "add x11, x11, x10"]
                if waits == "fp":
                    body += [line.format(x=as_int[0].split()[-1]) for line in c["to_fp"]]
                body += [filler(i, as_fp) for i in range(n)]
            count = len(body) + LOOP_INSTR
            e.kernel(
                f"{kind}_{chain}_{n}",
                what=f"cycles for two long operations ({NAMES[chain]}) with {n} "
                     f"{fills} after each: they overlap while these fit into the {structure}",
                explains=MLP, unit="iter", metric="cycles_per_op", ops=1, param=n, tiers=tiers, setup=c["setup"], init=c["init"],
                body=body + (["9:"] if any("9f" in line for line in body) else []), fini=c["fini"], instr=count,
            )

# The reorder buffer. So many nops take longer to come in than the chains of divisions above, so that the chains are longer
# here, by tier as far as its scheduler allows. A few points without fillers to speak of, and fine steps around the capacity.
for tier, divs, sizes in (("S", 96, {6: (3010, 3710, 70), 7: (1680, 2240, 40)}), ("P", 56, {6: (1330, 1750, 42), 7: (768, 1024, 16)}),
                          ("E", 36, {6: (910, 1225, 35), 7: (512, 736, 16)})):
    for nops, fine in sizes.items():
        def filler(i):
            return f"ldr xzr, [x10, #{8 * (i // (nops + 1) % 64)}]" if i % (nops + 1) == 0 else "nop"
        for n in [16, 32, 48, 64] + list(range(*fine)):
            body = [line for d in (0, 1) for line in [f"fdiv d{d}, d{d}, d29"] * divs + [filler(i) for i in range(n)]]
            e.kernel(
                f"load_{nops}_nops_div{divs}_{n}",
                what=f"cycles for two chains of {divs} divisions with {n} instructions after each, one load and {nops} nops in turn: "
                     "they overlap while these fit into the reorder buffer",
                explains=MLP, unit="iter", metric="cycles_per_op", ops=1, param=n, tiers=tier, setup=CHAINS["div"]["setup"],
                init=CHAINS["div"]["init"], body=body,
            )

for n in (16, 32, 48, 64, 96, 128, 192, 256):
    chains = max(3, 512 // n)
    e.kernel(
        f"fma_chains_{n}",
        what=f"cycles per chain of {n} dependent FMAs, one chain after the other: they overlap as far as the waiting FMAs fit into the scheduler",
        explains="SpMV with long rows and short dot products with a single sum: whether the next row starts before this one ends",
        unit="chain", metric="cycles_per_op", ops=chains, param=n, init=["fmov d1, #1.0", "fmov d2, #0.5"],
        body=(["movi d0, #0"] + ["fmadd d0, d1, d2, d0"] * n) * chains,
    )

e.write()
