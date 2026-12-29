// Declarations shared by the files of core/. Test groups include m6.h only.
#ifndef M6_CORE_H
#define M6_CORE_H

#include <stdio.h>

#include "m6.h"
#include "platform.h"

#define M6_SCHEMA 2
#define M6_MAX_SAMPLES 256
#define M6_MIN_SAMPLES 5   // fewer valid samples than this and the test counts as failed
#define M6_MAX_ATTEMPTS 40 // timed runs per wanted sample before a test gives up
#define M6_MIN_RUN_MS 0.1  // samples of shorter runs are dominated by what taking them costs

// The cycle reference: a chain of dependent 64-bit adds, one cycle each (core/ref_arm64.s).
uint64_t m6_ref_chain(uint64_t iters, void *unused_a, void *unused_b);
#define M6_REF_OPS 8     // adds per iteration
#define M6_REF_INSTR 10  // instructions per iteration: the adds, subs and b.ne

// Runs fn(iters, a, b) and restores all registers a kernel may have used (core/call_arm64.s).
uint64_t m6_call(m6_kernel_fn fn, uint64_t iters, void *a, void *b);

// registry.c
const struct m6_test *const *m6_tests(size_t *count);  // sorted by name
void m6_scratch_reset(void);
#define M6_WARM_MS_PER_MIB 6
#define M6_WARM_MS_MAX 300
double m6_warm_ms(void);  // how long the kernel of the current test has to run before it is timed, all threads together

// sample.c
enum m6_backend { M6_BACKEND_COUNTERS, M6_BACKEND_REFCHAIN };

struct m6_config {
    int samples;             // valid samples wanted per test
    double run_ms;           // target duration of one timed run
    enum m6_backend backend;
    double max_system;       // counters: largest share of the time on cpu that may be kernel time
    double max_offcpu;       // counters: largest share of the wall time the thread may be off the cpu
    double ref_tol;          // refchain: largest relative change of the reference around a kernel run
    double max_slowdown;     // counters: largest deviation of the reference chain beside a test from 1 cycle per add
    double max_spread;       // largest (q3 - q1) / median of the samples
    double energy_ms;        // how long to run every test in addition to measure its energy; 0: not at all
    int max_rounds;          // how often a test is measured before a result that is not ok stands
};

// The settings of m6bench; its options change some of them.
#define M6_DEFAULT_CONFIG                                                                                          \
    {.samples = 25, .run_ms = 1.5, .max_system = 0.01, .max_offcpu = 0.01, .ref_tol = 0.02, .max_slowdown = 0.003, \
     .max_spread = 0.02, .max_rounds = 3}

struct m6_selfcheck {  // the reference chain seen through the counters
    int ok;
    double cycles_per_add, instr_per_iter;
    double sampling_cycles, sampling_instructions;  // cost of taking a sample; subtracted from every sample
};

struct m6_stats {
    double median, min, q1, q3, max;
};

struct m6_result {
    // "ok", or why the numbers may not be used:
    // "failed"    fewer than M6_MIN_SAMPLES valid samples
    // "short"     the runs were too short
    // "slowed"    something slowed the core down: the reference chain beside the test was off
    // "mismatch"  the kernel did not execute the declared number of instructions
    // "partial"   fewer valid samples than wanted
    // "unsteady"  the samples spread too widely
    // A test can also settle at different values from one start of the program to the next, which only
    // several invocations show (core/run.py, analysis/results.py).
    const char *status;
    int rounds;              // how often the test was measured; the numbers are those of the last round
    uint64_t iters;
    int n, attempts;
    int mismatch;            // the instruction count contradicts the declaration (counters only)
    int rejected_tier;       // runs that were not entirely on the wanted tier
    int rejected_disturbed;  // counters: too much kernel or off-cpu time; refchain: reference changed
    struct m6_stats cycles_per_op;
    double ns_per_op, freq_ghz;         // medians
    double warm_ms;                     // how long the kernel really ran before the first timed run
    double run_ms;                      // median duration of the valid samples on the cpu
    double instr_per_iter;              // smallest value seen; counters only, else NAN
    double system_share, offcpu_share;  // medians; counters only, else NAN
    double ref_cycles_per_add;          // reference chain beside the samples, median; counters only, else NAN
    double power_w, energy_pj_per_op;   // of the core on the wanted tier; NAN when not measured
    double energy_ghz;                  // clock during that run: the energy per cycle grows with it
    unsigned cpus[M6_MAX_CPUS];         // where the valid samples started
    double raw[M6_MAX_SAMPLES];         // cycles per operation of each valid sample, in the order taken
};

struct m6_stats m6_stats_of(const double *v, int n);
void m6_warmup(double ms, unsigned cpus[M6_MAX_CPUS]);
void m6_counters_selfcheck(enum m6_tier tier, const struct m6_config *cfg, struct m6_selfcheck *out);
void m6_measure(const struct m6_test *t, const struct m6_args *args, enum m6_tier tier,
                const struct m6_tiermap *map, const struct m6_config *cfg, struct m6_result *out);

// Iteration count that makes one undisturbed run on the tier last about target_ns.
uint64_t m6_tune(m6_kernel_fn fn, void *a, void *b, double target_ns, enum m6_tier tier, const struct m6_tiermap *map);

// team.c
#define M6_TEAM_ATTEMPTS 12  // rounds per wanted sample before a team test gives up

struct m6_team_config {
    int tier;          // every thread must be on this tier, or -1: the threads may be on any
    int samples;
    double window_ms;  // time over which each thread counts its work
    double max_away;   // largest share of its time a thread may spend on another tier than the wanted one
    double max_system, max_offcpu, max_spread;  // as for single-threaded samples
};

struct m6_team_result {
    const char *status;  // as in m6_result; there is no instruction check and no reference chain
    int threads;
    double on[M6_NTIERS];  // threads that were running on each tier, average over the window, median of the samples
    uint64_t iters;
    double warm_ms;        // how long the team ran before the first sample
    int n, attempts, rejected_tier, rejected_disturbed;
    struct m6_stats ops_per_ns;    // of the whole team
    double freq_ghz[M6_NTIERS];    // average clock of the cores of each tier, median; NAN without threads there
    double raw[M6_MAX_SAMPLES];    // ops_per_ns of each valid sample
};

int m6_team_start(int threads);
void m6_team_stop(int threads);
struct m6_args *m6_team_args(int thread);  // kernel arguments of one thread, to be set up before measuring
void m6_measure_team(const struct m6_test *t, uint64_t iters, int threads, const struct m6_team_config *cfg,
                     struct m6_team_result *out);

// report.c
struct m6_run {
    const char *run_id;
    enum m6_tier tier;
    enum m6_e_mode e_mode;
    const struct m6_tiermap *map;
    const struct m6_machine *mach;
    const struct m6_placement *place;
    const struct m6_config *cfg;
    const struct m6_team_config *team;  // NULL when single threads are measured
    const struct m6_selfcheck *selfcheck;
    const unsigned *warmup_cpus;
    int invocation;  // which start of the program this is within the run directory, from 1
};

extern const char *const m6_tier_letter[M6_NTIERS];
extern const char *const m6_tier_name[M6_NTIERS];
extern const char *const m6_backend_name[];

void m6_report_test(FILE *f, const struct m6_test *t);
void m6_report_run(FILE *f, const struct m6_run *run);
void m6_report_result(FILE *f, const struct m6_run *run, const struct m6_test *t, const struct m6_result *r);
void m6_report_team(FILE *f, const struct m6_run *run, const struct m6_test *t, const struct m6_team_result *r);

#endif
