// The same kernel on several threads at once: how much work per time the whole team gets done.
//
// Every thread has its own data. In a sample all threads run the kernel in small chunks. When every one of them
// has finished a chunk, the window opens; each thread counts the whole chunks it does within the window and keeps
// running until the last one has stopped counting. A sample is valid only if no thread was interrupted or away
// for long at any time from its first chunk to the end of the round, so that every counted chunk was run in the
// company of the full team. The rate of the team is the sum of the rates of its threads. Rates are per time, not
// per cycle, because the threads may run on tiers with different clocks.
//
// A team bound for one tier has to stay there. A team for all cores may move about: the scheduler rotates
// threads of equal priority over the fast cores, which does not matter for the rate of the whole team as long
// as the cores stay busy. How many threads were on each tier on average is reported with the result.
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <string.h>
#include <unistd.h>

#include "core.h"

struct snapshot {
    uint64_t ns;
    struct m6_counts counts[M6_NTIERS];
};

struct worker {
    pthread_t thread;
    struct m6_args args;
    // written by the worker, read by the coordinator when the round is over
    struct snapshot arrived, begin, end, left;  // first chunk done, counting, counting over, round over
    uint64_t chunks;
    int counters_ok;
};

static struct worker workers[M6_MAX_CPUS];
static struct {
    m6_kernel_fn fn;
    uint64_t iters;            // iterations per chunk
    uint64_t window_ns;        // length of the window in which chunks are counted
    int threads;
    atomic_int round;          // a new value starts a round; negative ends the threads
    atomic_int arrived;        // threads that have finished their first chunk
    _Atomic uint64_t stop_ns;  // end of the window, set by the last thread to arrive; 0 before
    atomic_int counting;       // threads that have not finished counting yet
    atomic_int busy;           // threads that have not finished the round yet
} team;

static int take(struct snapshot *s) {
    s->ns = m6_now_ns();
    return m6_thread_counts(s->counts) == 0;
}

static void *work(void *arg) {
    struct worker *w = arg;
    m6_place_worker();
    for (int seen = 0;;) {
        int round;
        // wait busily: a thread that sleeps would lose its core
        while ((round = atomic_load_explicit(&team.round, memory_order_acquire)) == seen) {
        }
        if (round < 0) return NULL;
        seen = round;
        m6_call(team.fn, team.iters, w->args.a, w->args.b);
        w->counters_ok = take(&w->arrived);
        if (atomic_fetch_add(&team.arrived, 1) + 1 == team.threads) atomic_store(&team.stop_ns, m6_now_ns() + team.window_ns);
        while (atomic_load(&team.stop_ns) == 0) m6_call(team.fn, team.iters, w->args.a, w->args.b);
        w->counters_ok &= take(&w->begin);
        w->chunks = 0;
        do {
            m6_call(team.fn, team.iters, w->args.a, w->args.b);
            w->chunks++;
        } while (m6_now_ns() < atomic_load(&team.stop_ns));
        w->counters_ok &= take(&w->end);
        atomic_fetch_sub(&team.counting, 1);
        while (atomic_load(&team.counting) > 0) m6_call(team.fn, team.iters, w->args.a, w->args.b);
        w->counters_ok &= take(&w->left);
        atomic_fetch_sub(&team.busy, 1);
    }
}

int m6_team_start(int threads) {
    atomic_store(&team.round, 0);
    team.threads = threads;
    for (int i = 0; i < threads; i++)
        if (pthread_create(&workers[i].thread, NULL, work, &workers[i]) != 0) {
            m6_team_stop(i);
            return -1;
        }
    return 0;
}

void m6_team_stop(int threads) {
    atomic_store(&team.round, -1);
    for (int i = 0; i < threads; i++) pthread_join(workers[i].thread, NULL);
}

struct m6_args *m6_team_args(int thread) { return &workers[thread].args; }

// How a thread spent its time in the company of the others, from its first chunk to the end of the round: time on each
// tier as a share of it, cycles and time per tier, and whether it was interrupted too much.
struct share {
    double on[M6_NTIERS], cycles[M6_NTIERS], ns[M6_NTIERS];
    int disturbed;
};

static struct share share_of(const struct worker *w, const struct m6_team_config *cfg) {
    struct share s = {{0}, {0}, {0}, 0};
    const double wall = (double)(w->left.ns - w->arrived.ns);
    double user = 0, system = 0;
    for (int t = 0; t < M6_NTIERS; t++) {
        const struct m6_counts *b = &w->arrived.counts[t], *e = &w->left.counts[t];
        s.cycles[t] = (double)(e->cycles - b->cycles);
        s.ns[t] = e->user_ns - b->user_ns + e->system_ns - b->system_ns;
        s.on[t] = s.ns[t] / wall;
        user += e->user_ns - b->user_ns;
        system += e->system_ns - b->system_ns;
    }
    s.disturbed = system > cfg->max_system * wall || user + system < (1.0 - cfg->max_offcpu) * wall;
    return s;
}

// One round: every thread works from the start of the round until the last one has stopped counting.
static void play_round(int threads) {
    atomic_store(&team.stop_ns, 0);
    atomic_store(&team.arrived, 0);
    atomic_store(&team.counting, threads);
    atomic_store(&team.busy, threads);
    atomic_fetch_add_explicit(&team.round, 1, memory_order_release);
    while (atomic_load(&team.busy) > 0) usleep(200);
}

static double median_or_nan(const double *v, int n) { return n ? m6_stats_of(v, n).median : NAN; }

void m6_measure_team(const struct m6_test *t, uint64_t iters, int threads, const struct m6_team_config *cfg,
                     struct m6_team_result *out) {
    double on[M6_NTIERS][M6_MAX_SAMPLES], ghz[M6_NTIERS][M6_MAX_SAMPLES];
    int nghz[M6_NTIERS] = {0};

    memset(out, 0, sizeof *out);
    out->threads = threads;
    out->iters = iters;
    team.fn = t->fn;
    team.iters = iters;
    team.window_ns = (uint64_t)(cfg->window_ms * 1e6);
    // Everybody works for as long as a single thread would (m6_warm_ms). Who leaves the tier meanwhile is not waited for: the next
    // rounds run on the same data, and a round without the full team does not count anyway.
    const uint64_t begin = m6_now_ns(), end = begin + (uint64_t)(m6_warm_ms() * 1e6);
    while (m6_now_ns() < end) play_round(threads);
    out->warm_ms = (double)(m6_now_ns() - begin) * 1e-6;
    while (out->n < cfg->samples && out->attempts < M6_TEAM_ATTEMPTS * cfg->samples) {
        out->attempts++;
        play_round(threads);

        int off_tier = 0, disturbed = 0;
        double total = 0, here[M6_NTIERS] = {0}, cycles[M6_NTIERS] = {0}, ns[M6_NTIERS] = {0};
        for (int i = 0; i < threads; i++) {
            const struct worker *w = &workers[i];
            const struct share s = share_of(w, cfg);
            disturbed |= !w->counters_ok || s.disturbed;
            if (cfg->tier >= 0) off_tier |= s.on[cfg->tier] < (1.0 - cfg->max_away) * (s.on[0] + s.on[1] + s.on[2]);
            total += (double)w->chunks * (double)iters * (double)t->ops_per_iter / (double)(w->end.ns - w->begin.ns);
            for (int k = 0; k < M6_NTIERS; k++) here[k] += s.on[k], cycles[k] += s.cycles[k], ns[k] += s.ns[k];
        }
        if (off_tier || disturbed) {
            if (off_tier) out->rejected_tier++;
            else out->rejected_disturbed++;
            continue;
        }
        for (int k = 0; k < M6_NTIERS; k++) {
            on[k][out->n] = here[k];
            if (here[k] > 0.05) ghz[k][nghz[k]++] = cycles[k] / ns[k];
        }
        out->raw[out->n++] = total;
    }
    for (int k = 0; k < M6_NTIERS; k++) {
        out->on[k] = median_or_nan(on[k], out->n);
        out->freq_ghz[k] = median_or_nan(ghz[k], nghz[k]);
    }
    if (out->n) out->ops_per_ns = m6_stats_of(out->raw, out->n);
    if (out->n < M6_MIN_SAMPLES) out->status = "failed";
    else if (out->n < cfg->samples) out->status = "partial";
    else if (out->ops_per_ns.q3 - out->ops_per_ns.q1 > cfg->max_spread * out->ops_per_ns.median) out->status = "unsteady";
    else out->status = "ok";
}
