# incore: in-core parameters

These tests measure parameters inside a single core: pipeline width, number of execution units of each kind, instruction latencies, loads and stores per cycle, the out-of-order window, and the SME unit. All data stays in L1 (except for the cache misses of the window tests), and results are in cycles.

- Test names start with `incore.`, and `incore.<area>.*` is defined in `<area>.gen.py`; setup functions go into `setup.c`.
- Every test must state `explains`: which behavior of which HPC kernel it explains. A test for which this cannot be written does not go in here.
- For how to write a test and for the suffixes of the names, see `docs/framework.md`, section 4.

| File | Contents |
|---|---|
| `pipe.gen.py` | pipeline width |
| `int.gen.py` | integer operations: latency and number per cycle; variants mixed with `nop` |
| `branch.gen.py` | cycles per iteration of a loop of N instructions; cost of a misprediction; cost of each end of an inner loop, with rows of constant or random length |
| `ldst.gen.py` | number of loads and stores of each kind per cycle, and how it changes with the distance between the addresses and the number of arrays accessed side by side; load-to-use and store-to-load latency |
| `fp.gen.py` | scalar floating-point and NEON operations: latency and number per cycle; K accumulators; latency of a chain with unrelated operations between its links |
| `mix.gen.py` | how many operations per cycle a mix of two or three kinds reaches, to see whether they share units |
| `window.gen.py` | out-of-order window: number of instructions in flight at the same time, number of entries of the reorder buffer, capacity of the registers, the schedulers and the load/store queues, most of them with two methods; chains of FMAs, one after the other |
| `sme.gen.py` | SME: entering and leaving streaming mode, outer products, 512-bit vectors, reading and writing ZA, round trips between the unit and the core |
| `setup.c` | random rings, small buffers, sequences of row lengths |
