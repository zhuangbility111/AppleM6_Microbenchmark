"""Bandwidth of the memory hierarchy: loads, stores and copies over arrays of growing size.

One iteration of a kernel passes once over the whole footprint (t->param bytes). Bytes are those the program
reads and writes; what the hardware moves in addition (a line that is read before it is written) is not counted."""
from m6gen import Emitter

e = Emitter(__file__)

KB = 1024
SIZES = [16, 32, 48, 64, 96, 128, 256, 512, 1024, 2048, 4096, 6144, 8192, 12288, 16384, 20480, 24576, 32768, 65536,
         131072, 262144, 524288]  # KiB. The caches (20 MiB of L2 and what is behind it) can keep part of an array that is
#                                   only a few times larger; the bandwidth of the memory itself shows at the largest sizes.


def label(kb):
    return f"{kb // 1024}m" if kb >= 1024 and kb % 1024 == 0 else f"{kb}k"


def loop(name, kb, arrays, inner, step=128, shift=0, offsets=(), **how):
    """One pass over `arrays` arrays of equal length that together take kb KiB; every pass of the inner loop moves on
    by `step` bytes. x3 runs through the first array, x4 through the second, x6 is the end of the first; x13, x14, ...
    run at the given offsets ahead of x3. The first array starts `shift` bytes after the start of a line."""
    length = kb * KB // arrays // step * step - (step if shift else 0)
    passes = length // step
    pointers = [f"x{3 + k}" for k in range(arrays)] + [f"x{13 + k}" for k in range(len(offsets))]
    start = [f"mov x{3 + k}, x{1 + k}" for k in range(arrays)] + [f"add x{13 + k}, x1, #{o}" for k, o in enumerate(offsets)]
    inner = inner + [f"add {p}, {p}, #{step}" for p in pointers] + ["cmp x3, x6", "b.ne 2b"]
    e.kernel(f"{name}_{label(kb)}", unit="byte", metric="ops_per_cycle", ops=length * arrays, param=kb * KB,
             setup="memory_setup_arrays" if arrays > 1 else "memory_setup_array",
             init=[f"add x1, x1, #{shift}", f"movz x7, #{length & 0xffff}", f"movk x7, #{length >> 16}, lsl #16",
                   "add x6, x1, x7", "movi v31.2d, #0"],
             body=start + ["2:"] + inner, loops=[(1, start), (passes, inner)], **how)


def ldp(ptr, count=4):
    return [f"ldp q{(2 * i) % 24}, q{(2 * i) % 24 + 1}, [x{ptr}, #{32 * i}]" for i in range(count)]


def stp(ptr, count=4):
    return [f"stp q{(2 * i) % 24}, q{(2 * i) % 24 + 1}, [x{ptr}, #{32 * i}]" for i in range(count)]


def zeros(count=4, op="stp"):
    return [f"{op} q31, q31, [x3, #{32 * i}]" for i in range(count)]


READ = "reductions (sum, dot) over arrays that do not fit into L1"
WRITE = "loops that fill or initialise arrays, and the write half of every update"
UPDATE = "axpy and other updates in place: writing back a line that has been read anyway"
COPY = "copy, and with it every kernel that reads one array and writes another"
TRIAD = "STREAM triad, the standard for streaming kernels with two inputs and one output"

for kb in SIZES:
    where = f"{label(kb).upper()}iB"
    loop("load", kb, 1, ldp(3), what=f"bytes loaded per cycle, {where} read in order", explains=READ)
    loop("store", kb, 1, zeros(), what=f"bytes stored per cycle, {where} written in order", explains=WRITE)
    loop("update", kb, 1, ldp(3) + stp(3),
         what=f"bytes updated per cycle, {where} loaded and stored back in order (every byte counted once)", explains=UPDATE)
    loop("copy", kb, 2, ldp(4) + stp(3),
         what=f"bytes loaded and stored per cycle, copy between two arrays of together {where}", explains=COPY)

# ---- Streaming stores depend on how the loop is written. (1) Every pass of the loops above moves on by one line of
# 128 bytes. Unrolled twice as far, so that every store instruction skips a line from one pass to the next, the
# same stores can be much slower. (2) Arrays whose first element to be written is not aligned, as the first inner
# point of a grid. (3) Non-temporal stores, and zeroing the line (dc zva clears 64 bytes) before it is written.
#
# On S and P plain stores to memory are fast at first and settle at about half that speed after 0.1 to 0.2 s, with occasional
# returns to the fast state. The tests run for 0.3 s before they are timed, so that their numbers are those of a loop that goes on.
#
# Do ordinary stores read the line before they write it? Not if one core stores faster than it loads. Otherwise a team
# of threads that saturates the memory (--threads) shows it: stores that read first then get half the bandwidth of
# loads, non-temporal stores and dc zva alone.
SHAPE = WRITE + "; how to write such a loop"
for kb in (32, 2048, 131072, 524288):
    where = f"{label(kb).upper()}iB"
    loop("load_by_256", kb, 1, ldp(3, 8), step=256, explains=READ + "; how to write such a loop",
         what=f"bytes loaded per cycle, {where} read in order, 256 bytes per pass of the loop")
    loop("store_by_256", kb, 1, zeros(8), step=256, explains=SHAPE,
         what=f"bytes stored per cycle, {where} written in order, 256 bytes per pass of the loop")
    loop("copy_by_256", kb, 2, ldp(4, 8) + stp(3, 8), step=256, explains=COPY + "; how to write such a loop",
         what=f"bytes loaded and stored per cycle, copy between two arrays of together {where}, 256 bytes per pass")
    loop("store_shifted", kb, 1, zeros(), shift=8, explains=SHAPE,
         what=f"bytes stored per cycle, {where} written in order from 8 bytes after the start of a line")
    loop("store_nt", kb, 1, zeros(op="stnp"), explains=SHAPE,
         what=f"bytes stored per cycle, {where} written in order with non-temporal stores")
    loop("store_zva", kb, 1, ["dc zva, x3", "dc zva, x13"] + zeros(), offsets=(64,), explains=SHAPE,
         what=f"bytes stored per cycle, {where} written in order after zeroing with dc zva")
    loop("zva_only", kb, 1, ["dc zva, x3", "dc zva, x13"], offsets=(64,), explains=SHAPE,
         what=f"bytes zeroed per cycle, {where} in order with dc zva alone")

# ---- A line that moves between L2 and L1 also occupies L1. A loop that loads every vector several times is limited
# by its loads and not by the bandwidth; what it takes longer than with all data in L1 is this cost. It grows a little with the
# number of loads, so reading is measured with four per vector, about as many as the kernels have. With stores beside them, four
# would come close to the bandwidth on S: the cost of a written line is the difference between two loops with eight.
AGAIN = ("stencils and other kernels that touch their data several times: how much slower they get when the data comes from "
         "beyond L1 although bandwidth is not the limit")
for kb in (32, 4096, 131072):
    where = f"{label(kb).upper()}iB"
    for times, name in ((4, "reload"), (8, "reload_8")):
        loop(name, kb, 1, ldp(3) * times, explains=AGAIN,
             what=f"bytes read per cycle, {where} read in order, every vector loaded {times} times (counted once)")
    loop("reload_copy", kb, 2, ldp(4) * 8 + stp(3), explains=AGAIN + "; what the lines they write add",
         what=f"bytes read and written per cycle, copy between two arrays of together {where}, every vector loaded 8 times (counted once)")

# ---- One element of every line, S lines apart, as in a walk down a column of a matrix stored by rows. The loads do not depend
# on each other, so that they overlap even where no prefetcher helps. All lines of the footprint are read, S sweeps in turn.
# The distances are odd numbers of lines. With a multiple of the page size (128 lines) all lines of a sweep have the same place in
# their pages and compete for the same sets of the caches; that case, a matrix whose rows are a power of two of bytes long, is
# measured as well.
for s in (1, 5, 9, 33, 129, 513, 128, 512):
    kb, n = 131072, 131072 * KB // 128 // s
    start = ["mov x5, x1", f"mov x6, #{s}", f"movz x7, #{128 * s & 0xffff}", f"movk x7, #{128 * s >> 16}, lsl #16"]
    sweep, again = ["mov x3, x5", f"movz x17, #{n & 0xffff}", f"movk x17, #{n >> 16}, lsl #16", "add x5, x5, #128"], ["subs x6, x6, #1", "b.ne 2b"]
    inner = ["ldr d0, [x3]", "add x3, x3, x7", "fadd d1, d1, d0", "subs x17, x17, #1", "b.ne 3b"]
    e.kernel(f"column_{s}_{label(kb)}", unit="line", metric="cycles_per_op", ops=n * s, param=kb * KB, setup="memory_setup_array",
             what=f"cycles per line when one double of each line of {label(kb).upper()}iB is added up, {s} line{'s' if s > 1 else ''} from one to the next"
                  + (": the same place in every page" if s % 128 == 0 else ""),
             explains="walks down a column of a matrix stored by rows, or over one component of an array of structures",
             init=["movi d1, #0"], body=start + ["2:"] + sweep + ["3:"] + inner + again, loops=[(1, start), (s, sweep + again), (n * s, inner)])

# ---- How many streams do the prefetchers follow? K separate parts of the footprint are read side by side.
for kb, k in [(131072, k) for k in (1, 2, 3, 4, 6, 8, 10, 12, 14)] + [(4096, k) for k in (1, 2, 3, 4, 6, 8)]:
    # The parts are five lines more than a whole number of pages apart. Streams a multiple of the page size apart would
    # all use the same sets of the L1 cache at the same time, which is another effect than the one asked for here.
    pages = kb * KB // k // 16384 - 1
    if kb >= 131072:
        # With streams one page less than a multiple of 64 pages apart, P sometimes gets a fraction of the bandwidth
        # (docs/results.md, open questions). This distance was never slow.
        pages -= (pages - 40) % 64
    part = pages * 16384 + 5 * 128
    passes = part // 128
    ptr = range(3, 3 + k)  # x17 counts the passes, so at most 14 streams
    start = [f"mov x{ptr[0]}, x1"] + [f"add x{ptr[i]}, x{ptr[i - 1]}, x2" for i in range(1, k)]
    start += [f"movz x17, #{passes & 0xffff}", f"movk x17, #{passes >> 16}, lsl #16"]
    inner = [line for p in ptr for line in ldp(p)] + [f"add x{p}, x{p}, #128" for p in ptr] + ["subs x17, x17, #1", "b.ne 2b"]
    e.kernel(f"load_streams_{k}_{label(kb)}", unit="byte", metric="ops_per_cycle", ops=passes * 128 * k, param=kb * KB,
             setup="memory_setup_array",
             what=f"bytes loaded per cycle from {label(kb).upper()}iB read as {k} parallel stream{'s' if k > 1 else ''}",
             explains="stencils and multi-array updates read many streams at once: how many the prefetchers sustain",
             init=[f"movz x2, #{part & 0xffff}", f"movk x2, #{part >> 16}, lsl #16"],
             body=start + ["2:"] + inner, loops=[(1, start), (passes, inner)])

e.write()
