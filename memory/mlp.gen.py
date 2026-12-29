"""Memory-level parallelism: how many cache misses a core works on at the same time."""
from m6gen import Emitter

e = Emitter(__file__)

MB = 1 << 20
SPARSE = "SpMV and gather with x beyond the caches: their speed is the latency divided by the misses that overlap"
REGS = [r for r in range(2, 29) if r not in (9, 18)]  # one register per chain; x9 keeps the address of the positions

# K independent chains of dependent loads around the same random ring, started at K equidistant points.
for size, label in ((4 * MB, "4m"), (256 * MB, "256m")):
    for k in (1, 2, 4, 8, 12, 16, 20, 24):
        regs, hops = REGS[:k], max(1, 24 // k)
        e.kernel(f"chains_{k}_{label}",
                 what=f"cycles per load of {k} independent chain{'s' if k > 1 else ''} of dependent loads in random order "
                      f"over {label.upper()}iB",
                 explains=SPARSE, unit="load", metric="cycles_per_op", ops=k * hops, param=size, setup="memory_setup_ring_chains",
                 init=["mov x9, x1"] + [f"ldr x{r}, [x9, #{8 * i}]" for i, r in enumerate(regs)],
                 body=[f"ldr x{r}, [x{r}]" for r in regs] * hops,
                 fini=[f"str x{r}, [x9, #{8 * i}]" for i, r in enumerate(regs)])

# Loads from random addresses that do not depend on each other: as many overlap as the core can handle. The addresses come from four
# linear congruential generators; from 1 MiB on computing them is not the limit. In the second form every random load comes with
# two loads that hit L1, as in SpMV, where the matrix entry and its column are loaded too: they take places in the load queue, so
# that fewer misses overlap. They write vector registers: together with the address generator that makes three integer results per
# random load, as many as SpMV has. In the third form two scalar floating-point additions take the place of these loads. They need
# the same registers and the same number of instructions; what only the loads need is a place in the load queue and an entry of
# the reorder buffer each. Which of the two limits follows from the sizes of both (incore.window.load_*).
SIZES = ((17, "1m"), (19, "4m"), (21, "16m"), (23, "64m"), (25, "256m"))
BESIDE = {
    "": ("", lambda i: []),
    "and_2_": (", each accompanied by two loads that hit L1",
               lambda i: [f"ldr d{(2 * i + k) % 32}, [x9, #{8 * ((2 * i + k) % 5)}]" for k in range(2)]),
    "and_2_fadds_": (", each accompanied by two scalar floating-point additions", lambda i: [f"fadd d{(2 * i + k) % 30}, d30, d31" for k in range(2)]),
}
for log2, label, form in [(n, lab, f) for f in BESIDE for n, lab in (SIZES if f != "and_2_fadds_" else SIZES[-2:])]:
    what, beside = BESIDE[form]
    e.kernel(f"gather_{form}{label}",
             what=f"cycles per load from independent random addresses in {label.upper()}iB" + what,
             explains=SPARSE, unit="load", metric="cycles_per_op", ops=16, param=8 << log2, setup="memory_setup_gather",
             # x9 = {array, state of the generators}; the states are kept so that every run draws new addresses
             init=["mov x9, x1", "ldr x1, [x9]", "ldp x3, x4, [x9, #8]", "ldp x5, x6, [x9, #24]",
                   "movz x7, #0x7F2D", "movk x7, #0x4C95, lsl #16", "movk x7, #0xF42D, lsl #32", "movk x7, #0x5851, lsl #48",
                   "movz x8, #0x8B4F", "movk x8, #0x1405, lsl #16", "fmov d30, #1.0", "fmov d31, #1.0"],
             body=[line for i in range(16) for line in (
                 f"madd x{3 + i % 4}, x{3 + i % 4}, x7, x8", f"lsr x10, x{3 + i % 4}, #{64 - log2}",
                 f"ldr x{11 + i % 7}, [x1, x10, lsl #3]",
                 *beside(i))],
             fini=["stp x3, x4, [x9, #8]", "stp x5, x6, [x9, #24]"])

e.write()
