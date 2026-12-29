// The HPC kernels in plain C, as a compiler turns them into code. The Makefile builds this file once with every
// compiler it knows; M6_COMPILER names the compiler and ends up in the test names, M6_KFLAGS are its options.
#include <string.h>

#include "data.h"

#define EACH_ITERATION __asm__ volatile("" ::: "memory")  // no iteration may be merged with the next

static uint64_t bits_of(double d) {
    uint64_t u;
    memcpy(&u, &d, sizeof u);
    return u;
}

static uint64_t sum(uint64_t iters, void *arg, void *unused) {
    const struct vectors *v = arg;
    const double *restrict a = v->a;
    const int64_t n = v->n;
    double s = 0;
    (void)unused;
    while (iters--) {
        for (int64_t i = 0; i < n; i++) s += a[i];
        EACH_ITERATION;
    }
    return bits_of(s);
}

static uint64_t dot(uint64_t iters, void *arg, void *unused) {
    const struct vectors *v = arg;
    const double *restrict a = v->a, *restrict b = v->b;
    const int64_t n = v->n;
    double s = 0;
    (void)unused;
    while (iters--) {
        for (int64_t i = 0; i < n; i++) s += a[i] * b[i];
        EACH_ITERATION;
    }
    return bits_of(s);
}

static uint64_t axpy(uint64_t iters, void *arg, void *unused) {
    const struct vectors *v = arg;
    double *restrict a = v->a;
    const double *restrict b = v->b;
    const int64_t n = v->n;
    (void)unused;
    while (iters--) {
        for (int64_t i = 0; i < n; i++) a[i] += 0.5 * b[i];
        EACH_ITERATION;
    }
    return 0;
}

static uint64_t triad(uint64_t iters, void *arg, void *unused) {
    const struct vectors *v = arg;
    double *restrict a = v->a;
    const double *restrict b = v->b, *restrict c = v->c;
    const int64_t n = v->n;
    (void)unused;
    while (iters--) {
        for (int64_t i = 0; i < n; i++) a[i] = b[i] + 0.5 * c[i];
        EACH_ITERATION;
    }
    return 0;
}

static uint64_t jacobi2d(uint64_t iters, void *arg, void *unused) {
    const struct grid *g = arg;
    const int64_t nx = g->nx, ny = g->ny, row = g->pitch;
    (void)unused;
    while (iters--) {
        for (int64_t j = 1; j < ny - 1; j++) {
            const double *restrict p = g->in + j * row;
            double *restrict q = g->out + j * row;
            for (int64_t i = 1; i < nx - 1; i++) q[i] = 0.25 * (p[i - 1] + p[i + 1] + p[i - row] + p[i + row]);
        }
        EACH_ITERATION;
    }
    return 0;
}

static uint64_t jacobi3d(uint64_t iters, void *arg, void *unused) {
    const struct grid *g = arg;
    const int64_t nx = g->nx, ny = g->ny, nz = g->nz, row = g->pitch, plane = row * ny;
    (void)unused;
    while (iters--) {
        for (int64_t k = 1; k < nz - 1; k++)
            for (int64_t j = 1; j < ny - 1; j++) {
                const double *restrict p = g->in + k * plane + j * row;
                double *restrict q = g->out + k * plane + j * row;
                for (int64_t i = 1; i < nx - 1; i++)
                    q[i] = 0.5 * p[i] + 0.125 * (p[i - 1] + p[i + 1] + p[i - row] + p[i + row] + p[i - plane] + p[i + plane]);
            }
        EACH_ITERATION;
    }
    return 0;
}

static uint64_t spmv(uint64_t iters, void *arg, void *unused) {
    const struct csr *m = arg;
    const int32_t *restrict end = m->row_end, *restrict col = m->col;
    const double *restrict val = m->val, *restrict x = m->x;
    double *restrict y = m->y;
    const int64_t rows = m->rows;
    (void)unused;
    while (iters--) {
        for (int64_t r = 0, i = 0; r < rows; r++) {
            double s = 0;
            for (; i < end[r]; i++) s += val[i] * x[col[i]];
            y[r] = s;
        }
        EACH_ITERATION;
    }
    return 0;
}

enum { MR = 8, NR = 6 };
static uint64_t gemm(uint64_t iters, void *arg, void *unused) {  // 8 x 6 micro-kernel on packed panels
    const struct gemm *g = arg;
    const int64_t kc = g->kc, panels = g->panels, ldc = g->ldc;
    (void)unused;
    while (iters--) {
        for (int64_t p = 0; p < panels; p++) {
            const double *restrict a = (const double *)g->a + p * MR * kc, *restrict b = g->b;
            double *restrict c = (double *)g->c + p * MR;
            double tile[NR][MR] = {{0}};
            for (int64_t k = 0; k < kc; k++)
                for (int j = 0; j < NR; j++)
                    for (int i = 0; i < MR; i++) tile[j][i] += a[k * MR + i] * b[k * NR + j];
            for (int j = 0; j < NR; j++)
                for (int i = 0; i < MR; i++) c[j * ldc + i] += tile[j][i];
        }
        EACH_ITERATION;
    }
    return 0;
}

int kernels_setup_vectors(const struct m6_test *, struct m6_args *);
int kernels_setup_grid(const struct m6_test *, struct m6_args *);
int kernels_setup_csr(const struct m6_test *, struct m6_args *);
int kernels_setup_gemm_double(const struct m6_test *, struct m6_args *);
int kernels_verify_sum(const struct m6_test *, const struct m6_args *, uint64_t);
int kernels_verify_dot(const struct m6_test *, const struct m6_args *, uint64_t);
int kernels_verify_axpy(const struct m6_test *, const struct m6_args *, uint64_t);
int kernels_verify_triad(const struct m6_test *, const struct m6_args *, uint64_t);
int kernels_verify_jacobi2d(const struct m6_test *, const struct m6_args *, uint64_t);
int kernels_verify_jacobi3d(const struct m6_test *, const struct m6_args *, uint64_t);
int kernels_verify_spmv(const struct m6_test *, const struct m6_args *, uint64_t);
int kernels_verify_gemm_double(const struct m6_test *, const struct m6_args *, uint64_t);

// Sizes as in the assembly versions (vector, stencil, spmv, gemm).
#define GRID(nx, ny, nz) ((nx) + 4096 * (int64_t)(ny) + 4096 * 4096 * (int64_t)(nz))
#define CSR(length, log_columns, rows) ((length) + 1024 * (log_columns) + 65536 * (int64_t)(rows))
#define TILE(kc, panels) (MR + 64 * NR + 4096 * (int64_t)(kc) + 4096 * 4096 * (int64_t)(panels))

#define TEST(KERNEL, CASE, UNIT, OPS, PARAM, SETUP, VERIFY, WHAT)                                                    \
    {.name = "kernels.compiled." #KERNEL "_" CASE "_" M6_COMPILER, .what = WHAT ", " __VERSION__ " " M6_KFLAGS,     \
     .explains = "what a compiler makes of the kernel, against the assembly version", .unit = UNIT,                 \
     .metric = "ops_per_cycle", .fn = KERNEL, .ops_per_iter = OPS, .param = PARAM, .setup = SETUP, .verify = VERIFY}
#define VECTOR(KERNEL, WHAT)                                                                                         \
    TEST(KERNEL, "l1", "element", (8 << 10) / 8, 8 << 10, kernels_setup_vectors, kernels_verify_##KERNEL, WHAT),     \
        TEST(KERNEL, "l2", "element", (2 << 20) / 8, 2 << 20, kernels_setup_vectors, kernels_verify_##KERNEL, WHAT), \
        TEST(KERNEL, "mem", "element", (64 << 20) / 8, 64 << 20, kernels_setup_vectors, kernels_verify_##KERNEL, WHAT)
#define JACOBI(KERNEL, SIZE, NX, NY, NZ, POINTS, WHAT)                                                               \
    TEST(KERNEL, SIZE, "point", POINTS, GRID(NX, NY, NZ), kernels_setup_grid, kernels_verify_##KERNEL, WHAT)
#define SPMV(CASE, LENGTH, LOG, NONZEROS, WHAT)                                                                      \
    TEST(spmv, CASE, "nonzero", NONZEROS, CSR(LENGTH, LOG, (NONZEROS) / ((LENGTH) ? (LENGTH) : 8)),                  \
         kernels_setup_csr, kernels_verify_spmv, WHAT)

static const struct m6_test tests[] = {
    VECTOR(sum, "s += a[i]"),
    VECTOR(dot, "s += a[i] * b[i]"),
    VECTOR(axpy, "a[i] += s * b[i]"),
    VECTOR(triad, "a[i] = b[i] + s * c[i]"),
    JACOBI(jacobi2d, "l1", 78, 18, 1, 76 * 16, "5-point Jacobi sweep"),
    JACOBI(jacobi2d, "l2", 494, 514, 1, 492 * 512, "5-point Jacobi sweep"),
    JACOBI(jacobi2d, "mem", 1006, 4095, 1, 1004 * 4093, "5-point Jacobi sweep"),
    JACOBI(jacobi3d, "l1", 46, 9, 6, 44 * 7 * 4, "7-point Jacobi sweep"),
    JACOBI(jacobi3d, "l2", 46, 33, 162, 44 * 31 * 160, "7-point Jacobi sweep"),
    JACOBI(jacobi3d, "mem", 142, 129, 450, 140 * 127 * 448, "7-point Jacobi sweep"),
    SPMV("rows_of_8_l1", 8, 10, 1 << 10, "CSR product, 8 nonzeros per row"),
    SPMV("rows_of_64_l1", 64, 10, 1 << 10, "CSR product, 64 nonzeros per row"),
    SPMV("rows_random_l1", 0, 10, 1 << 10, "CSR product, 1 to 15 nonzeros per row"),
    SPMV("rows_of_64_l2", 64, 18, 1 << 17, "CSR product, 64 nonzeros per row"),
    SPMV("rows_random_l2", 0, 18, 1 << 17, "CSR product, 1 to 15 nonzeros per row"),
    SPMV("rows_random_mem", 0, 23, 1 << 22, "CSR product, 1 to 15 nonzeros per row"),
    TEST(gemm, "8x6_l1", "flop", 2 * 16 * 6 * 256, TILE(256, 2), kernels_setup_gemm_double, kernels_verify_gemm_double,
         "double-precision GEMM micro-kernel 8 x 6, depth 256, 2 panels, columns of C 128 bytes apart"),
    TEST(gemm, "8x6_l2", "flop", 2 * 1024 * 6 * 256, TILE(256, 128), kernels_setup_gemm_double, kernels_verify_gemm_double,
         "double-precision GEMM micro-kernel 8 x 6, depth 256, 128 panels, columns of C 8320 bytes apart"),
};

static void add_tests(void) {
    for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) m6_add_test(&tests[i]);
}
M6_REGISTER(add_tests);
