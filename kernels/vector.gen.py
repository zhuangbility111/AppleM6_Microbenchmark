"""Vector kernels in NEON assembly: sum, dot, axpy, triad. One iteration is one pass over the arrays."""
from m6gen import Emitter

e = Emitter(__file__)

SIZES = {"l1": 8 << 10, "l2": 2 << 20, "mem": 64 << 20}  # bytes of every array


def kernel(name, size, arrays, vectors, inner, init, fini, reads, writes, **how):
    """arrays: how many the loop walks, x3 = a, x4 = b, x5 = c. vectors: vectors of every array per pass of
    the inner loop. reads, writes: how many of the arrays are read and written."""
    step = 16 * vectors
    length = SIZES[size] // step * step
    passes = length // step
    start = [f"mov x{3 + k}, x{10 + k}" for k in range(arrays)]
    inner = inner + [f"add x{3 + k}, x{3 + k}, #{step}" for k in range(arrays)] + ["cmp x3, x6", "b.ne 2b"]
    e.kernel(f"{name}_{size}", unit="element", metric="ops_per_cycle", ops=length // 8, param=length,
             setup="kernels_setup_vectors",
             init=["ldp x10, x11, [x1]", "ldr x12, [x1, #16]", f"movz x7, #{length & 0xffff}",
                   f"movk x7, #{length >> 16}, lsl #16", "add x6, x10, x7", "fmov v30.2d, #0.5"] + init,
             body=start + ["2:"] + inner, fini=fini, loops=[(1, start), (passes, inner)],
             data=dict(level=size, read=length * reads, streams=reads, write_new=length * (arrays - reads),
                       write_back=length * (reads + writes - arrays)), **how)


def load(first, pointer, count, at=0):
    """Loads `count` consecutive vectors into registers first, first + 1, ..."""
    if count == 1:
        return [f"ldr q{first}, [x{pointer}, #{at}]"]
    return [f"ldp q{first + i}, q{first + i + 1}, [x{pointer}, #{at + 16 * i}]" for i in range(0, count, 2)]


def reduce(regs):
    """Adds up all accumulators and returns the sum in x0."""
    code, regs = [], list(regs)
    while len(regs) > 1:
        half = (len(regs) + 1) // 2
        code += [f"fadd v{regs[i]}.2d, v{regs[i]}.2d, v{regs[half + i]}.2d" for i in range(len(regs) - half)]
        regs = regs[:half]
    return code + [f"faddp d0, v{regs[0]}.2d", "fmov x0, d0"]


# The accumulators are cleared once and keep growing, so that an iteration is the loop and nothing else.
for size in SIZES:
    for k in (1, 2, 4, 8, 12, 16, 20) if size == "l1" else (16,):
        acc = list(range(8, 8 + k))
        sums, dots = [], []
        for i in range(0, k, 2):
            pair = min(2, k)
            r = (2 * i) % 8  # loaded values go to v0-v7 in turn
            sums += load(r, 3, pair, 16 * i) + [f"fadd v{acc[i + j]}.2d, v{acc[i + j]}.2d, v{r + j}.2d" for j in range(pair)]
            dots += load(r, 3, pair, 16 * i) + load(r + 2, 4, pair, 16 * i)
            dots += [f"fmla v{acc[i + j]}.2d, v{r + j}.2d, v{r + 2 + j}.2d" for j in range(pair)]
        clear = [f"movi v{r}.2d, #0" for r in acc]
        plural = "s" if k > 1 else ""
        kernel(f"sum_{k}", size, 1, k, sums, clear, reduce(acc), 1, 0, verify="kernels_verify_sum",
               what=f"s += a[i] with {k} NEON accumulator{plural}, array in {size.upper()}",
               explains="the simplest reduction: norms, integrals, averages")
        kernel(f"dot_{k}", size, 2, k, dots, clear, reduce(acc), 2, 0, verify="kernels_verify_dot",
               what=f"s += a[i] * b[i] with {k} NEON accumulator{plural}, arrays in {size.upper()}",
               explains="dot product: conjugate gradients and other Krylov solvers")
    kernel("axpy", size, 2, 4,
           load(0, 4, 4) + load(4, 3, 4) + [f"fmla v{4 + i}.2d, v{i}.2d, v30.2d" for i in range(4)]
           + ["stp q4, q5, [x3]", "stp q6, q7, [x3, #32]"], [], [], 2, 1, verify="kernels_verify_axpy",
           what=f"a[i] += s * b[i], NEON, 4 vectors per pass, arrays in {size.upper()}",
           explains="vector update: Krylov solvers, time integration")
    kernel("triad", size, 3, 4,
           load(0, 4, 4) + load(4, 5, 4) + [f"fmla v{i}.2d, v{4 + i}.2d, v30.2d" for i in range(4)]
           + ["stp q0, q1, [x3]", "stp q2, q3, [x3, #32]"], [], [], 2, 1, verify="kernels_verify_triad",
           what=f"a[i] = b[i] + s * c[i], NEON, 4 vectors per pass, arrays in {size.upper()}",
           explains="STREAM triad: the reference for streaming kernels")

e.write()
