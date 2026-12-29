"""The SME unit: 512-bit streaming vectors and the ZA matrix, from the core that uses it.

Clusters may share one unit between their cores, and the unit need not run at the clock of the core. The
numbers are cycles of the core that issues the instructions, as for every other test."""
from m6gen import Emitter

e = Emitter(__file__, arch="armv9.2-a+sme2+sme-f64f64")

CHAIN = 24
STREAM = 240
INIT = [
    "ptrue p0.b", "ptrue p1.b", "ptrue pn8.b", "mov w8, #0", "mov w12, #0", "add x2, x1, #2048", "mov x3, #5",
    "movz x9, #0x3C30, lsl #48", "fmov z30.d, #1.0", "mov z31.d, x9",  # z31 = 2^-60 in every element
    *(f"fmov z{r}.d, #1.0" for r in range(24)), "zero {za}",
]
BUFFER = "m6_setup_small_buffer"  # x1 = 4 KiB; loads use the first 2 KiB, stores the rest (x2)

GEMM = "GEMM on the matrix unit: a rank-1 update of a tile per instruction sets its peak rate"
START = "whether SME pays for a small problem: the mode has to be entered and left around every kernel"
VECTOR = "dot, axpy and other vector kernels in streaming mode, compared with NEON"
TILE = "moving blocks between memory and ZA: loading and storing the result tiles of GEMM"
RESULT = "getting a scalar result (a dot product, a norm) from the SME unit back into the core"

# ---- entering and leaving
for name, start, stop, what in (("enter_leave", "smstart", "smstop", "streaming mode with ZA"),
                               ("enter_leave_sm", "smstart sm", "smstop sm", "streaming mode without ZA")):
    e.kernel(name, what=f"cycles to enter and leave {what}, doing nothing in between", explains=START, unit="pair",
             metric="cycles_per_op", ops=4, body=[start, stop] * 4)
# A kernel that does something has to wait for the result; and a unit that has not been used for a while may have to
# wake up. The pause is a chain of N subtractions outside streaming mode that starts from the result; its N cycles have
# to be subtracted.
for pause in (0, 300, 500, 1000, 3000, 10000, 100000, 1000000):
    work = ["smstart", "ptrue p0.d", "mov w12, #0", "fmopa za0.d, p0/m, p0/m, z0.d, z1.d", "mova z2.d, p0/m, za0h.d[w12, 0]",
            "fmov x3, d2", "smstop", "eor x4, x3, x3"]
    count = [f"movz x5, #{pause & 0xffff}", f"movk x5, #{pause >> 16}, lsl #16", "add x5, x5, x4"] if pause else []
    wait = ["subs x5, x5, #1", "b.ne 3b"] if pause else []
    e.kernel(f"visit_after_{pause}",
             what="cycles to enter streaming mode with ZA, do one outer product, read one result back and leave"
                  + (f", after a pause of {pause} cycles (included)" if pause else ""),
             explains=START, unit="visit", metric="cycles_per_op", ops=1, param=pause,
             body=work + count + (["3:"] + wait if pause else []), loops=[(1, work + count), (pause, wait)])

# ---- outer products: ZA holds 8 tiles of doubles or 4 tiles of floats
for suffix, tiles, kind in (("d", 8, "double"), ("s", 4, "single")):
    def fmopa(tile, i=0, t=suffix):
        return f"fmopa za{tile}.{t}, p0/m, p1/m, z{(2 * i) % 24}.{t}, z{(2 * i + 1) % 24}.{t}"
    e.kernel(f"fmopa_{suffix}_lat", what=f"latency of a {kind}-precision outer product: all into the same tile",
             explains=GEMM, unit="op", metric="cycles_per_op", ops=CHAIN, init=INIT, streaming=True, setup=BUFFER,
             body=[fmopa(0, i) for i in range(CHAIN)])
    for k in (2, 4, 8):
        if k <= tiles:
            e.kernel(f"fmopa_{suffix}_ch_{k}", what=f"{kind}-precision outer products per cycle, {k} tiles in turn",
                     explains=GEMM, unit="op", metric="ops_per_cycle", ops=STREAM, param=k, init=INIT, streaming=True,
                     setup=BUFFER, body=[fmopa(i % k, i) for i in range(STREAM)])

# ---- streaming vectors of 512 bits
VECTORS = {  # latency of a chain through z0, rate of independent operations
    "fadd_z": ("fadd z{d}.d, z{s}.d, z31.d", "streaming vector add"),
    "fmul_z": ("fmul z{d}.d, z{s}.d, z30.d", "streaming vector multiply"),
}
for name, (op, what) in VECTORS.items():
    e.kernel(f"{name}_lat", what=f"latency of a {what} (512 bits): one dependent chain", explains=VECTOR,
             unit="op", metric="cycles_per_op", ops=CHAIN, init=INIT, streaming=True, setup=BUFFER,
             body=[op.format(d=0, s=0)] * CHAIN)
    e.kernel(f"{name}_ind", what=f"{what}s (512 bits) per cycle: independent operations", explains=VECTOR,
             unit="op", metric="ops_per_cycle", ops=STREAM, init=INIT, streaming=True, setup=BUFFER,
             body=[op.format(d=i % 24, s=30) for i in range(STREAM)])
for k in (1, 2, 4, 8, 12, 16, 24):
    e.kernel(f"fmla_z_ch_{k}", what=f"streaming vector fused multiply-adds (512 bits) per cycle with {k} accumulators",
             explains=VECTOR, unit="op", metric="ops_per_cycle", ops=k * max(2, 96 // k), param=k, init=INIT,
             streaming=True, setup=BUFFER, body=[f"fmla z{r}.d, p0/m, z30.d, z31.d" for r in range(k)] * max(2, 96 // k))

# ---- SME2: fused multiply-adds of groups of vectors into ZA, the vector counterpart of the outer product
for k in (1, 2, 4, 8):
    e.kernel(f"fmla_za_vgx4_ch_{k}",
             what=f"SME2 multi-vector fused multiply-adds into ZA (4 x 512 bits each) per cycle, {k} groups in turn",
             explains=VECTOR, unit="op", metric="ops_per_cycle", ops=k * (48 // k), param=k, init=INIT, streaming=True,
             setup=BUFFER, body=[f"fmla za.d[w8, {r}, vgx4], {{z0.d-z3.d}}, {{z4.d-z7.d}}" for r in range(k)] * (48 // k))

e.kernel("fmla_za_vgx4_by_vector_ch_8",
         what="SME2 multi-vector fused multiply-adds into ZA (4 x 512 bits each) per cycle, 8 groups in turn, all by the same vector",
         explains="axpy and triad in streaming mode: a group of vectors times one coefficient", unit="op", metric="ops_per_cycle",
         ops=48, param=8, init=INIT, streaming=True, setup=BUFFER,
         body=[f"fmla za.d[w8, {r}, vgx4], {{z0.d-z3.d}}, z4.d" for r in range(8)] * 6)

# ---- loads in streaming mode; stores and larger footprints are in memory/sme.gen.py
MEMORY = {
    "ldr_z":  (lambda i: f"ldr z{i % 24}, [x1, #{i % 16}, mul vl]", "streaming vector loads (512 bits)"),
    "ld1d_x2": (lambda i: f"ld1d {{z{(2 * i) % 24}.d-z{(2 * i) % 24 + 1}.d}}, pn8/z, [x1, #{2 * (i % 8)}, mul vl]",
                "SME2 loads of 2 vectors (1024 bits)"),
    "ld1d_x4": (lambda i: f"ld1d {{z{(4 * i) % 24}.d-z{(4 * i) % 24 + 3}.d}}, pn8/z, [x1, #{4 * (i % 4)}, mul vl]",
                "SME2 loads of 4 vectors (2048 bits)"),
}
for name, (op, what) in MEMORY.items():
    e.kernel(f"{name}_ind", what=f"{what} per cycle: independent, 16 neighbouring lines of 64 bytes", explains=VECTOR,
             unit="load", metric="ops_per_cycle", ops=STREAM, init=INIT, streaming=True, setup=BUFFER,
             body=[op(i) for i in range(STREAM)])

ZA = {
    "ldr_za": (lambda i: f"ldr za[w12, {i % 16}], [x1, #{i % 16}, mul vl]", "row", "rows of ZA loaded"),
    "mova_z_za_x4": (lambda i: f"mova {{z{(4 * i) % 24}.d-z{(4 * i) % 24 + 3}.d}}, za{i % 8}h.d[w12, 0:3]", "op",
                     "moves of 4 rows of a tile to vector registers"),
    "mova_za_z_x4": (lambda i: f"mova za{i % 8}h.d[w12, 0:3], {{z{(4 * i) % 24}.d-z{(4 * i) % 24 + 3}.d}}", "op",
                     "moves of 4 vector registers to rows of a tile"),
}
for name, (op, unit, what) in ZA.items():
    e.kernel(f"{name}_ind", what=f"{what} per cycle", explains=TILE, unit=unit, metric="ops_per_cycle", ops=STREAM,
             init=INIT, streaming=True, setup=BUFFER, body=[op(i) for i in range(STREAM)])

# ---- between the SME unit and the core
e.kernel("fmov_roundtrip_lat", what="move from an integer register to a streaming vector register and back: one "
                                    "dependent chain", explains=RESULT, unit="pair", metric="cycles_per_op", ops=8,
         init=INIT, streaming=True, setup=BUFFER, body=["fmov d0, x3", "fmov x3, d0"] * 8)
e.kernel("store_load_core_lat", what="value from an integer register through a streaming vector register and memory "
                                     "back to an integer register: one dependent chain",
         explains=RESULT, unit="round", metric="cycles_per_op", ops=4, init=INIT, streaming=True, setup=BUFFER,
         body=["mov z0.d, x3", "str z0, [x2]", "ldr x3, [x2]"] * 4)

e.write()
