// Timing. Two ways to express the cost of a kernel in cycles of the core it ran on, both without root.
//
// counters  The per-thread counters of the OS give the cycles and instructions the thread spent on each
//           tier. A sample is one run of the kernel. It counts only if every cycle of the run was spent on
//           the wanted tier and the run was not disturbed: little kernel time, hardly any time off the cpu.
//           Kernel time (interrupts taken while the kernel under test runs) is removed from the cycles in
//           proportion to its share of the time on cpu, and the cost of taking a sample is subtracted.
//           Other processes can also slow the thread down without leaving any trace in these numbers, so
//           a short run of the reference chain precedes every sample; when the chain does not take one
//           cycle per add, the test is not usable.
// refchain  For systems without the counters. Every run is bracketed by two runs of the reference chain
//           (one cycle per add) and its time is divided by theirs. A sample counts only if the thread was
//           on the wanted tier before and after each of the three runs and the two reference runs agree.
//           A thread that leaves the tier and returns within one run goes unnoticed, so this is weaker.
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "core.h"

struct timed {
    double ns;
    int cpu;      // where the run started
    int on_tier;  // on the wanted tier both before and after
};

static int on_tier(const struct m6_tiermap *map, int cpu, enum m6_tier tier) {
    return cpu >= 0 && cpu < M6_MAX_CPUS && map->tier_of_cpu[cpu] == (int)tier;
}

static struct timed timed_run(m6_kernel_fn fn, uint64_t iters, void *a, void *b, enum m6_tier tier,
                              const struct m6_tiermap *map) {
    int c0 = m6_current_cpu();
    uint64_t t0 = m6_now_ns();
    m6_call(fn, iters, a, b);
    uint64_t t1 = m6_now_ns();
    int c1 = m6_current_cpu();
    struct timed r = {(double)(t1 - t0), c0, on_tier(map, c0, tier) && on_tier(map, c1, tier)};
    return r;
}

struct counted {
    int ok;               // the counters could be read
    int on_tier;          // every cycle of the run was spent on the wanted tier
    int cpu;              // where the run started
    double user_cycles;   // cycles of the kernel under test: those on the tier less the two below
    double system_cycles;  // spent in the OS, apart from reading the counters
    double instructions;  // includes what the operating system executed on behalf of the thread
    double user_ns, ghz, system_share, offcpu_share;
};

// What one run costs beyond the kernel itself: reading the counters and calling the kernel. It does not depend
// on how long the kernel runs. Part of it is time in the OS, which therefore must not be removed twice.
static struct {
    double cycles, instructions, system_ns;
} sampling_cost;

static struct counted counted_run(m6_kernel_fn fn, uint64_t iters, void *a, void *b, enum m6_tier tier) {
    struct m6_counts c0[M6_NTIERS], c1[M6_NTIERS];
    struct counted r = {0};
    r.cpu = m6_current_cpu();
    // The clock is read outside the counters: after a busy millisecond reading it now and then takes more than
    // ten thousand cycles on the Super and Performance cores.
    uint64_t t0 = m6_now_ns();
    if (m6_thread_counts(c0) != 0) return r;
    m6_call(fn, iters, a, b);
    if (m6_thread_counts(c1) != 0) return r;
    uint64_t t1 = m6_now_ns();
    r.ok = 1;

    uint64_t elsewhere = 0;
    for (int i = 0; i < M6_NTIERS; i++)
        if (i != (int)tier) elsewhere += c1[i].cycles - c0[i].cycles;
    double cycles = (double)(c1[tier].cycles - c0[tier].cycles);
    double user = c1[tier].user_ns - c0[tier].user_ns, system = c1[tier].system_ns - c0[tier].system_ns;
    double wall = (double)(t1 - t0);
    r.on_tier = elsewhere == 0 && cycles > 0 && user > 0 && wall > 0;
    if (!r.on_tier) return r;
    r.system_share = fmax(0, system - sampling_cost.system_ns) / (user + system);
    r.offcpu_share = 1.0 - (user + system) / wall;
    r.system_cycles = cycles * r.system_share;
    r.user_cycles = cycles - r.system_cycles - sampling_cost.cycles;
    r.instructions = (double)(c1[tier].instructions - c0[tier].instructions) - sampling_cost.instructions;
    r.ghz = cycles / (user + system);
    r.user_ns = r.user_cycles / r.ghz;
    return r;
}

// Iteration count that makes one undisturbed run last about target_ns: doubles until a run is long enough
// for the clock (its resolution is about 42 ns), then scales. What disturbs a run on the tier makes it longer,
// so a duration is the shortest of several runs; one disturbed run would otherwise make every sample of the
// test too short.
uint64_t m6_tune(m6_kernel_fn fn, void *a, void *b, double target_ns, enum m6_tier tier, const struct m6_tiermap *map) {
    enum { RUNS = 5, MAX_TRIES = 50 };
    const double long_enough = 1e5;
    for (uint64_t iters = 1;; iters *= 2) {
        double on = INFINITY, any = INFINITY;  // shortest run on the tier, and on whichever tier it was
        for (int tries = 0, runs = 0; tries < MAX_TRIES && runs < RUNS; tries++) {
            struct timed r = timed_run(fn, iters, a, b, tier, map);
            any = fmin(any, r.ns);
            if (r.on_tier) on = fmin(on, r.ns), runs++;
            if (any < long_enough) break;  // too short already, no need to repeat
        }
        if (any < long_enough && iters < (1ull << 40)) continue;
        double ns = isfinite(on) ? on : any;
        double want = (double)iters * target_ns / ns;
        return want < 1.0 ? 1 : (uint64_t)(want + 0.5);
    }
}

static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return x < y ? -1 : x > y;
}

// n is between 1 and M6_MAX_SAMPLES. The quartiles are the elements at equal distance from both ends.
struct m6_stats m6_stats_of(const double *v, int n) {
    double s[M6_MAX_SAMPLES];
    memcpy(s, v, (size_t)n * sizeof *s);
    qsort(s, (size_t)n, sizeof *s, cmp_double);
    struct m6_stats st = {0.5 * (s[(n - 1) / 2] + s[n / 2]), s[0], s[n / 4], s[n - 1 - n / 4], s[n - 1]};
    return st;
}

void m6_warmup(double ms, unsigned cpus[M6_MAX_CPUS]) {
    memset(cpus, 0, M6_MAX_CPUS * sizeof cpus[0]);
    uint64_t end = m6_now_ns() + (uint64_t)(ms * 1e6);
    while (m6_now_ns() < end) {
        m6_ref_chain(100000, NULL, NULL);
        int cpu = m6_current_cpu();
        if (cpu >= 0 && cpu < M6_MAX_CPUS) cpus[cpu]++;
    }
}

// Runs the kernel for ms milliseconds without timing it (why: m6_warm_ms) and returns how long it took. When the thread has been on
// another tier, where the data goes into another cache, the time is counted anew; but a thread that hardly gets to the wanted
// tier gives up after three times the wanted time.
static double warm_up(const struct m6_test *t, const struct m6_args *args, double ms, enum m6_tier tier, const struct m6_tiermap *map) {
    const uint64_t need = (uint64_t)(ms * 1e6), begin = m6_now_ns(), latest = begin + 3 * need;
    uint64_t now = begin, end = begin + need;
    for (uint64_t iters = 1; now < end;) {
        const uint64_t start = now;
        m6_call(t->fn, iters, args->a, args->b);
        now = m6_now_ns();
        if (now - start < 100000) iters *= 2;  // calls of about 0.1 ms
        if (!on_tier(map, m6_current_cpu(), tier)) end = now + need < latest ? now + need : latest;
    }
    return (double)(now - begin) * 1e-6;
}

// After a run off the tier: brings the data back into the caches of this tier, as far as 10 ms go.
static void bring_back(const struct m6_test *t, const struct m6_args *args, enum m6_tier tier, const struct m6_tiermap *map) {
    warm_up(t, args, fmin(m6_warm_ms(), 10), tier, map);
}

// Is this run fit to be a sample? If not, the reason is counted.
static int valid_run(const struct counted *c, const struct m6_config *cfg, int *off_tier, int *disturbed) {
    if (!c->ok || !c->on_tier) {
        ++*off_tier;
        return 0;
    }
    if (c->system_share > cfg->max_system || c->offcpu_share > cfg->max_offcpu) {
        ++*disturbed;
        return 0;
    }
    return 1;
}

// Cycles per add of the reference chain in one short run, or NAN if the run was not fit to be a sample.
static double reference_run(enum m6_tier tier, const struct m6_config *cfg, double *instr_per_iter) {
    const uint64_t iters = 50000;
    int off_tier = 0, disturbed = 0;
    struct counted c = counted_run(m6_ref_chain, iters, NULL, NULL, tier);
    if (!valid_run(&c, cfg, &off_tier, &disturbed)) return NAN;
    if (instr_per_iter) *instr_per_iter = fmin(*instr_per_iter, c.instructions / (double)iters);
    return c.user_cycles / ((double)iters * M6_REF_OPS);
}

static int reference_is_right(double cycles_per_add, const struct m6_config *cfg) {
    return fabs(cycles_per_add - 1.0) <= cfg->max_slowdown;
}

// The cost of a sample is what a very short run of the reference chain takes beyond its adds, in the runs that
// no interrupt disturbed: those with the fewest instructions. Returns 0 on success.
static int measure_sampling_cost(enum m6_tier tier) {
    enum { RUNS = 100, TRIES = 2000 };
    const uint64_t iters = 2000;
    double cycles[RUNS], system_ns[RUNS], instr[RUNS], least = INFINITY;
    int n = 0, quiet = 0;
    memset(&sampling_cost, 0, sizeof sampling_cost);
    for (int i = 0; i < TRIES && n < RUNS; i++) {
        struct counted c = counted_run(m6_ref_chain, iters, NULL, NULL, tier);
        if (!c.ok) return -1;
        if (!c.on_tier) continue;
        cycles[n] = c.user_cycles + c.system_cycles - (double)iters * M6_REF_OPS;
        system_ns[n] = c.system_cycles / c.ghz;
        instr[n] = c.instructions - (double)iters * M6_REF_INSTR;
        least = fmin(least, instr[n++]);
    }
    for (int i = 0; i < n; i++)
        if (instr[i] <= least + 20) cycles[quiet] = cycles[i], system_ns[quiet++] = system_ns[i];
    if (quiet < RUNS / 4) return -1;
    sampling_cost.cycles = m6_stats_of(cycles, quiet).median;
    sampling_cost.system_ns = m6_stats_of(system_ns, quiet).median;
    sampling_cost.instructions = least;
    return 0;
}

// The counters come from a call without a public header, so they are trusted only if they see the reference
// chain as it is: M6_REF_INSTR instructions per iteration and one cycle per add. Runs are short, so that enough
// of them escape the interrupts on a busy Efficiency cluster. Whatever is counted besides the chain adds
// instructions, so the smallest count is compared.
void m6_counters_selfcheck(enum m6_tier tier, const struct m6_config *cfg, struct m6_selfcheck *out) {
    enum { RUNS = 25, TRIES = 2000 };
    double cycles[RUNS], instr = INFINITY;
    int n = 0;
    out->ok = 0;
    out->cycles_per_add = out->instr_per_iter = NAN;
    if (measure_sampling_cost(tier) != 0) return;
    out->sampling_cycles = sampling_cost.cycles;
    out->sampling_instructions = sampling_cost.instructions;
    for (int i = 0; i < TRIES && n < RUNS; i++) {
        double c = reference_run(tier, cfg, &instr);
        if (isfinite(c)) cycles[n++] = c;
    }
    if (n == 0) return;
    out->instr_per_iter = instr;
    out->cycles_per_add = m6_stats_of(cycles, n).median;
    out->ok = n == RUNS && fabs(instr - M6_REF_INSTR) <= 0.005 && reference_is_right(out->cycles_per_add, cfg);
}

static void measure_counters(const struct m6_test *t, const struct m6_args *args, enum m6_tier tier,
                             const struct m6_tiermap *map, const struct m6_config *cfg, struct m6_result *out) {
    double ops = (double)out->iters * (double)t->ops_per_iter;
    double ns[M6_MAX_SAMPLES], ghz[M6_MAX_SAMPLES], sys[M6_MAX_SAMPLES], off[M6_MAX_SAMPLES];
    double ref[M6_MAX_SAMPLES];  // the reference chain just before each valid sample, if that run was fit to be used
    double least = INFINITY, least_system = 0;  // sample with the fewest instructions; its cycles in the OS
    int nref = 0;

    while (out->n < cfg->samples && out->attempts < M6_MAX_ATTEMPTS * cfg->samples) {
        out->attempts++;
        double r = reference_run(tier, cfg, NULL);
        struct counted c = counted_run(t->fn, out->iters, args->a, args->b, tier);
        const int before = out->rejected_tier;
        if (!valid_run(&c, cfg, &out->rejected_tier, &out->rejected_disturbed)) {
            if (out->rejected_tier > before) bring_back(t, args, tier, map);
            continue;
        }
        if (isfinite(r)) ref[nref++] = r;
        int i = out->n++;
        out->raw[i] = c.user_cycles / ops;
        ns[i] = c.user_ns / ops;
        ghz[i] = c.ghz;
        sys[i] = c.system_share;
        off[i] = c.offcpu_share;
        if (c.instructions < least) least = c.instructions, least_system = c.system_cycles;
        if (c.cpu >= 0 && c.cpu < M6_MAX_CPUS) out->cpus[c.cpu]++;
    }
    if (nref) out->ref_cycles_per_add = m6_stats_of(ref, nref).median;
    if (out->n == 0) return;
    out->ns_per_op = m6_stats_of(ns, out->n).median;
    out->freq_ghz = m6_stats_of(ghz, out->n).median;
    out->system_share = m6_stats_of(sys, out->n).median;
    out->offcpu_share = m6_stats_of(off, out->n).median;
    out->run_ms = out->ns_per_op * ops * 1e-6;
    out->instr_per_iter = least / (double)out->iters;
    // The sample with the fewest instructions executed what was declared, give or take a few, and what the OS
    // executed for interrupts, at most a few instructions per cycle spent there.
    double declared = (double)t->instr_per_iter * (double)out->iters;
    out->mismatch = declared > 0 && (least < declared - 100 || least > declared + 100 + 4 * least_system);
}

static void measure_refchain(const struct m6_test *t, const struct m6_args *args, enum m6_tier tier,
                             const struct m6_tiermap *map, const struct m6_config *cfg, struct m6_result *out) {
    uint64_t it_r = m6_tune(m6_ref_chain, NULL, NULL, cfg->run_ms * 1e6, tier, map);
    double ops_k = (double)out->iters * (double)t->ops_per_iter, ops_r = (double)it_r * M6_REF_OPS;
    double ref[M6_MAX_SAMPLES], ns[M6_MAX_SAMPLES];

    while (out->n < cfg->samples && out->attempts < M6_MAX_ATTEMPTS * cfg->samples) {
        out->attempts++;
        struct timed r1 = timed_run(m6_ref_chain, it_r, NULL, NULL, tier, map);
        struct timed k = timed_run(t->fn, out->iters, args->a, args->b, tier, map);
        struct timed r2 = timed_run(m6_ref_chain, it_r, NULL, NULL, tier, map);
        if (!(r1.on_tier && k.on_tier && r2.on_tier)) {
            out->rejected_tier++;
            bring_back(t, args, tier, map);
            continue;
        }
        double c1 = r1.ns / ops_r, c2 = r2.ns / ops_r;
        if (fabs(c1 - c2) > cfg->ref_tol * fmin(c1, c2)) {
            out->rejected_disturbed++;
            continue;
        }
        int i = out->n++;
        ref[i] = 0.5 * (c1 + c2);
        ns[i] = k.ns / ops_k;
        out->raw[i] = ns[i] / ref[i];
        out->cpus[k.cpu]++;
    }
    if (out->n > 0) {
        out->ns_per_op = m6_stats_of(ns, out->n).median;
        out->freq_ghz = 1.0 / m6_stats_of(ref, out->n).median;
        out->run_ms = out->ns_per_op * ops_k * 1e-6;
    }
}

// Power of the core while it runs the kernel, and energy per operation. The energy counter moves in steps of some
// milliseconds, so this takes a run of its own that is long compared with that. Such a run may contain
// interrupts and visits to other tiers; what counts is the energy per cycle on the wanted tier, which together
// with the cycles per operation from the samples gives the energy per operation.
static void measure_energy(const struct m6_test *t, const struct m6_args *args, enum m6_tier tier,
                           const struct m6_config *cfg, struct m6_result *out) {
    struct m6_counts c0[M6_NTIERS], c1[M6_NTIERS];
    const uint64_t end = m6_now_ns() + (uint64_t)(cfg->energy_ms * 1e6);
    if (m6_thread_counts(c0) != 0) return;
    do m6_call(t->fn, out->iters, args->a, args->b);
    while (m6_now_ns() < end);
    if (m6_thread_counts(c1) != 0) return;
    const double ns = c1[tier].user_ns - c0[tier].user_ns + c1[tier].system_ns - c0[tier].system_ns;
    const double cycles = (double)(c1[tier].cycles - c0[tier].cycles), nj = c1[tier].energy_nj - c0[tier].energy_nj;
    if (ns < 0.5e6 * cfg->energy_ms || !(nj > 0)) return;  // hardly on the tier
    out->power_w = nj / ns;
    out->energy_pj_per_op = 1000 * nj / cycles * out->cycles_per_op.median;
    out->energy_ghz = cycles / ns;
}

// Why the numbers of a result may not be used, or "ok".
static const char *judge(const struct m6_result *r, const struct m6_config *cfg) {
    if (r->n < M6_MIN_SAMPLES) return "failed";
    if (r->run_ms < M6_MIN_RUN_MS) return "short";
    if (cfg->backend == M6_BACKEND_COUNTERS && !reference_is_right(r->ref_cycles_per_add, cfg)) return "slowed";
    if (r->mismatch) return "mismatch";
    if (r->n < cfg->samples) return "partial";
    if (r->cycles_per_op.q3 - r->cycles_per_op.q1 > cfg->max_spread * r->cycles_per_op.median) return "unsteady";
    return "ok";
}

void m6_measure(const struct m6_test *t, const struct m6_args *args, enum m6_tier tier,
                const struct m6_tiermap *map, const struct m6_config *cfg, struct m6_result *out) {
    const double warm_ms = warm_up(t, args, m6_warm_ms(), tier, map);
    for (int round = 1;; round++) {
        memset(out, 0, sizeof *out);
        out->rounds = round;
        out->warm_ms = warm_ms;
        out->ns_per_op = out->freq_ghz = out->run_ms = out->instr_per_iter = NAN;
        out->system_share = out->offcpu_share = out->ref_cycles_per_add = NAN;
        out->power_w = out->energy_pj_per_op = out->energy_ghz = NAN;
        out->iters = m6_tune(t->fn, args->a, args->b, cfg->run_ms * 1e6, tier, map);
        if (cfg->backend == M6_BACKEND_COUNTERS) measure_counters(t, args, tier, map, cfg, out);
        else measure_refchain(t, args, tier, map, cfg, out);
        if (out->n > 0) out->cycles_per_op = m6_stats_of(out->raw, out->n);
        out->status = judge(out, cfg);
        // Something else may have been busy, which is worth another try. Not so for a wide spread: trying until the
        // samples happen to agree would pick one of several values the test can take.
        if (!strcmp(out->status, "ok") || !strcmp(out->status, "unsteady") || round >= cfg->max_rounds) break;
    }
    if (cfg->energy_ms > 0 && cfg->backend == M6_BACKEND_COUNTERS && !strcmp(out->status, "ok"))
        measure_energy(t, args, tier, cfg, out);
}
