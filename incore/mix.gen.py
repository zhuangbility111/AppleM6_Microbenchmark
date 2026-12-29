"""Which operations share execution units: two kinds of independent operations side by side.

If A and B use different units, a mix runs at the sum of their rates or at the width of the pipeline; if they
share units, it runs at no more than the number of these units. A mix decides between the two only
if its proportion is close to that of the rates of A and B alone: with 1 multiply per add, two multipliers and
two more adders look the same as four units that do either. Hence the mixes 2:1 and 3:1 where the rates differ."""
from m6gen import Emitter

e = Emitter(__file__)

VREGS = [i for i in list(range(8)) + list(range(16, 28))]
XREGS = list(range(5, 18))
SRC = list(range(19, 29))  # many inputs, written by adds (see int.gen.py)
INIT = ["fmov v28.2d, #1.75", "fmov v30.2d, #1.0", "fmov v31.2d, #1.25", "add x2, x1, #2048", "mov x3, #5", "mov x4, #3",
        *(f"add x{r}, x{3 + i % 2}, #{i + 1}" for i, r in enumerate(SRC))]


def two(i):
    return f"x{SRC[i % 10]}, x{SRC[(3 * i + 1) % 10]}"


# v28, v30, v31 and x19-x28 are constant inputs; loads read the first KiB of the buffer, stores write the third.
OPS = {
    "fadd":  lambda d, x, i: f"fadd v{d}.2d, v28.2d, v31.2d",
    "fmul":  lambda d, x, i: f"fmul v{d}.2d, v28.2d, v31.2d",
    "fma":   lambda d, x, i: f"fmadd d{d}, d28, d31, d30",
    "fdiv":  lambda d, x, i: f"fdiv v{d}.2d, v28.2d, v31.2d",
    "fcmp":  lambda d, x, i: "fcmp d28, d30",
    "faddp": lambda d, x, i: f"faddp v{d}.2d, v28.2d, v31.2d",
    "zip":   lambda d, x, i: f"zip1 v{d}.2d, v28.2d, v31.2d",
    "eorv":  lambda d, x, i: f"eor v{d}.16b, v28.16b, v31.16b",
    "scvtf": lambda d, x, i: f"scvtf d{d}, x3",
    "fmovxd": lambda d, x, i: f"fmov x{x}, d28",
    "ldq":   lambda d, x, i: f"ldr q{d}, [x1, #{16 * (i % 16)}]",
    "ldx":   lambda d, x, i: f"ldr x{x}, [x1, #{8 * (i % 16)}]",
    "stq":   lambda d, x, i: f"str q28, [x2, #{16 * (i % 16)}]",
    "stx":   lambda d, x, i: f"str x3, [x2, #{8 * (i % 16)}]",
    "add":   lambda d, x, i: f"add x{x}, {two(i)}",
    "addsh": lambda d, x, i: f"add x{x}, x{SRC[i % 10]}, x{SRC[(3 * i + 1) % 10]}, lsl #3",
    "mul":   lambda d, x, i: f"mul x{x}, {two(i)}",
    "csel":  lambda d, x, i: f"csel x{x}, {two(i)}, ne",
}
STREAM_LOOPS = "copy, triad and dot, whose loads, stores and FMAs compete for the same cycle"
FP_LOOPS = "loops that mix adds, multiplies and FMAs (stencils, finite differences)"
SHUFFLES = "vectorised loops that rearrange elements between arithmetic operations (complex numbers, stencils)"
INDEXED = "loops with index arithmetic beside loads and floating-point work (SpMV, gather, blocked GEMM)"

# (operations of one group in order, explains)
MIXES = [
    (("fadd", "fmul"), FP_LOOPS), (("fadd", "fma"), FP_LOOPS), (("fmul", "fma"), FP_LOOPS),
    (("fma",) * 11 + ("fdiv",), "loops with an occasional division: does it block the unit for the FMAs?"),
    (("fma", "fcmp"), FP_LOOPS), (("fma", "fma", "fcmp"), FP_LOOPS), (("fma", "faddp"), SHUFFLES), (("fma", "zip"), SHUFFLES), (("fma", "eorv"), SHUFFLES),
    (("fma", "scvtf"), INDEXED), (("fma", "fmovxd"), INDEXED), (("add", "fmovxd"), INDEXED),
    (("ldq", "scvtf"), INDEXED), (("add", "addsh"), INDEXED),
    (("fma", "ldq"), STREAM_LOOPS), (("ldq", "ldq", "fma"), STREAM_LOOPS), (("fma", "stq"), STREAM_LOOPS),
    (("ldq", "stq"), STREAM_LOOPS), (("ldq", "ldq", "stq"), STREAM_LOOPS), (("ldq", "ldq", "ldq", "stq"), STREAM_LOOPS),
    (("ldq", "ldq", "fma", "stq"), STREAM_LOOPS),
    (("ldx", "ldq"), INDEXED), (("ldx", "stx"), INDEXED), (("add", "ldx"), INDEXED), (("add", "ldq"), INDEXED),
    (("add", "add", "ldq"), INDEXED), (("add", "stq"), INDEXED), (("add", "fma"), INDEXED),
    (("add", "add", "fma"), INDEXED), (("add", "mul"), INDEXED), (("add", "add", "mul"), INDEXED),
    (("add", "add", "add", "mul"), INDEXED), (("add", "csel"), INDEXED), (("add", "add", "csel"), INDEXED),
]
for group, why in MIXES:
    kinds = list(dict.fromkeys(group))
    count = {k: group.count(k) for k in kinds}
    name = "_".join(f"{k}{count[k]}" for k in kinds)
    n = {k: 0 for k in kinds}
    body, d, x = [], 0, 0
    for i in range(480 // len(group)):
        for k in group:
            body.append(OPS[k](VREGS[d % len(VREGS)], XREGS[x % len(XREGS)], n[k]))
            n[k] += 1
            d, x = d + 1, x + 1
    e.kernel(name, what="operations per cycle of a mix of independent operations: "
                        + ", ".join(f"{count[k]} {k}" for k in kinds) + " per group",
             explains=why, unit="op", metric="ops_per_cycle", ops=len(body), setup="m6_setup_small_buffer",
             init=INIT + ["cmp x3, x4"], body=body)

e.write()
