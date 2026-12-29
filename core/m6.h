// Interface between the measurement core and the test groups (incore/, memory/, kernels/).
// A test is a declaration plus a kernel function; placing the thread, timing and statistics belong to core/.
#ifndef M6_H
#define M6_H

#include <stddef.h>
#include <stdint.h>

// Core tiers, named the way macOS names them on the M6 (sysctl hw.perflevelN.name).
// The device tree calls the same tiers P, M and E; see docs/framework.md.
enum m6_tier { M6_TIER_E = 0, M6_TIER_P = 1, M6_TIER_S = 2, M6_NTIERS = 3 };
#define M6_TIER_BIT(t) (1u << (t))
#define M6_TIERS_ALL 0u

// A kernel runs `iters` iterations of its loop. a and b are whatever the test's setup prepared.
typedef uint64_t (*m6_kernel_fn)(uint64_t iters, void *a, void *b);

struct m6_test;
struct m6_args {
    void *a, *b;
};
// Prepares the kernel arguments; returns 0 on success. Memory must come from m6_scratch_alloc().
typedef int (*m6_setup_fn)(const struct m6_test *t, struct m6_args *args);
// Checks what one iteration after a fresh setup has computed: the arrays behind args and the value the kernel
// returned. Returns 0 if they are right. For kernels that compute something; run by `m6bench --verify`.
typedef int (*m6_verify_fn)(const struct m6_test *t, const struct m6_args *args, uint64_t returned);

struct m6_test {
    const char *name;       // unique id "<group>.<area>.<test>", e.g. "incore.fp.fmla_lat_acc"
    const char *what;       // one line: what is measured
    const char *explains;   // which HPC kernel behaviour the number explains; required in incore.* and memory.*
    const char *unit;       // what one operation is: "add", "fmla", "load", "double", ...
    const char *metric;     // headline number: "cycles_per_op" (latency) or "ops_per_cycle" (rate)
    m6_kernel_fn fn;
    uint64_t ops_per_iter;  // measured operations per loop iteration
    uint64_t instr_per_iter;  // instructions one iteration executes, loop overhead included; the counters must
                              // agree or the result is a "mismatch". 0 when unknown (compiled kernels)
    int64_t param;          // sweep parameter (number of chains, bytes, ...); 0 when unused
    m6_setup_fn setup;      // NULL when the kernel takes no arguments
    m6_verify_fn verify;    // NULL when there is no result to check
    unsigned tiers;         // M6_TIER_BIT() mask, or M6_TIERS_ALL
};

// Adds a test to the registry. The struct must stay alive; declarations with errors stop the program.
void m6_add_test(const struct m6_test *t);

// Page-aligned, zero-filled memory that is released when the current test is finished.
void *m6_scratch_alloc(size_t bytes);

// Before a test is timed it runs for a while in proportion to its memory (m6_warm_ms in core/registry.c). A setup calls this if there
// is no point in that: the data is so large and used in such an order that every access misses all caches, now and later.
void m6_skip_warm_up(void);

// Ready-made setups.
int m6_setup_small_buffer(const struct m6_test *t, struct m6_args *args);  // a = 4 KiB of initialised memory

// M6_REGISTER(fn); makes fn() run at program start. fn calls m6_add_test() for each test of its file.
#define M6_REGISTER(fn)                                                      \
    __attribute__((constructor)) static void m6_register_##fn(void) { fn(); } \
    _Static_assert(1, "")

#endif
