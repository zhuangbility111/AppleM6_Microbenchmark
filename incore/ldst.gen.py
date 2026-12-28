"""Load and store units, load-to-use and store-to-load latency, with all data in L1."""
from m6gen import Emitter

e = Emitter(__file__)

STREAM = 480  # operations per iteration of a throughput test
BUFFER = "m6_setup_small_buffer"  # x1 = 4 KiB; loads use the first KiB, stores the third

STREAMING = ("upper bound for L1-resident streaming kernels: dot needs 2 loads per FMA; for kernels that also store "
             "see the mixes in incore.mix")
CSR = "loads of the index and row arrays of sparse kernels (CSR column indices are 32-bit integers)"
PAIR = "compilers and hand-written kernels use pair loads and stores to save instructions when they unroll"
GATHER = "the idx[i] -> x[idx[i]] path of SpMV and gather loops"
UPDATE = "loops that read what the previous iteration has just written: Gauss-Seidel sweeps, prefix sums, histograms"


def vreg(i):
    return f"{i % 24 if i % 24 < 8 else i % 24 + 8}"  # 0-7 and 16-31


def xreg(i):
    return f"{3 + i % 15}"  # 3-17


# ---- throughput: independent operations on 16 addresses of an L1-resident buffer
LOADS = {  # name: (operation number i, unit, what, explains)
    "ldrx":   (lambda i: f"ldr x{xreg(i)}, [x1, #{8 * (i % 16)}]", "load", "64-bit integer loads", CSR),
    "ldrsw":  (lambda i: f"ldrsw x{xreg(i)}, [x1, #{4 * (i % 16)}]", "load", "sign-extending 32-bit loads", CSR),
    "ldrd":   (lambda i: f"ldr d{vreg(i)}, [x1, #{8 * (i % 16)}]", "load", "64-bit floating-point loads", STREAMING),
    "ldrq":   (lambda i: f"ldr q{vreg(i)}, [x1, #{16 * (i % 16)}]", "load", "128-bit loads", STREAMING),
    "ldrd_idx": (lambda i: f"ldr d{vreg(i)}, [x1, x{2 + i % 16}, lsl #3]", "load",
                 "64-bit floating-point loads with a scaled index", GATHER),
    "ldpx":   (lambda i: f"ldp x{xreg(2 * i)}, x{xreg(2 * i + 1)}, [x1, #{16 * (i % 16)}]", "pair",
               "pair loads of two 64-bit integers", PAIR),
    "ldpd":   (lambda i: f"ldp d{vreg(2 * i)}, d{vreg(2 * i + 1)}, [x1, #{16 * (i % 16)}]", "pair",
               "pair loads of two doubles", PAIR),
    "ldpq":   (lambda i: f"ldp q{vreg(2 * i)}, q{vreg(2 * i + 1)}, [x1, #{32 * (i % 16)}]", "pair",
               "pair loads of two 128-bit vectors", PAIR),
}
STORES = {  # x3 = x1 + 2048, because the offsets of a pair store are small
    "strx":   (lambda i: f"str x2, [x3, #{8 * (i % 16)}]", "store", "64-bit integer stores", UPDATE),
    "strd":   (lambda i: f"str d0, [x3, #{8 * (i % 16)}]", "store", "64-bit floating-point stores", STREAMING),
    "strq":   (lambda i: f"str q0, [x3, #{16 * (i % 16)}]", "store", "128-bit stores", STREAMING),
    "stpx":   (lambda i: f"stp x2, x2, [x3, #{16 * (i % 16)}]", "pair", "pair stores of two 64-bit integers", PAIR),
    "stpd":   (lambda i: f"stp d0, d0, [x3, #{16 * (i % 16)}]", "pair", "pair stores of two doubles", PAIR),
    "stpq":   (lambda i: f"stp q0, q0, [x3, #{32 * (i % 16)}]", "pair", "pair stores of two 128-bit vectors", PAIR),
}
for name, (op, unit, what, why) in LOADS.items():
    e.kernel(f"{name}_ind", what=f"{what} per cycle: independent, 16 addresses in L1", explains=why,
             unit=unit, metric="ops_per_cycle", ops=STREAM, setup=BUFFER,
             init=[f"mov x{2 + k}, #{k}" for k in range(16)] if name == "ldrd_idx" else (),
             body=[op(i) for i in range(STREAM)])
# The rate above is the best case, neighbouring addresses. How it falls when loads issued together touch
# different lines depends on how L1 is divided into banks.
for stride in (32, 64, 128, 256):
    e.kernel(f"ldrq_stride_{stride}_ind",
             what=f"128-bit loads per cycle: independent, 16 addresses in L1 that are {stride} bytes apart",
             explains="L1-resident loops that load from several lines at once: columns of a small matrix, stencils "
                      "over several rows",
             unit="load", metric="ops_per_cycle", ops=STREAM, param=stride, setup=BUFFER,
             body=[f"ldr q{vreg(i)}, [x1, #{stride * (i % 16)}]" for i in range(STREAM)])
for k in (2, 3, 4):
    for skew in (0, 16, 32, 64):
        e.kernel(f"ldrq_streams_{k}_skew_{skew}_ind",
                 what=f"128-bit loads per cycle from {k} L1-resident arrays read side by side, each shifted by {skew} "
                      "bytes against the one before",
                 explains="dot, triad and stencils read several arrays in step; their alignment to each other can "
                          "decide whether the loads of a cycle collide in L1",
                 unit="load", metric="ops_per_cycle", ops=STREAM, param=skew, setup=BUFFER,
                 body=[f"ldr q{vreg(i)}, [x1, #{(i % k) * (1024 + skew) + 16 * (i // k % 8)}]" for i in range(STREAM)])
for name, (op, unit, what, why) in STORES.items():
    e.kernel(f"{name}_ind", what=f"{what} per cycle: independent, 16 addresses in L1", explains=why,
             unit=unit, metric="ops_per_cycle", ops=STREAM, setup=BUFFER,
             init=["mov x2, #0", "movi v0.2d, #0", "add x3, x1, #2048"],
             body=[op(i) for i in range(STREAM)])

# The same for stores, which the rates above show at their best too.
for name, op in (("strx", "str x2"), ("strq", "str q0")):
    e.kernel(f"{name}_stride_128_ind", what=f"stores ({op.split()[1]}) per cycle: independent, 16 addresses in L1 on different lines",
             explains=UPDATE + ", where the stores go to scattered places",
             unit="store", metric="ops_per_cycle", ops=STREAM, param=128, setup=BUFFER,
             init=["mov x2, #0", "movi v0.2d, #0", "add x3, x1, #2048"],
             body=[f"{op}, [x3, #{128 * (i % 16)}]" for i in range(STREAM)])

# Post-increment addressing: every load also updates its pointer, so eight pointers take turns to keep the
# pointer chains from being the limit. Each pointer steps forward and back. They are close together, so that the
# banks of L1 do not come into it.
e.kernel("ldrq_post_ind",
         what="128-bit loads with post-increment per cycle: 8 pointers that step forward and back in L1",
         explains="pointer-increment loops as compilers write them: does the increment cost a load slot or a cycle?",
         unit="load", metric="ops_per_cycle", ops=STREAM, setup=BUFFER,
         init=[f"add x{3 + p}, x1, #{16 * p}" for p in range(8)],
         body=[f"ldr q{vreg(i)}, [x{3 + i % 8}], #{16 if (i // 8) % 2 == 0 else -16}" for i in range(STREAM)])

# ---- load-to-use latency. How long depends on who uses the value: another load as its base address, as a
# scaled index, or an arithmetic unit.
# The rings are random on purpose. A chain through predictable values (a cell that points to itself) is
# shortened by load value prediction on the Super and Performance cores and does not show the latency.
RING = "a random ring of 509 cells in L1"
e.kernel("ldr_lat_rand", what=f"latency from a 64-bit load to a load that uses the value as its address: {RING}",
         explains="cost per hop of pointer chasing (linked lists, trees); the best case of load-to-use latency",
         unit="load", metric="cycles_per_op", ops=8, param=509,
         body=["ldr x1, [x1]"] * 8, setup="incore_setup_pointer_ring")
e.kernel("ldr_add_lat_rand", what=f"latency of a 64-bit load and an add that uses the value: {RING}",
         explains="loaded integers that enter arithmetic, e.g. a row pointer or an index with an offset (less one "
                  "cycle for the add)",
         unit="pair", metric="cycles_per_op", ops=8, param=509,
         init=["mov x3, #0"], body=["ldr x2, [x1]", "add x1, x2, x3"] * 8, setup="incore_setup_pointer_ring")
e.kernel("ldr_idx_lat_rand", what=f"latency from a load to a load that uses the value as a scaled 64-bit index: {RING}",
         explains=f"{GATHER}: the delay between loading an index and loading what it points to",
         unit="load", metric="cycles_per_op", ops=8, param=509,
         init=["mov x3, #0"], body=["ldr x3, [x1, x3, lsl #3]"] * 8, setup="incore_setup_index_ring64")
e.kernel("ldrsw_idx_lat_rand", what=f"latency from a load to a load that uses the value as a scaled 32-bit index: {RING}",
         explains=f"{GATHER}, with the 32-bit indices of CSR",
         unit="load", metric="cycles_per_op", ops=8, param=509,
         init=["mov x3, #0"], body=["ldrsw x3, [x1, x3, lsl #2]"] * 8, setup="incore_setup_index_ring32")
e.kernel("ldrd_fmov_lat_rand",
         what=f"latency of a 64-bit floating-point load plus the move of its value to an integer register: {RING}",
         explains="upper bound for how long a loaded operand takes to reach the floating-point units; the move is "
                  "included and cannot be told apart",
         unit="pair", metric="cycles_per_op", ops=8, param=509,
         body=["ldr d0, [x1]", "fmov x1, d0"] * 8, setup="incore_setup_pointer_ring")
e.kernel("ldr_lat_self", what="time per load of a chain of dependent 64-bit loads through one cell that points to itself: a perfectly predictable value",
         explains="dependent loads of repeated values run faster than the latency where the core predicts load "
                  "values; tells which latency tests and which indirect kernels can be trusted",
         unit="load", metric="cycles_per_op", ops=8,
         body=["ldr x1, [x1]"] * 8, setup="incore_setup_self_pointer")

# ---- store-to-load forwarding: a value goes through memory and an add, whose latency has to be subtracted. The
# load uses another register for the address, as it would in a loop; when it names the same register and offset
# as the store, an integer value takes a short cut.
SPILL = "values that a compiler spills to the stack and reloads"
for name, op, store, load, reg, why in (
        ("x", "add x4, x4, x5", "str x4, [x1]", "ldr x4, [x2]", "integer add", UPDATE),
        ("d", "fadd d0, d0, d1", "str d0, [x1]", "ldr d0, [x2]", "scalar fadd", UPDATE),
        ("q", "fadd v0.2d, v0.2d, v1.2d", "str q0, [x1]", "ldr q0, [x2]", "vector fadd", UPDATE),
        ("x_same_name", "add x4, x4, x5", "str x4, [x1]", "ldr x4, [x1]", "integer add", SPILL)):
    e.kernel(f"fwd_{name}_lat", what=f"store, load of the same address through {'the same' if why == SPILL else 'another'} "
                                     f"register, and {reg}: one dependent chain",
             explains=why, unit="round", metric="cycles_per_op", ops=8, setup=BUFFER,
             init=["mov x2, x1", "mov x4, #0", "mov x5, #12345", "fmov d0, #1.0", "fmov v1.2d, #1.0"],
             body=[store, load, op] * 8)

e.write()
