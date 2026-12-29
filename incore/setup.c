// Setup functions of the in-core tests.
#include "m6.h"

// Links the cells 0..n-1 into one ring in random order: next[i] is the cell after cell i. The order is
// fixed by a constant seed, so every run walks the same ring. Returns the scratch array, or NULL if n < 2.
static int64_t *random_ring(int64_t n) {
    if (n < 2) return NULL;
    int64_t *order = m6_scratch_alloc((size_t)n * sizeof *order);
    int64_t *next = m6_scratch_alloc((size_t)n * sizeof *next);
    for (int64_t i = 0; i < n; i++) order[i] = i;
    uint64_t lcg = 88172645463325252ull;
    for (int64_t i = n - 1; i > 0; i--) {
        lcg = lcg * 6364136223846793005ull + 1442695040888963407ull;
        int64_t j = (int64_t)((lcg >> 33) % (uint64_t)(i + 1)), tmp = order[i];
        order[i] = order[j];
        order[j] = tmp;
    }
    for (int64_t i = 0; i < n; i++) next[order[i]] = order[(i + 1) % n];
    return next;
}

// a = one cell of a ring of t->param pointers stored in consecutive 8-byte cells.
int incore_setup_pointer_ring(const struct m6_test *t, struct m6_args *args) {
    int64_t n = t->param, *next = random_ring(n);
    if (!next) return -1;
    uint64_t *cell = m6_scratch_alloc((size_t)n * sizeof *cell);
    for (int64_t i = 0; i < n; i++) cell[i] = (uint64_t)&cell[next[i]];
    args->a = cell;
    return 0;
}

// a = an array of t->param 64-bit indices that form a ring: i -> a[i].
int incore_setup_index_ring64(const struct m6_test *t, struct m6_args *args) {
    args->a = random_ring(t->param);
    return args->a ? 0 : -1;
}

// The same with 32-bit indices.
int incore_setup_index_ring32(const struct m6_test *t, struct m6_args *args) {
    int64_t n = t->param, *next = random_ring(n);
    if (!next) return -1;
    int32_t *cell = m6_scratch_alloc((size_t)n * sizeof *cell);
    for (int64_t i = 0; i < n; i++) cell[i] = (int32_t)next[i];
    args->a = cell;
    return 0;
}

// Two rings that miss every cache: 64 MiB each, one pointer per 128-byte line, linked in random order.
// a = {a small buffer in L1, a cell of the first ring, a cell of the second ring}. A kernel writes its last
// two cells back, so that the next run goes on from there instead of finding a warm start of the ring in L2.
int incore_setup_two_far_rings(const struct m6_test *t, struct m6_args *args) {
    (void)t;
    enum { LINE = 128, CELLS = (64 << 20) / LINE };
    const int64_t *next = random_ring(CELLS);
    char *ring[2];
    for (int r = 0; r < 2; r++) {
        ring[r] = m6_scratch_alloc((size_t)CELLS * LINE);
        for (int64_t i = 0; i < CELLS; i++) *(char **)(ring[r] + i * LINE) = ring[r] + next[i] * LINE;
    }
    void **a = m6_scratch_alloc(3 * sizeof *a);
    a[0] = m6_scratch_alloc(4096);
    a[1] = ring[0];
    a[2] = ring[1];
    args->a = a;
    m6_skip_warm_up();  // these loads miss in any case
    return 0;
}

// a = one pointer that points to itself.
int incore_setup_self_pointer(const struct m6_test *t, struct m6_args *args) {
    (void)t;
    void **cell = m6_scratch_alloc(sizeof *cell);
    *cell = cell;
    args->a = cell;
    return 0;
}

// a = lengths of t->param rows as bytes: random, 1 to 15, on average exactly 8; t->param < 0: 4096 rows of length -t->param.
// The lengths are drawn in pairs that add up to 16 and then shuffled, or every second one could be predicted.
int incore_setup_row_lengths(const struct m6_test *t, struct m6_args *args) {
    const int64_t n = t->param > 0 ? t->param : 4096;
    unsigned char *length = m6_scratch_alloc((size_t)n);
    uint64_t lcg = 88172645463325252ull;
    for (int64_t i = 0; i < n; i += 2) {
        lcg = lcg * 6364136223846793005ull + 1442695040888963407ull;
        length[i] = (unsigned char)(t->param > 0 ? 1 + (int64_t)((lcg >> 40) % 15) : -t->param);
        length[i + 1] = t->param > 0 ? (unsigned char)(16 - length[i]) : length[i];
    }
    for (int64_t i = n - 1; i > 0; i--) {
        lcg = lcg * 6364136223846793005ull + 1442695040888963407ull;
        int64_t j = (int64_t)((lcg >> 33) % (uint64_t)(i + 1));
        unsigned char tmp = length[i];
        length[i] = length[j];
        length[j] = tmp;
    }
    args->a = length;
    return 0;
}
