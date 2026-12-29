# kernels: HPC kernels

These are what the project sets out to explain: reductions, axpy/triad, stencils, SpMV and small-matrix GEMM.

- The point of the hand-written assembly versions is that their instruction sequence is known; they are not the fastest way to write these kernels. The generator also exports how many times each piece of code is executed, for use by `model/`.
- The compiled versions (`compiled.c`) are the same kernels written in plain C, compiled once with the system's clang and once with Homebrew's clang; the compiler version and options are given in the `what` of the test.
- Every kernel has a verify function, and `make check` compares the result of one iteration with plain C, value by value. The data consists of small multiples of powers of 2, so that sums do not depend on the order and exact equality can be required.
- `l1`, `l2` and `mem` in a name stand for the level that holds the data, and this is true on all three tiers. The amount of data for `l2` is chosen larger than the private L2 of S (about 1.5 MB). The GEMM on SME is an exception (A takes 1 MB): the matrix unit does not go through that level.
- The distance between the rows of a grid and the distance between the columns of C in GEMM are both an odd number of cache lines. When the row distance is a power of 2, the same stencil is a few percent slower (address conflicts in L1). When the column distance is 8 KiB, the GEMM on SME takes 16% (double precision) to 23% (single precision) more time on S and P, and 2%–3% more on E (probe, 2026-12-29).
- GEMM has at least two panels of A, so that the same result tile is never updated twice in a row. Otherwise, loading the tile would have to wait for the stores that have just written it, which does not happen in a real GEMM.
- `unit` is the natural unit of work of the kernel (`element`, `point`, `nonzero`, `flop`).

| File | Contents |
|---|---|
| `vector.gen.py` | sum, dot (with different numbers of accumulators), axpy, triad |
| `stencil.gen.py` | two-dimensional 5-point and three-dimensional 7-point Jacobi |
| `spmv.gen.py` | CSR with rows of constant length and of random length; for long rows also versions with two nonzeros per pass of the loop and with 4 partial sums per row |
| `gemm.gen.py` | the 8×4, 8×5 and 8×6 micro-kernels in NEON |
| `smegemm.gen.py` | micro-kernels with SME outer products, 16×16 in double precision and 32×32 in single precision; also with deeper panels, and with every column of C in a page of its own |
| `smevector.gen.py` | dot and triad in streaming mode, computed in ZA; triad with ordinary or non-temporal stores |
| `compiled.c` | C versions of the kernels above |
| `data.h`, `setup.c` | data and verification |
