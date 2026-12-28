"""Integer units: the index arithmetic and loop control that surround the floating-point work of a kernel."""
from m6gen import Emitter

e = Emitter(__file__)

CHAIN = 48     # operations per iteration of a latency test
STREAM = 480   # of a throughput test; the loop's own subs and b.ne then cost at most 0.4%
DST = [f"x{i}" for i in range(3, 18)]   # results of independent operations
SRC = [f"x{i}" for i in range(19, 29)]  # their inputs. Many of them, and written by adds: operations that all read
#                                         the same one or two registers, set by "mov #n", run slower on S
INIT = ["mov x1, #5", "mov x2, #3", "cmp x1, x2",  # flags: "ne" and "gt" hold
        *(f"add {r}, x{1 + i % 2}, #{i + 1}" for i, r in enumerate(SRC))]

INDEX = "index arithmetic of array accesses that the addressing modes cannot do, e.g. in stencils and blocked GEMM"
CSR = "index arithmetic of sparse kernels: 32-bit column indices of a CSR matrix are extended and scaled"
LOOP = "loop control and pointer increments that run beside the floating-point work"
SELECT = "branch-free selection of an index or bound, e.g. min() in blocked loops"

# name: (operation with {d} = destination, {s} = chained input, {w} the same as 32 bits, {t} = second input; what; explains)
OPS = {
    "add_rr":   ("add {d}, {s}, {t}", "64-bit register add", LOOP),
    "add_ri":   ("add {d}, {s}, #16", "64-bit immediate add", LOOP),
    "subs_ri":  ("subs {d}, {s}, #1", "flag-setting subtract", LOOP),
    "eor_rr":   ("eor {d}, {s}, {t}", "64-bit register exclusive or", INDEX),
    "eor_ri":   ("eor {d}, {s}, #1", "64-bit immediate exclusive or", INDEX),
    "lsl_ri":   ("lsl {d}, {s}, #3", "64-bit shift by a constant", INDEX),
    "add_lsl3": ("add {d}, {t}, {s}, lsl #3", "add with the chained operand scaled by 8", INDEX),
    "mul":      ("mul {d}, {s}, {t}", "64-bit multiply", INDEX),
    "madd_n":   ("madd {d}, {s}, {t}, {t}", "64-bit multiply-add, chained through a factor", INDEX),
    "madd_a":   ("madd {d}, {t}, {t}, {s}", "64-bit multiply-add, chained through the addend", INDEX),
    "sxtw":     ("sxtw {d}, {w}", "sign extension of a 32-bit index", CSR),
    "add_sxtw3": ("add {d}, {t}, {w}, sxtw #3", "add with a 32-bit index extended and scaled by 8", CSR),
    # a chain of csel partly collapses on S and P (below one cycle per link), one of csinc does not
    "csinc":    ("csinc {d}, {s}, {t}, ne", "conditional select or increment", SELECT),
    "csel":     ("csel {d}, {s}, {t}, ne", "conditional select", SELECT),
}


def independent(op, n):
    """n operations that do not depend on each other and read many different registers."""
    return [op.format(d=DST[i % len(DST)], s=SRC[i % len(SRC)], w="w" + SRC[i % len(SRC)][1:], t=SRC[(3 * i + 1) % len(SRC)])
            for i in range(n)]


for name, (op, what, why) in OPS.items():
    if name != "csel":
        e.kernel(
            f"{name}_lat",
            what=f"latency of a {what}: one dependent chain", explains=why,
            unit="op", metric="cycles_per_op", ops=CHAIN, init=INIT,
            body=[op.format(d="x3", s="x3", w="w3", t="x20")] * CHAIN,
        )
    if name not in ("madd_a", "csinc"):  # the same instruction as madd_n, the same unit as csel
        e.kernel(
            f"{name}_ind",
            what=f"{what}s per cycle: independent operations", explains=why,
            unit="op", metric="ops_per_cycle", ops=STREAM, init=INIT, body=independent(op, STREAM),
        )

for name, op, what in (("mov_rr", "mov {d}, {s}", "register move"), ("mov_ri", "mov {d}, #7", "load of a small constant")):
    e.kernel(
        f"{name}_ind",
        what=f"{what}s per cycle: independent operations", explains=LOOP,
        unit="op", metric="ops_per_cycle", ops=STREAM, init=INIT, body=independent(op, STREAM),
    )
e.kernel(
    "add_rr_two_constants_ind",
    what="64-bit register adds per cycle when all of them read the same two registers, set by mov #n",
    explains="pointer arithmetic with one common stride: not every stream of independent adds runs at the full rate",
    unit="op", metric="ops_per_cycle", ops=STREAM, init=INIT,
    body=[f"add {DST[i % len(DST)]}, x1, x2" for i in range(STREAM)],
)

# How many units take adds? A of every W instructions are adds, W is the width of the tier and the rest are nops,
# which need no unit. As long as A per cycle come out, there are at least A units.
for tier, width, adds in (("S", 10, range(5, 10)), ("P", 7, range(3, 7)), ("E", 6, range(3, 6))):
    for a in adds:
        groups = STREAM // width
        slots = [(k * a) // width != ((k + 1) * a) // width for k in range(width)]  # adds spread evenly
        ops, body = iter(independent("add {d}, {s}, {t}", groups * a)), []
        for _ in range(groups):
            body += [next(ops) if is_add else "nop" for is_add in slots]
        e.kernel(
            f"add_of{width}_{a}",
            what=f"register adds per cycle when {a} of every {width} instructions are adds and the others nops",
            explains="number of integer units, which index-heavy loops (SpMV, gather, short stencil loops) share "
                     "between addresses, bounds and loop control",
            unit="op", metric="ops_per_cycle", ops=groups * a, param=a, tiers=tier, init=INIT, body=body,
        )

e.write()
