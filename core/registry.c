// The list of tests, filled at program start by the M6_REGISTER() functions of the groups, and the
// per-test scratch memory.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core.h"

#define M6_MAX_TESTS 4096
#define M6_MAX_SCRATCH 512  // a team sets a test up once per thread

static const struct m6_test *tests[M6_MAX_TESTS];
static size_t ntests;
static int sorted;

static void reject(const struct m6_test *t, const char *why) {
    fprintf(stderr, "m6bench: test \"%s\": %s\n", t->name ? t->name : "(unnamed)", why);
    exit(2);
}

static int has_prefix(const char *s, const char *prefix) { return strncmp(s, prefix, strlen(prefix)) == 0; }

void m6_add_test(const struct m6_test *t) {
    if (!t->name || !t->what || !t->unit || !t->fn || t->ops_per_iter == 0) reject(t, "incomplete declaration");
    if (!t->metric || (strcmp(t->metric, "cycles_per_op") && strcmp(t->metric, "ops_per_cycle")))
        reject(t, "metric must be cycles_per_op or ops_per_cycle");
    // the scope rule of the project: a hardware parameter is only measured if it explains a kernel
    if ((has_prefix(t->name, "incore.") || has_prefix(t->name, "memory.")) && !(t->explains && t->explains[0]))
        reject(t, "does not say which kernel behaviour it explains");
    for (size_t i = 0; i < ntests; i++)
        if (!strcmp(tests[i]->name, t->name)) reject(t, "name is used twice");
    if (ntests == M6_MAX_TESTS) reject(t, "too many tests");
    tests[ntests++] = t;
    sorted = 0;
}

static int by_name(const void *a, const void *b) {
    return strcmp((*(const struct m6_test *const *)a)->name, (*(const struct m6_test *const *)b)->name);
}

const struct m6_test *const *m6_tests(size_t *count) {
    if (!sorted) {
        qsort(tests, ntests, sizeof tests[0], by_name);
        sorted = 1;
    }
    *count = ntests;
    return tests;
}

static void *scratch[M6_MAX_SCRATCH];
static int nscratch;
static size_t scratch_bytes;

void *m6_scratch_alloc(size_t bytes) {
    void *p = NULL;
    if (bytes == 0) bytes = 1;
    // A team needs the memory of a test once per thread. Beyond a third of the machine's memory other programs
    // would be paged out, and what is measured would be the paging.
    const size_t limit = m6_physical_memory() / 3;  // 0 when the size of the memory is unknown
    if (limit && scratch_bytes + bytes > limit) {
        fprintf(stderr, "m6bench: this test needs more than a third of the machine's memory; use a smaller one or fewer threads\n");
        exit(2);
    }
    if (nscratch == M6_MAX_SCRATCH || posix_memalign(&p, 16384, bytes) != 0) {
        fprintf(stderr, "m6bench: cannot allocate %zu bytes of scratch memory\n", bytes);
        exit(2);
    }
    memset(p, 0, bytes);
    scratch[nscratch++] = p;
    scratch_bytes += bytes;
    return p;
}

void m6_scratch_reset(void) {
    while (nscratch > 0) free(scratch[--nscratch]);
    scratch_bytes = 0;
}

int m6_setup_small_buffer(const struct m6_test *t, struct m6_args *args) {
    (void)t;
    unsigned char *p = m6_scratch_alloc(4096);
    memset(p, 1, 4096);
    args->a = p;
    return 0;
}
