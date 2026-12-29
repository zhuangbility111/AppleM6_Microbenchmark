"""Bandwidth of loads and stores in streaming mode (SME), over footprints of growing size.

The counterpart of memory/stream.gen.py for the SME unit. The arrays are walked through: rewriting the same few lines
again and again, as a test in L1 would, is much slower than any real stream of stores."""
from m6gen import Emitter

e = Emitter(__file__, arch="armv9.2-a+sme2+sme-f64f64")

KB = 1024
STEP = 256  # four vectors of 512 bits
SIZES = [16, 32, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 131072, 524288]  # KiB
WHY = ("kernels in streaming mode on data beyond L1, and GEMM packing and loading its tiles: whether the SME unit gets more "
       "bandwidth than NEON")


def label(kb):
    return f"{kb // 1024}m" if kb >= 1024 else f"{kb}k"


def loop(name, kb, arrays, inner, what, step=STEP, init=(), explains=WHY):
    """One pass over `arrays` arrays of equal length that together take kb KiB; x3 runs through the first, x4 the second."""
    length = kb * KB // arrays // step * step
    start = [f"mov x{3 + k}, x{1 + k}" for k in range(arrays)]
    inner = inner + [f"add x{3 + k}, x{3 + k}, #{step}" for k in range(arrays)] + ["cmp x3, x6", "b.ne 2b"]
    e.kernel(f"{name}_{label(kb)}", unit="byte", metric="ops_per_cycle", ops=length * arrays, param=kb * KB, streaming=True,
             setup="memory_setup_arrays" if arrays > 1 else "memory_setup_array", what=what, explains=explains,
             init=["ptrue pn8.d", "ptrue p0.d", "mov w12, #0", f"movz x7, #{length & 0xffff}", f"movk x7, #{length >> 16}, lsl #16", "add x6, x1, x7",
                   *(f"fmov z{r}.d, #1.0" for r in range(4)), *init],
             body=start + ["2:"] + inner, loops=[(1, start), (length // step, inner)])


for kb in SIZES:
    where = f"{label(kb).upper()}iB"
    loop("load", kb, 1, ["ld1d {z0.d-z3.d}, pn8/z, [x3]"], f"bytes loaded per cycle in streaming mode, {where} read in order")
    loop("store", kb, 1, ["st1d {z0.d-z3.d}, pn8, [x3]"], f"bytes stored per cycle in streaming mode, {where} written in order")
    loop("copy", kb, 2, ["ld1d {z4.d-z7.d}, pn8/z, [x4]", "st1d {z4.d-z7.d}, pn8, [x3]"],
         f"bytes loaded and stored per cycle in streaming mode, copy between two arrays of together {where}")
# Ordinary streaming stores read a line from memory before they write it, non-temporal ones do not.
for kb in (1024, 4096, 131072, 524288):
    where, why = f"{label(kb).upper()}iB", WHY + "; which store instruction to use for data that goes to memory"
    loop("store_nt", kb, 1, ["stnt1d {z0.d-z3.d}, pn8, [x3]"], explains=why,
         what=f"bytes stored per cycle in streaming mode with non-temporal stores, {where} written in order")
    loop("copy_nt", kb, 2, ["ld1d {z4.d-z7.d}, pn8/z, [x4]", "stnt1d {z4.d-z7.d}, pn8, [x3]"], explains=why,
         what=f"bytes loaded and stored per cycle in streaming mode, copy with non-temporal stores between two arrays of together {where}")
TILE = "GEMM on the matrix unit: fetching the block of C into the tiles and writing it back"
OFFSETS = [2, 4, 5, 8, 9, 10, 11, 13, 14, 15, 16, 17, 19, 20, 21, 22]  # registers with 0, 64, ... 960 bytes, in doubles
for kb in (32, 1024):
    where = f"{label(kb).upper()}iB"
    loop("store_za", kb, 1, [f"str za[w12, {i}], [x3, #{i}, mul vl]" for i in range(16)], step=1024,
         what=f"bytes stored per cycle from rows of ZA (str za), {where} written in order")
    # The slices of the 8 tiles of doubles: 2 rows (h) or columns (v) of each, one instruction per slice
    for way, slices in (("h", "rows"), ("v", "columns")):
        for op, word, pred in (("ld1d", "load", "/z"), ("st1d", "store", "")):
            loop(f"{word}_tile_{slices}", kb, 1,
                 [f"{op} {{za{i // 2}{way}.d[w12, {i % 2}]}}, p0{pred}, [x3, x{r}, lsl #3]" for i, r in enumerate(OFFSETS)], step=1024,
                 init=[f"mov x{r}, #{8 * i}" for i, r in enumerate(OFFSETS)], explains=TILE,
                 what=f"bytes {word}{'d' if word == 'store' else 'ed'} per cycle, one {slices[:-1]} of a ZA tile per instruction, {where} in order")

e.write()
