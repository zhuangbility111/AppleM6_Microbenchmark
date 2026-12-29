// Data of the HPC kernels, shared by the setup and verify functions and by the compiled versions. The
// assembly versions read the same structs, so the order of the fields matters.
#ifndef KERNELS_DATA_H
#define KERNELS_DATA_H

#include "m6.h"

struct vectors {
    double *a, *b, *c;  // offsets 0, 8, 16
    int64_t n;          // elements of each array
};

struct grid {
    double *in, *out;     // offsets 0, 8
    int64_t nx, ny, nz;   // points in every direction, boundary included; nz = 1 for two dimensions
    int64_t pitch;        // distance of two rows in points: nx rounded up to whole lines of 16 points
};

struct csr {
    const int32_t *row_end;  // offset 0: for every row the index of the first nonzero after it
    const int32_t *col;      // 8
    const double *val, *x;   // 16, 24
    double *y;               // 32
    int64_t rows, nonzeros, columns;
};

struct gemm {
    const void *a, *b;    // offsets 0, 8: packed panels
    void *c;              // 16: result, column by column
    int64_t mr, nr, kc, panels;
    int64_t ldc;          // distance of two columns of c in elements, an odd number of lines
};

#endif
