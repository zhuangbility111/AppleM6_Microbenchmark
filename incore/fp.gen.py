"""Floating-point and vector units: latency and number per cycle, and reductions with K accumulators."""
from m6gen import Emitter

e = Emitter(__file__)

CHAIN = 24    # operations per iteration of a latency test
STREAM = 480  # of a throughput test
SLOW = 48     # of a throughput test of divisions and square roots

# v28-v31 (x4 for integer inputs) hold constants; the other free registers take the results.
FREE = [i for i in list(range(8)) + list(range(16, 28))]
GROW = 0x3FF000001AD7F29B  # 1.0000001: keeps a chain of products or quotients in range for many millions
INIT = [
    "fmov v28.2d, #1.75", "fmov v30.2d, #1.0", "movz x9, #0x3C30, lsl #48", "dup v31.2d, x9",  # v31 = 2^-60
    *(f"movk x10, #{(GROW >> s) & 0xffff}, lsl #{s}" if s else f"movz x10, #{GROW & 0xffff}" for s in (0, 16, 32, 48)),
    "dup v29.2d, x10", "mov x4, #3", *(f"fmov v{r}.2d, #1.5" for r in FREE),
]

SUM = "sums and updates: fadd is on the loop-carried path of every reduction without FMA"
FMA = "the core operation of dot, axpy, GEMM and stencils; its latency sets how many accumulators a reduction needs"
DIV = "kernels that divide or normalise: long latency, and fewer per cycle than other operations"
ABS = "norms and limiters: absolute values, maxima and comparisons in reductions and in stencil limiters"
CVT = "conversion between indices and coordinates, e.g. in table interpolation and particle kernels"
MOVE = "moves between integer and vector registers: scalars broadcast into vector loops, results taken out"
SHUFFLE = "rearranging vector elements: complex arithmetic, transposition in GEMM packing, stencil neighbours"
HSUM = "the last step of a vectorised reduction: adding up the elements of a register"

# name: (operation, what, explains). {d} destination, {s} chained source, both register numbers; {d} == {s} in a
# latency test. Constants: v28 = 1.75, v29 = 1.0000001, v30 = 1.0, v31 = 2^-60.
OPS = {
    "fadd_d":   ("fadd d{d}, d{s}, d31", "scalar double add", SUM),
    "fadd_v":   ("fadd v{d}.2d, v{s}.2d, v31.2d", "vector double add", SUM),
    "fmul_d":   ("fmul d{d}, d{s}, d29", "scalar double multiply", FMA),
    "fmul_v":   ("fmul v{d}.2d, v{s}.2d, v29.2d", "vector double multiply", FMA),
    "fmadd_d_n": ("fmadd d{d}, d{s}, d29, d31", "scalar double fused multiply-add, chained through a factor", FMA),
    "fmadd_d_a": ("fmadd d{d}, d30, d31, d{s}", "scalar double fused multiply-add, chained through the addend", FMA),
    "fdiv_d":   ("fdiv d{d}, d{s}, d29", "scalar double division", DIV),
    "fdiv_v":   ("fdiv v{d}.2d, v{s}.2d, v29.2d", "vector double division", DIV),
    "fabs_v":   ("fabs v{d}.2d, v{s}.2d", "vector double absolute value", ABS),
    "fneg_d":   ("fneg d{d}, d{s}", "scalar double negation", ABS),
    "fmax_v":   ("fmax v{d}.2d, v{s}.2d, v30.2d", "vector double maximum", ABS),
    "faddp_d":  ("faddp d{d}, v{s}.2d", "add of the two elements of a register", HSUM),
    "faddp_v":  ("faddp v{d}.2d, v{s}.2d, v31.2d", "pairwise vector add", HSUM),
    "dup_v":    ("dup v{d}.2d, v{s}.d[0]", "broadcast of one element", SHUFFLE),
    "zip1_v":   ("zip1 v{d}.2d, v{s}.2d, v30.2d", "interleave of two registers", SHUFFLE),
    "ext_v":    ("ext v{d}.16b, v{s}.16b, v30.16b, #8", "extraction from a register pair", SHUFFLE),
    "tbl_v":    ("tbl v{d}.16b, {{v30.16b}}, v{s}.16b", "byte table lookup, chained through the index", SHUFFLE),
    "eor_v":    ("eor v{d}.16b, v{s}.16b, v31.16b", "vector exclusive or", ABS),
}
SLOW_OPS = ("fdiv_d", "fdiv_v")

for name, (op, what, why) in OPS.items():
    # the chain goes back and forth between two registers: neighbouring fmax on one register partly collapse
    e.kernel(f"{name}_lat", what=f"latency of a {what}: one dependent chain", explains=why,
             unit="op", metric="cycles_per_op", ops=CHAIN, init=INIT, body=[op.format(d=1 - i % 2, s=i % 2) for i in range(CHAIN)])
    if name == "fmadd_d_a":
        continue  # the same instruction as fmadd_d_n when nothing depends on it
    n = SLOW if name in SLOW_OPS else STREAM
    e.kernel(f"{name.replace('fmadd_d_n', 'fmadd_d')}_ind", what=f"{what.split(',')[0]}s per cycle: independent operations",
             explains=why, unit="op", metric="ops_per_cycle", ops=n, init=INIT,
             body=[op.format(d=FREE[i % len(FREE)], s=28) for i in range(n)])

# Operations that cannot form a chain on their own: pairs, whose latencies add up.
PAIRS = {
    "fcmp_fcsel":  (["fcmp d0, d31", "fcsel d0, d0, d30, gt"], "scalar compare and conditional select", ABS),
    "fcmgt_bsl":   (["fcmgt v0.2d, v0.2d, v31.2d", "bsl v0.16b, v30.16b, v28.16b"],
                    "vector compare and bitwise select", ABS),
    "scvtf_fcvtzs": (["scvtf d0, x3", "fcvtzs x3, d0"], "conversion of a 64-bit integer to double and back", CVT),
    "fmov_roundtrip": (["fmov d0, x3", "fmov x3, d0"], "move from an integer to a vector register and back", MOVE),
    "dup_fmov":    (["dup v0.2d, x3", "fmov x3, d0"], "broadcast of an integer register and move back", MOVE),
    "fadd_fmax":   (["fadd d0, d0, d31", "fmax d0, d0, d30"], "scalar add whose result goes to a maximum and back", SUM),
    "fmadd_fmax":  (["fmadd d0, d30, d31, d0", "fmax d0, d0, d30"], "scalar fused multiply-add whose result goes to a maximum and back", FMA),
    "fmul_fsqrt_d": (["fmul d0, d0, d28", "fsqrt d0, d0"], "scalar double multiply and square root", DIV),
    "fmul_fsqrt_v": (["fmul v0.2d, v0.2d, v28.2d", "fsqrt v0.2d, v0.2d"], "vector double multiply and square root", DIV),
}
for name, (pair, what, why) in PAIRS.items():
    e.kernel(f"{name}_lat", what=f"latency of a {what}: one dependent chain of pairs", explains=why,
             unit="pair", metric="cycles_per_op", ops=CHAIN // 2, init=INIT + ["mov x3, #5"], body=pair * (CHAIN // 2))

STREAMS = {
    "fsqrt_d": ("fsqrt d{d}, d28", "scalar double square root", DIV, SLOW),
    "fsqrt_v": ("fsqrt v{d}.2d, v28.2d", "vector double square root", DIV, SLOW),
    "fdiv_v4s": ("fdiv v{d}.4s, v28.4s, v29.4s", "vector single-precision division", DIV, SLOW),
    "fcmp_d":  ("fcmp d28, d30", "scalar compare", ABS, STREAM),
    "fcmgt_v": ("fcmgt v{d}.2d, v28.2d, v30.2d", "vector compare", ABS, STREAM),
    "scvtf_x": ("scvtf d{d}, x4", "conversion of a 64-bit integer to double", CVT, STREAM),
    "fcvtzs_x": ("fcvtzs x{x}, d28", "conversion of a double to a 64-bit integer", CVT, STREAM),
    "fmov_dx": ("fmov d{d}, x4", "move from an integer to a vector register", MOVE, STREAM),
    "fmov_xd": ("fmov x{x}, d28", "move from a vector to an integer register", MOVE, STREAM),
    "dup_x":   ("dup v{d}.2d, x4", "broadcast of an integer register", MOVE, STREAM),
    "mov_v":   ("mov v{d}.16b, v28.16b", "vector register move", MOVE, STREAM),
}
for name, (op, what, why, n) in STREAMS.items():
    e.kernel(f"{name}_ind", what=f"{what}s per cycle: independent operations", explains=why,
             unit="op", metric="ops_per_cycle", ops=n, init=INIT,
             body=[op.format(d=FREE[i % len(FREE)], x=5 + i % 13) for i in range(n)])

# ---- fmla, which always reads its destination, so its latency and rate come from chains. The factors come from four
# pairs of registers in turn. That matters: when all operations read the same two registers, S and P slow down with 20 or
# more accumulators (one_pair).
PAIRS_OF_FACTORS = [(24, 25), (26, 27), (28, 29), (30, 31)]
FMLA_INIT = ["movz x9, #0x3C30, lsl #48", "fmov v24.2d, #1.0", "dup v25.2d, x9",  # 2^-60; the others are 2, 4, 8 times as large
             *(f"fadd v{r}.2d, v{r - 2}.2d, v{r - 2}.2d" for r in range(26, 32)), *(f"movi v{r}.2d, #0" for r in range(24))]


def fmla(k, reps, pairs=4, form="fmla v{a}.2d, v{n}.2d, v{m}.2d"):
    """reps rounds of one operation on each of k accumulators."""
    return [form.format(a=i % k, n=PAIRS_OF_FACTORS[i % pairs][0], m=PAIRS_OF_FACTORS[i % pairs][1]) for i in range(k * reps)]


e.kernel("fmla_v_n_lat",
         what="latency of a vector fused multiply-add, chained through a factor", explains=FMA,
         unit="op", metric="cycles_per_op", ops=CHAIN, init=INIT,
         body=["fmla v1.2d, v0.2d, v31.2d", "fmla v0.2d, v1.2d, v31.2d"] * (CHAIN // 2))
for k in list(range(1, 17)) + [18, 20, 22, 24]:
    body = fmla(k, max(4, 96 // k // 4 * 4))
    e.kernel(f"fmla_v_ch_{k}",
             what=f"vector fused multiply-adds per cycle with {k} accumulator{'s' if k > 1 else ''}",
             explains="how many accumulators a reduction (sum, dot) needs before it is limited by the units and "
                      "not by the latency",
             unit="op", metric="ops_per_cycle", ops=len(body), param=k, init=FMLA_INIT, body=body)
for k in list(range(1, 13)) + [14, 16, 20]:
    body = fmla(k, max(4, 96 // k // 4 * 4), form="fadd v{a}.2d, v{a}.2d, v{m}.2d")
    e.kernel(f"fadd_v_ch_{k}",
             what=f"vector adds per cycle with {k} accumulator{'s' if k > 1 else ''}",
             explains="the same for sums without a product",
             unit="op", metric="ops_per_cycle", ops=len(body), param=k, init=FMLA_INIT, body=body)
for k in (16, 20, 24):
    body = fmla(k, 4, pairs=1)
    e.kernel(f"fmla_v_one_pair_ch_{k}",
             what=f"vector fused multiply-adds per cycle with {k} accumulators when all of them have the same two factors",
             explains="loops that apply one coefficient to many registers can be slower than the units allow",
             unit="op", metric="ops_per_cycle", ops=len(body), param=k, init=FMLA_INIT, body=body)
for name, form, what in (("fmla_v4s", "fmla v{a}.4s, v{n}.4s, v{m}.4s", "single-precision vector fused multiply-adds"),
                         ("fmla_elem", "fmla v{a}.2d, v{n}.2d, v{m}.d[1]", "vector by element fused multiply-adds")):
    body = fmla(20, 4, form=form)
    e.kernel(f"{name}_ch_20", what=f"{what} per cycle with 20 accumulators",
             explains="GEMM micro-kernels, which multiply a vector by one broadcast element; and the single-"
                      "precision rate, which decides whether single precision doubles the speed",
             unit="op", metric="ops_per_cycle", ops=len(body), param=20, init=FMLA_INIT, body=body)

# ---- Does it matter how many different registers, written long ago, an operation reads?
OLD = FREE + [28, 29, 30, 31]
for name, op, n in (("fadd_v_old_1", "fadd v0.2d, v{a}.2d, v{a}.2d", 1), ("fadd_v_old_2", "fadd v0.2d, v{a}.2d, v{b}.2d", 2),
                    ("fmadd_d_old_1", "fmadd d0, d{a}, d{a}, d{a}", 1), ("fmadd_d_old_2", "fmadd d0, d{a}, d{b}, d{a}", 2),
                    ("fmadd_d_old_3", "fmadd d0, d{a}, d{b}, d{c}", 3)):
    regs = [r for r in OLD if r != 0]  # 23 registers, all written before the loop
    e.kernel(f"{name}_ind",
             what=f"{name.split('_')[0]}s per cycle when each reads {n} different register{'s' if n > 1 else ''} written "
                  f"long ago",
             explains="GEMM micro-kernels and stencils with many coefficients in registers: whether reading three "
                      "different registers per operation limits them",
             unit="op", metric="ops_per_cycle", ops=STREAM, param=n, init=INIT,
             body=[op.format(a=regs[(3 * i) % 23], b=regs[(3 * i + 1) % 23], c=regs[(3 * i + 2) % 23])
                   for i in range(STREAM)])

# ---- The latency of a chain is not always a whole number. If a result reaches an operation in the same unit sooner
# than one in another unit, the average depends on where the operations end up. Independent vector operations between
# the links move the next link on by as many units, so that the latency changes with their number. (Beyond five the
# units of P and E would be busy with them all the time.)
for name, op, what in (("fadd_d", "fadd d0, d0, d31", "scalar add"), ("fmul_d", "fmul d0, d0, d29", "scalar multiply"),
                       ("fmadd_d_a", "fmadd d0, d30, d31, d0", "scalar fused multiply-add (through the addend)")):
    for fill in range(1, 6):
        e.kernel(f"{name}_lat_fill_{fill}",
                 what=f"latency of a chain of {what}s with {fill} independent vector add{'s' if fill > 1 else ''} after every link",
                 explains="the latency a reduction sees: whether the next operation of the chain runs in the same unit or not",
                 unit="op", metric="cycles_per_op", ops=CHAIN, param=fill, init=INIT,
                 body=[line for i in range(CHAIN) for line in
                       [op] + [f"fadd v{1 + (i * fill + j) % 7}.2d, v30.2d, v31.2d" for j in range(fill)]])

e.write()
