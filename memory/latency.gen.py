"""Latency of the memory hierarchy: dependent loads around rings of growing size."""
from m6gen import Emitter

e = Emitter(__file__)

KB, MB = 1024, 1024 * 1024
LOADS = 13  # A prime that divides none of the ring sizes: otherwise, in a small ring, every load instruction would
#             always see the same few values, which can be predicted.
SIZES = [16, 32, 48, 64, 80, 96, 112, 128, 160, 192, 256, 384, 512, 768, 1024, 1536, 2048, 3072, 4096, 6144, 7168, 8192,
         10240, 12288, 16384, 18432, 20480, 24576, 32768, 49152, 65536, 98304, 131072, 262144]  # KiB
INDIRECT = "the idx[i] -> x[idx[i]] path of SpMV and gather when x does not fit into a cache"


def label(kb):
    return f"{kb // 1024}m" if kb >= 1024 and kb % 1024 == 0 else f"{kb}k"


def chase(name, **how):
    e.kernel(name, unit="load", metric="cycles_per_op", ops=LOADS, init=["mov x9, x1", "ldr x1, [x9]"],
             body=["ldr x1, [x1]"] * LOADS, fini=["str x1, [x9]"], **how)


for kb in SIZES:
    chase(f"random_{label(kb)}", param=kb * KB, setup="memory_setup_ring_random",
          what=f"load-to-use latency on {label(kb).upper()}iB: all lines in random order"
               + (", both halves of a line on their own" if kb < 4096 else ""),
          explains=INDIRECT + ", TLB misses included")
    chase(f"paged_{label(kb)}", param=kb * KB, setup="memory_setup_ring_paged",
          what=f"average time per load on {label(kb).upper()}iB when all 128 lines of a 16 KiB page are read in random "
               "order before the next page; the prefetchers can help",
          explains=INDIRECT + ", in the best case of accesses that stay near each other and use every line of a page")
# The size is that of the lines used; the pages they lie in take eight times as much.
for mb in (1, 2, 4, 8, 16, 32, 64):
    chase(f"sparse_{mb}m", param=mb * 1024 * KB, setup="memory_setup_ring_sparse",
          what=f"load-to-use latency on {mb}MiB of lines when 16 of the 128 lines of a page are read before the next page",
          explains=INDIRECT + ", for accesses that stay near each other but use few lines of a page")

# ---- TLB reach. One line in each of N pages. The pages are D pages apart; the reach depends on that, because a TLB
# looks an address up in a set given by some bits of the page number. The same number of lines side by side in few
# pages (dense) shows what the caches contribute.
VECTOR = "reach of the TLBs and cost of a miss: gathers from a vector that spans many pages"
PLANES = "stencils and matrix columns: a loop that walks along many planes or rows touches pages that are far apart"
FAR = (2, 3, 4, 5, 6, 8, 12, 16, 24, 32)
COUNTS = (32, 48, 64, 96, 128, 160, 192, 256, 384, 512, 768, 1024, 1536, 2048, 2560, 3072, 3584, 4096, 6144, 8192, 16384)
for distance, counts, why in ((1, COUNTS, VECTOR), (8, [n for n in COUNTS if n <= 2048], PLANES),
                              (64, (4, 5, 6, 7, 8, 12, 16, 24, 32, 40, 48, 64, 96, 128), PLANES), (256, FAR, PLANES), (1024, FAR, PLANES)):
    for n in counts:
        far = f", {distance} pages apart" if distance > 1 else ""
        chase(f"pages_{n}" + (f"_by_{distance}" if distance > 1 else ""), param=n + 65536 * distance,
              setup="memory_setup_ring_one_per_page", explains=why,
              what=f"load-to-use latency with one line in each of {n} pages of 16 KiB{far}, in random order")
for n in COUNTS:
    chase(f"dense_{n}", param=n, setup="memory_setup_ring_dense", explains=VECTOR + " (for comparison)",
          what=f"load-to-use latency with {n} neighbouring lines in random order")
for stride in (1, 2, 3, 4, 6, 8, 16, 32, 64, 128, 256, -1, -2, -8):
    chase(f"stride_{'minus_' if stride < 0 else ''}{abs(stride)}", param=stride, setup="memory_setup_ring_stride",
          what=f"load-to-use latency on 64 MiB walked with a constant distance of {stride} lines",
          explains="which strides the hardware prefetcher follows: column access in a row-major matrix, "
                   "sub-sampled grids, downward sweeps")

e.write()
