# memory: parameters of the memory hierarchy

These tests measure what lies beyond L1: latency and bandwidth of each cache level, hardware prefetching, write policy, the TLB, the number of cache misses handled in parallel, and the saturation of bandwidth with multiple threads.

- Test names start with `memory.`, and here, too, `explains` is required.
- The size of the data or the stride is given by `param` in the declaration, with one test per size.
- Latencies are given in cycles, but the latency of memory is by nature a time: to compare the tiers, look at `ns_per_op`. E has to be measured with `--e-mode fill`; otherwise its clock varies.
- On large pointer rings, every run goes on from where the last one stopped; otherwise the data would still be in the caches.
- L1 (and the private L2 of S) stores the two halves of a line separately. Pointer rings smaller than 4 MiB have two pointers per line, because the capacity would otherwise appear twice as large; larger rings have one per line.
- Every S core has another level of its own in front of the shared L2, about 1.5 MB: when two S threads each walk around a ring of 1 MiB, the cycles per access of each thread do not change (probe, 2026-12-29).
- How the bandwidth changes with the number of threads is measured with the same `memory.stream.*` tests plus `--threads`, using the 128 MiB arrays (smaller ones would partly hit the caches, and for larger ones there is not enough memory). If a test, together with all its threads, needs more than a third of the physical memory, `m6bench` exits at once.

| File | Contents |
|---|---|
| `latency.gen.py` | latency of random accesses (fully random, random page by page, only a few lines of each page), reach of the TLB, prefetching at a constant stride |
| `stream.gen.py` | bandwidth of reading and writing in order, of in-place updates and of copies; effect of the way the loop is written, of misalignment, of non-temporal stores and of `dc zva`; how much longer a loop limited by its loads takes for every line it reads or writes; taking one number every few lines (access by columns); number of parallel streams |
| `sme.gen.py` | bandwidth in streaming mode, with ordinary and with non-temporal stores; moving rows and columns of ZA to and from memory |
| `mlp.gen.py` | K independent pointer chains; independent random accesses, on their own, each with two L1 loads, or each with two floating-point adds: how many cache misses are in flight at the same time, and what limits them |
| `setup.c` | pointer rings and arrays |
