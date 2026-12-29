// Data for the HPC kernels and plain C versions that check their results. All values are small multiples of
// powers of two, so sums and products are exact and do not depend on the order of the operations.
#include <math.h>
#include <string.h>

#include "data.h"

enum { LINE = 128, PAGE = 16384 };

static double value(int64_t i, int64_t period) { return 1.0 + 0.25 * (double)(i % period); }

// ---- vectors: t->param is the size of every array in bytes. The arrays do not start at the same offset within
// a page, so that they do not compete for the same cache sets.
int kernels_setup_vectors(const struct m6_test *t, struct m6_args *args) {
    struct vectors *v = m6_scratch_alloc(sizeof *v);
    const size_t bytes = (size_t)t->param;
    v->n = t->param / (int64_t)sizeof(double);
    double **array[] = {&v->a, &v->b, &v->c};
    for (int k = 0; k < 3; k++) *array[k] = (double *)((char *)m6_scratch_alloc(bytes + PAGE) + k * 5 * LINE);
    for (int64_t i = 0; i < v->n; i++) v->a[i] = value(i, 7), v->b[i] = value(i, 5), v->c[i] = value(i, 3);
    args->a = v;
    return 0;
}

static double as_double(uint64_t bits) {
    double d;
    memcpy(&d, &bits, sizeof d);
    return d;
}

int kernels_verify_sum(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {
    const struct vectors *v = args->a;
    double s = 0;
    (void)t;
    for (int64_t i = 0; i < v->n; i++) s += value(i, 7);
    return as_double(returned) != s;
}

int kernels_verify_dot(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {
    const struct vectors *v = args->a;
    double s = 0;
    (void)t;
    for (int64_t i = 0; i < v->n; i++) s += value(i, 7) * value(i, 5);
    return as_double(returned) != s;
}

int kernels_verify_axpy(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {  // a += 0.5 b
    const struct vectors *v = args->a;
    (void)t, (void)returned;
    for (int64_t i = 0; i < v->n; i++)
        if (v->a[i] != value(i, 7) + 0.5 * value(i, 5) || v->b[i] != value(i, 5)) return 1;
    return 0;
}

int kernels_verify_triad(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {  // a = b + 0.5 c
    const struct vectors *v = args->a;
    (void)t, (void)returned;
    for (int64_t i = 0; i < v->n; i++)
        if (v->a[i] != value(i, 5) + 0.5 * value(i, 3)) return 1;
    return 0;
}

// ---- grids: t->param = nx + 4096 ny + 4096^2 nz. Rows are padded so that the first inner point of every row is
// at the start of a line, as codes that care for speed lay out their grids.
int kernels_setup_grid(const struct m6_test *t, struct m6_args *args) {
    struct grid *g = m6_scratch_alloc(sizeof *g);
    g->nx = t->param % 4096;
    g->ny = t->param / 4096 % 4096;
    g->nz = t->param / 4096 / 4096;
    g->pitch = (g->nx + 15) / 16 * 16;
    const int64_t n = g->pitch * g->ny * g->nz;
    const size_t bytes = (size_t)n * sizeof(double) + PAGE;
    g->in = (double *)((char *)m6_scratch_alloc(bytes) + LINE) - 1;
    g->out = (double *)((char *)m6_scratch_alloc(bytes) + 6 * LINE) - 1;
    for (int64_t i = 0; i < n; i++) g->in[i] = value(i, 11), g->out[i] = -1;
    args->a = g;
    return 0;
}

static int grid_is_wrong(const struct grid *g, double centre, double neighbour) {
    const int64_t row = g->pitch, plane = g->pitch * g->ny, dims = g->nz > 1 ? 3 : 2;
    for (int64_t k = 0; k < g->nz; k++)
        for (int64_t j = 0; j < g->ny; j++)
            for (int64_t i = 0; i < g->nx; i++) {
                const double *p = &g->in[k * plane + j * row + i];
                double want = -1;  // the boundary is not written
                if (i > 0 && i < g->nx - 1 && j > 0 && j < g->ny - 1 && (dims == 2 || (k > 0 && k < g->nz - 1))) {
                    want = p[-1] + p[1] + p[-row] + p[row];
                    if (dims == 3) want += p[-plane] + p[plane];
                    want = neighbour * want + centre * p[0];
                }
                if (g->out[k * plane + j * row + i] != want) return 1;
            }
    return 0;
}

int kernels_verify_jacobi2d(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {
    (void)t, (void)returned;
    return grid_is_wrong(args->a, 0.0, 0.25);
}

int kernels_verify_jacobi3d(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {
    (void)t, (void)returned;
    return grid_is_wrong(args->a, 0.5, 0.125);
}

// ---- sparse matrices in CSR format with random columns. t->param = row length + 1024 log2(columns)
// + 65536 rows; a row length of 0 stands for random lengths of 1 to 15 (8 on average).
int kernels_setup_csr(const struct m6_test *t, struct m6_args *args) {
    struct csr *m = m6_scratch_alloc(sizeof *m);
    const int64_t length = t->param % 1024;
    m->columns = (int64_t)1 << (t->param / 1024 % 64);
    m->rows = t->param / 65536;
    uint64_t lcg = 88172645463325252ull;
#define NEXT (lcg = lcg * 6364136223846793005ull + 1442695040888963407ull, lcg >> 33)
    int32_t *row_end = m6_scratch_alloc((size_t)m->rows * sizeof *row_end);
    // Random lengths are drawn in pairs that add up to 16, so that the number of nonzeros is 8 per row exactly, and
    // then shuffled, or every second one could be predicted.
    for (int64_t r = 0, last = 8; r < m->rows; r++) {
        last = r % 2 ? 16 - last : 1 + (int64_t)(NEXT % 15);
        row_end[r] = (int32_t)(length ? length : last);
    }
    for (int64_t r = m->rows - 1; r > 0; r--) {
        int64_t other = (int64_t)(NEXT % (uint64_t)(r + 1));
        int32_t tmp = row_end[r];
        row_end[r] = row_end[other];
        row_end[other] = tmp;
    }
    for (int64_t r = 0; r < m->rows; r++) row_end[r] = (int32_t)(m->nonzeros += row_end[r]);
    int32_t *col = m6_scratch_alloc((size_t)m->nonzeros * sizeof *col);
    double *val = m6_scratch_alloc((size_t)m->nonzeros * sizeof *val);
    double *x = m6_scratch_alloc((size_t)m->columns * sizeof *x);
    for (int64_t i = 0; i < m->nonzeros; i++) col[i] = (int32_t)(NEXT % (uint64_t)m->columns), val[i] = value(i, 7);
#undef NEXT
    for (int64_t i = 0; i < m->columns; i++) x[i] = value(i, 5);
    m->row_end = row_end, m->col = col, m->val = val, m->x = x;
    m->y = m6_scratch_alloc((size_t)m->rows * sizeof *m->y);
    args->a = m;
    return 0;
}

int kernels_verify_spmv(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {
    const struct csr *m = args->a;
    (void)t, (void)returned;
    for (int64_t r = 0, i = 0; r < m->rows; r++) {
        double s = 0;
        for (; i < m->row_end[r]; i++) s += m->val[i] * m->x[m->col[i]];
        if (m->y[r] != s) return 1;
    }
    return 0;
}

// ---- GEMM micro-kernels on packed panels: C += A B, where A has `panels` panels of mr rows, B one panel of nr
// columns, both kc deep. t->param = mr + 64 nr + 4096 kc + 4096^2 panels. The columns of C are an odd number of lines
// apart (the generators use the same rule), because of the conflicts described in kernels/smegemm.gen.py.
static struct gemm *gemm_shape(const struct m6_test *t, int64_t elem) {
    struct gemm *g = m6_scratch_alloc(sizeof *g);
    g->mr = t->param % 64;
    g->nr = t->param / 64 % 64;
    g->kc = t->param / 4096 % 4096;
    g->panels = t->param / 4096 / 4096;
    g->ldc = (((g->mr * g->panels * elem + LINE - 1) / LINE) | 1) * LINE / elem;
    return g;
}

#define GEMM(NAME, TYPE)                                                                                         \
    int kernels_setup_gemm_##NAME(const struct m6_test *t, struct m6_args *args) {                               \
        struct gemm *g = gemm_shape(t, sizeof(TYPE));                                                            \
        const int64_t na = g->mr * g->kc * g->panels, nb = g->nr * g->kc, nc = g->ldc * g->nr;                   \
        TYPE *a = m6_scratch_alloc((size_t)na * sizeof *a);                                                      \
        TYPE *b = (TYPE *)((char *)m6_scratch_alloc((size_t)nb * sizeof *b + PAGE) + 5 * LINE);                  \
        TYPE *c = (TYPE *)((char *)m6_scratch_alloc((size_t)nc * sizeof *c + PAGE) + 10 * LINE);                 \
        for (int64_t i = 0; i < na; i++) a[i] = (TYPE)value(i, 7);                                               \
        for (int64_t i = 0; i < nb; i++) b[i] = (TYPE)value(i, 5);                                               \
        for (int64_t i = 0; i < nc; i++) c[i] = (TYPE)value(i, 3);                                               \
        g->a = a, g->b = b, g->c = c;                                                                            \
        args->a = g;                                                                                             \
        return 0;                                                                                                \
    }                                                                                                            \
    int kernels_verify_gemm_##NAME(const struct m6_test *t, const struct m6_args *args, uint64_t returned) {     \
        const struct gemm *g = args->a;                                                                          \
        const TYPE *a = g->a, *b = g->b, *c = g->c;                                                              \
        const int64_t rows = g->mr * g->panels;                                                                  \
        (void)t, (void)returned;                                                                                 \
        for (int64_t j = 0; j < g->nr; j++)                                                                      \
            for (int64_t i = 0; i < rows; i++) {                                                                 \
                double s = value(j * g->ldc + i, 3);                                                             \
                const TYPE *panel = a + i / g->mr * g->mr * g->kc;                                               \
                for (int64_t k = 0; k < g->kc; k++) s += (double)panel[k * g->mr + i % g->mr] * b[k * g->nr + j]; \
                if ((double)c[j * g->ldc + i] != s) return 1;                                                    \
            }                                                                                                    \
        return 0;                                                                                                \
    }
GEMM(double, double)
GEMM(float, float)
