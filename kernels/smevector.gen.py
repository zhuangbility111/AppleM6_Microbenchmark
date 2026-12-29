"""Vector kernels in streaming mode: dot and triad on the SME unit. One iteration is one pass over the arrays.

The arithmetic goes through ZA, four vectors of 512 bits at a time. On the vector registers alone the unit does a
quarter of an operation per cycle (incore.sme.fmla_z_ch_K), which is less than NEON."""
from m6gen import Emitter

e = Emitter(__file__, arch="armv9.2-a+sme2+sme-f64f64")

SIZES = {"l1": 8 << 10, "l2": 2 << 20, "mem": 64 << 20}  # bytes of every array, as in vector.gen.py
GROUP = 256  # bytes of four vectors


def kernel(name, size, arrays, groups, inner, init, fini, written="write_new", **how):
    """x3, x4, x5 walk through a, b, c; every pass of the inner loop moves on by `groups` groups."""
    step, length = groups * GROUP, SIZES[size]
    passes = length // step
    start = [f"mov x{3 + k}, x{10 + k}" for k in range(arrays)]
    inner = inner + [f"add x{3 + k}, x{3 + k}, #{step}" for k in range(arrays)] + ["cmp x3, x6", "b.ne 2b"]
    e.kernel(f"{name}_{size}", unit="element", metric="ops_per_cycle", ops=length // 8, param=length, streaming=True,
             setup="kernels_setup_vectors",
             init=["ldp x10, x11, [x1]", "ldr x12, [x1, #16]", f"movz x7, #{length & 0xffff}",
                   f"movk x7, #{length >> 16}, lsl #16", "add x6, x10, x7", "ptrue p0.d", "ptrue pn8.d", "mov w8, #0"] + init,
             body=start + ["2:"] + inner, fini=fini, loops=[(1, start), (passes, inner)],
             data={"level": size, "sme": True, "read": 2 * length, "streams": 2, written: length * (arrays - 2)}, **how)


def four(op, first, pointer, group):
    pred = "pn8/z" if op == "ld1d" else "pn8"
    return f"{op} {{z{first}.d-z{first + 3}.d}}, {pred}, [x{pointer}, #{4 * group}, mul vl]"


for size in SIZES:
    dot, reduce = [], ["mova {z16.d-z19.d}, za.d[w8, 0, vgx4]"]
    for g in range(8):  # eight groups of accumulators, all of ZA but a half
        dot += [four("ld1d", 0, 3, g), four("ld1d", 4, 4, g), f"fmla za.d[w8, {g}, vgx4], {{z0.d-z3.d}}, {{z4.d-z7.d}}"]
        if g:
            reduce += [f"mova {{z0.d-z3.d}}, za.d[w8, {g}, vgx4]"] + [f"fadd z{16 + i}.d, z{16 + i}.d, z{i}.d" for i in range(4)]
    reduce += ["fadd z16.d, z16.d, z17.d", "fadd z18.d, z18.d, z19.d", "fadd z16.d, z16.d, z18.d", "faddv d0, p0, z16.d", "fmov x0, d0"]
    kernel("dot", size, 2, 8, dot, ["zero {za}"], reduce, verify="kernels_verify_dot",
           what=f"s += a[i] * b[i] in streaming mode, 32 vectors of accumulators in ZA, arrays in {size.upper()}",
           explains="dot product on the matrix unit: whether vector kernels gain from it, too")
    # with ordinary stores and, where the data is far away, with non-temporal ones
    for name, store, written, how in (("triad", "st1d", "write_new", ""), ("triad_nt", "stnt1d", "write_nt", ", non-temporal stores")):
        if size == "l1" and store == "stnt1d":
            continue
        triad = []
        for g in range(4):
            triad += [four("ld1d", 0, 4, g), four("ld1d", 4, 5, g), f"mova za.d[w8, {g}, vgx4], {{z0.d-z3.d}}",
                      f"fmla za.d[w8, {g}, vgx4], {{z4.d-z7.d}}, z15.d", f"mova {{z0.d-z3.d}}, za.d[w8, {g}, vgx4]", four(store, 0, 3, g)]
        kernel(name, size, 3, 4, triad, ["fmov z15.d, #0.5"], [], written, verify="kernels_verify_triad",
               what=f"a[i] = b[i] + s * c[i] in streaming mode, computed in ZA, arrays in {size.upper()}{how}",
               explains="STREAM triad on the matrix unit: whether vector kernels gain from it, too")

e.write()
