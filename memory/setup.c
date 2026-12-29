// Setup functions of the memory tests.
#include <string.h>

#include "m6.h"

enum { LINE = 128, PAGE = 16384, LINES_PER_PAGE = PAGE / LINE };

static uint64_t lcg_state;
static int64_t below(int64_t n) {  // pseudo-random number in 0..n-1; the sequence is the same in every run
    lcg_state = lcg_state * 6364136223846793005ull + 1442695040888963407ull;
    return (int64_t)((lcg_state >> 24) % (uint64_t)n);
}

// Writes a random permutation of first..first+n-1 to order[0..n-1].
static void shuffle(int64_t *order, int64_t first, int64_t n) {
    for (int64_t i = 0; i < n; i++) order[i] = first + i;
    for (int64_t i = n - 1; i > 0; i--) {
        int64_t j = below(i + 1), tmp = order[i];
        order[i] = order[j];
        order[j] = tmp;
    }
}

// L1, and the private L2 of the Super cores, keep the two halves of a 128-byte line apart (14336 lines take a Super core 13.5 cycles
// per load with a pointer in one half, 25.3 with one in both; probe of 2026-12-29). A small ring therefore has a pointer in
// both halves of every line; with one pointer per line, twice the data would seem to fit. A large ring has one pointer per line,
// so that no line is still in a cache when its other half is visited.
static int64_t pointers_per_line(int64_t bytes) { return bytes < 4 << 20 ? 2 : 1; }

// Pointer number i of a ring with `size` bytes per pointer. Its word changes from one to the next in no regular way: on
// the Super cores misses in the first and in the second half of a line are handled apart, and data uses both.
static char *pointer_at(char *buf, int64_t i, int64_t size) {
    return buf + i * size + ((uint64_t)i * 0x9E3779B97F4A7C15ull >> 32) % (uint64_t)(size / 8) * 8;
}

// Links the pointers order[0], order[1], ... of the buffer into one ring. a = a cell that holds the position in
// the ring: a kernel loads it first and stores its last position back, so that every run goes on where the
// last one stopped and a large ring is never found in a cache because of the run before.
static int link_ring(char *buf, const int64_t *order, int64_t n, int64_t size, struct m6_args *args) {
    for (int64_t i = 0; i < n; i++) *(char **)pointer_at(buf, order[i], size) = pointer_at(buf, order[(i + 1) % n], size);
    char **position = m6_scratch_alloc(sizeof *position);
    *position = pointer_at(buf, order[0], size);
    args->a = position;
    return 0;
}

// All lines of t->param bytes in random order: beyond the reach of the TLB every step also misses the TLB.
int memory_setup_ring_random(const struct m6_test *t, struct m6_args *args) {
    int64_t size = LINE / pointers_per_line(t->param), n = t->param / size;
    int64_t *order = m6_scratch_alloc((size_t)n * sizeof *order);
    lcg_state = 88172645463325252ull;
    shuffle(order, 0, n);
    return link_ring(m6_scratch_alloc((size_t)t->param), order, n, size, args);
}

// All lines of t->param bytes, page by page: pages in random order, and all lines of a page in random order
// before the next page. At most one step in 128 can miss the TLB.
int memory_setup_ring_paged(const struct m6_test *t, struct m6_args *args) {
    int64_t size = LINE / pointers_per_line(t->param), n = t->param / size, pages = t->param / PAGE, in_page = PAGE / size;
    int64_t *order = m6_scratch_alloc((size_t)n * sizeof *order);
    int64_t *page = m6_scratch_alloc((size_t)pages * sizeof *page);
    lcg_state = 88172645463325252ull;
    shuffle(page, 0, pages);
    for (int64_t p = 0; p < pages; p++) shuffle(order + p * in_page, page[p] * in_page, in_page);
    return link_ring(m6_scratch_alloc((size_t)t->param), order, n, size, args);
}

// t->param bytes of lines, 16 random ones in every page, page by page in random order.
int memory_setup_ring_sparse(const struct m6_test *t, struct m6_args *args) {
    enum { USED = 16 };
    const int64_t per_line = pointers_per_line(t->param), in_page = USED * per_line;
    int64_t n = t->param / LINE * per_line, pages = n / in_page, line[LINES_PER_PAGE], pick[2 * USED];
    int64_t *order = m6_scratch_alloc((size_t)n * sizeof *order);
    int64_t *page = m6_scratch_alloc((size_t)pages * sizeof *page);
    lcg_state = 88172645463325252ull;
    shuffle(page, 0, pages);
    for (int64_t p = 0; p < pages; p++) {
        shuffle(line, 0, LINES_PER_PAGE);
        shuffle(pick, 0, in_page);
        for (int64_t k = 0; k < in_page; k++)
            order[p * in_page + k] = (page[p] * LINES_PER_PAGE + line[pick[k] / per_line]) * per_line + pick[k] % per_line;
    }
    return link_ring(m6_scratch_alloc((size_t)pages * PAGE), order, n, LINE / per_line, args);
}

// Links n cells at the given byte offsets, in random order; like link_ring otherwise.
static int link_cells(char *buf, const int64_t *offset, int64_t n, struct m6_args *args) {
    int64_t *order = m6_scratch_alloc((size_t)n * sizeof *order);
    lcg_state = 88172645463325252ull;
    shuffle(order, 0, n);
    for (int64_t i = 0; i < n; i++) *(char **)(buf + offset[order[i]]) = buf + offset[order[(i + 1) % n]];
    char **position = m6_scratch_alloc(sizeof *position);
    *position = buf + offset[order[0]];
    args->a = position;
    return 0;
}

// t->param = n + 65536 d: one cell in each of n pages that are d pages apart. The place within the page moves on by
// 64 bytes from one page to the next, so that the cells spread over all sets of the L1 cache, and by another 64
// after 128 pages, so that cells 8 KiB apart within their pages do not come together (which costs P extra cycles).
int memory_setup_ring_one_per_page(const struct m6_test *t, struct m6_args *args) {
    const int64_t n = t->param % 65536, distance = t->param / 65536;
    int64_t *offset = m6_scratch_alloc((size_t)n * sizeof *offset);
    for (int64_t i = 0; i < n; i++) offset[i] = i * distance * PAGE + (i + i / 128) % (PAGE / 64) * 64;
    return link_cells(m6_scratch_alloc((size_t)(n * distance) * PAGE), offset, n, args);
}

// t->param neighbouring lines, the cell in the first half of 128 lines, then in the second half of 128 lines, and so on:
// both kinds of L1 sets are used alike.
int memory_setup_ring_dense(const struct m6_test *t, struct m6_args *args) {
    const int64_t n = t->param;
    int64_t *offset = m6_scratch_alloc((size_t)n * sizeof *offset);
    for (int64_t i = 0; i < n; i++) offset[i] = LINE * i + 64 * (i / 128 % 2);
    return link_cells(m6_scratch_alloc((size_t)n * LINE), offset, n, args);
}

// 64 MiB walked with a constant distance of t->param lines (negative: downwards), then again one line further,
// until every line has been visited. The pointers are at the start of the lines, so that the distance is exact.
int memory_setup_ring_stride(const struct m6_test *t, struct m6_args *args) {
    const int64_t bytes = 64 << 20, n = bytes / LINE, step = t->param < 0 ? -t->param : t->param;
    int64_t *order = m6_scratch_alloc((size_t)n * sizeof *order), k = 0;
    for (int64_t start = 0; start < step; start++)
        for (int64_t i = start; i < n; i += step) order[k++] = t->param < 0 ? n - 1 - i : i;
    char *buf = m6_scratch_alloc((size_t)bytes);
    for (int64_t i = 0; i < n; i++) *(char **)(buf + order[i] * LINE) = buf + order[(i + 1) % n] * LINE;
    char **position = m6_scratch_alloc(sizeof *position);
    *position = buf + order[0] * LINE;
    args->a = position;
    return 0;
}

// a = t->param bytes of doubles, all 1.0.
int memory_setup_array(const struct m6_test *t, struct m6_args *args) {
    size_t bytes = (size_t)t->param;
    double *a = m6_scratch_alloc(bytes + LINE);  // a loop may start a little after the start of a line
    for (size_t i = 0; i < bytes / sizeof *a; i++) a[i] = 1.0;
    args->a = a;
    return 0;
}

// a = t->param bytes of doubles, all 1.0; b = the same amount again, for kernels with a second array. The
// two do not start at the same offset within a page.
int memory_setup_arrays(const struct m6_test *t, struct m6_args *args) {
    size_t bytes = (size_t)t->param;
    double *a = m6_scratch_alloc(bytes), *b = (double *)((char *)m6_scratch_alloc(bytes + PAGE) + 5 * LINE);
    for (size_t i = 0; i < bytes / sizeof *a; i++) a[i] = b[i] = 1.0;
    args->a = a;
    args->b = b;
    return 0;
}

// A random ring over t->param bytes like memory_setup_ring_random, and 32 equidistant positions on it. a = the
// positions; a kernel with K chains uses the first K of them and stores where it got to. Consecutive chains
// start far apart, whatever K is.
int memory_setup_ring_chains(const struct m6_test *t, struct m6_args *args) {
    enum { STARTS = 32 };
    int64_t n = t->param / LINE;
    int64_t *order = m6_scratch_alloc((size_t)n * sizeof *order);
    char *buf = m6_scratch_alloc((size_t)t->param);
    lcg_state = 88172645463325252ull;
    shuffle(order, 0, n);
    link_ring(buf, order, n, LINE, args);
    char **position = m6_scratch_alloc(STARTS * sizeof *position);
    for (int64_t k = 0; k < STARTS; k++) position[k] = pointer_at(buf, order[k * 11 % STARTS * (n / STARTS)], LINE);
    args->a = position;
    return 0;
}

// a = {array of t->param bytes, start values of four random number generators}
int memory_setup_gather(const struct m6_test *t, struct m6_args *args) {
    uint64_t *a = m6_scratch_alloc(5 * sizeof *a);
    a[0] = (uint64_t)m6_scratch_alloc((size_t)t->param);
    memset((void *)a[0], 1, (size_t)t->param);  // give every page memory of its own
    for (int k = 1; k <= 4; k++) a[k] = 0x9E3779B97F4A7C15ull * (uint64_t)k;
    args->a = a;
    return 0;
}
