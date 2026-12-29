"""Sparse matrix times vector in CSR format, scalar assembly. Columns are random. One iteration is one product."""
from m6gen import Emitter

e = Emitter(__file__)

INIT = ["ldp x10, x11, [x1]", "ldp x12, x13, [x1, #16]", "ldr x14, [x1, #32]"]  # row_end, col, val, x, y
ENTRY = ["ldrsw x9, [x3], #4", "ldr d1, [x4], #8", "ldr d2, [x13, x9, lsl #3]", "fmadd d0, d1, d2, d0"]
SIZES = {"l1": (10, 1 << 10), "l2": (18, 1 << 17), "mem": (23, 1 << 22)}  # log2(columns), nonzeros
WHAT = {"l1": "matrix and vectors in L1", "l2": "matrix and vectors in L2", "mem": "matrix and vectors in memory"}


def spmv(name, length, size, inner, step=1, before=(), after=(), **how):
    """inner: the loop over a row, `step` nonzeros at a time, with x8 = its end in col; before, after: code around it."""
    log_columns, nonzeros = SIZES[size]
    rows = nonzeros // (length or 8)
    start = ["mov x3, x11", "mov x4, x12", "mov x5, x10", "mov x6, x14", f"movz x7, #{rows & 0xffff}",
             f"movk x7, #{rows >> 16}, lsl #16"]
    before = ["ldrsw x8, [x5], #4", "movi d0, #0", "add x8, x11, x8, lsl #2", *before]
    after = [*after, "str d0, [x6], #8", "subs x7, x7, #1", "b.ne 2b"]
    e.kernel(f"{name}_{size}", unit="nonzero", metric="ops_per_cycle", ops=nonzeros,
             param=length + 1024 * log_columns + 65536 * rows, setup="kernels_setup_csr", verify="kernels_verify_spmv",
             init=INIT, body=start + ["2:"] + before + ["3:"] + inner + after,
             loops=[(nonzeros // step, inner), (rows, before + after), (1, start)],
             data=dict(level=size, read=12 * nonzeros + 4 * rows, write_new=8 * rows, streams=3, random=nonzeros, rows=rows,
                       irregular=length == 0),
             explains="sparse solvers, graph algorithms: indirect access x[col[i]] and short loops", **how)


simple = ENTRY + ["cmp x3, x8", "b.ne 3b"]
for size in SIZES:
    for length in (4, 8, 16, 64) if size == "l1" else (8, 64):
        spmv(f"rows_of_{length}", length, size, simple,
             what=f"CSR product, every row has {length} nonzeros, {WHAT[size]}")
    spmv("rows_random", 0, size, simple,
         what=f"CSR product, rows of 1 to 15 nonzeros at random, 8 on average, {WHAT[size]}")
    # the same with two nonzeros per pass: half the taken branches, but still one sum and one chain of FMAs per row
    two = ["ldrsw x9, [x3]", "ldr d1, [x4]", *ENTRY[2:], "ldrsw x9, [x3, #4]", "ldr d1, [x4, #8]", *ENTRY[2:], "add x3, x3, #8", "add x4, x4, #16"]
    spmv("rows_of_64_by_2", 64, size, two + ["cmp x3, x8", "b.ne 3b"], step=2,
         what=f"CSR product, 2 nonzeros per pass of the loop and one sum, every row has 64 nonzeros, {WHAT[size]}")
    # four sums for long rows, so that the latency of the FMA does not decide
    four = []
    for k, acc in enumerate((0, 4, 5, 6)):
        four += [f"ldrsw x9, [x3, #{4 * k}]", f"ldr d1, [x4, #{8 * k}]", "ldr d2, [x13, x9, lsl #3]", f"fmadd d{acc}, d1, d2, d{acc}"]
    four += ["add x3, x3, #16", "add x4, x4, #32", "cmp x3, x8", "b.ne 3b"]
    spmv("rows_of_64_by_4", 64, size, four, step=4, before=["movi d4, #0", "movi d5, #0", "movi d6, #0"],
         after=["fadd d0, d0, d4", "fadd d5, d5, d6", "fadd d0, d0, d5"],
         what=f"CSR product with 4 partial sums per row, every row has 64 nonzeros, {WHAT[size]}")

e.write()
