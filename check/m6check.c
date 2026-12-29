// Self-check of the measurement core: kernels and conditions whose outcome is known beforehand.
//   m6check --tier S|P|E [--e-mode background|fill]     exit status 0 when everything is as it must be
// `make check` runs it on every tier; core/run.py does so before every run for the record.
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <signal.h>
#include <spawn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#include "core.h"

uint64_t m6c_chain(uint64_t iters, void *a, void *b);
uint64_t m6c_diluted_chain(uint64_t iters, void *a, void *b);
uint64_t m6c_nops(uint64_t iters, void *a, void *b);

static int failures;

static void expect(int ok, const char *what, const char *detail) {
    if (!ok) failures++;
    printf("  %-4s %s%s%s\n", ok ? "ok" : "FAIL", what, detail[0] ? ": " : "", detail);
}

static void expect_near(const char *what, double got, double want, double tolerance) {
    char detail[96];
    snprintf(detail, sizeof detail, "%.4f, expected %.4f within %.1f%%", got, want, 100 * tolerance);
    expect(fabs(got - want) <= tolerance * want, what, detail);
}

static void check_statistics(void) {
    const double one[] = {7}, four[] = {4, 1, 3, 2}, five[] = {50, 10, 40, 20, 30};
    double many[25];
    for (int i = 0; i < 25; i++) many[i] = (i * 7) % 25;  // 0..24 in another order
    struct m6_stats a = m6_stats_of(one, 1), b = m6_stats_of(four, 4), c = m6_stats_of(five, 5), d = m6_stats_of(many, 25);
    expect(a.median == 7 && a.min == 7 && a.q1 == 7 && a.q3 == 7 && a.max == 7, "statistics of one value", "");
    expect(b.median == 2.5 && b.min == 1 && b.q1 == 2 && b.q3 == 3 && b.max == 4, "statistics of four values", "");
    expect(c.median == 30 && c.min == 10 && c.q1 == 20 && c.q3 == 40 && c.max == 50, "statistics of five values", "");
    expect(d.median == 12 && d.min == 0 && d.q1 == 6 && d.q3 == 18 && d.max == 24, "statistics of 25 values", "");
    expect(four[0] == 4 && four[3] == 2, "statistics leave their input alone", "");
}

// Kernels that no valid sample may come from. Each works for about as long as a normal run.
static uint64_t sleeps(uint64_t iters, void *a, void *b) {  // gives up the cpu for part of the run
    for (uint64_t i = 0; i < iters; i++) {
        m6_ref_chain(20000, a, b);
        usleep(100);
    }
    return 0;
}

// Spends its time in the kernel, some microseconds at a stretch as an interrupt would. Much shorter calls such
// as getppid() are booked as user time on the Super cores and would not do.
static int zeros;  // file descriptor of /dev/zero
static uint64_t lives_in_the_kernel(uint64_t iters, void *a, void *b) {
    static char buffer[1 << 18];
    (void)a, (void)b;
    for (uint64_t i = 0; i < iters; i++)
        if (read(zeros, buffer, sizeof buffer) != sizeof buffer) return 1;
    return 0;
}

// Leaves the tier in the middle of the run and comes back. As a rule it starts and ends on the tier, so that
// only the counters can tell. The scheduler takes up to tens of milliseconds to move a thread after a change
// of its QoS class, so the kernel waits for the move and notes whether it happened.
static qos_class_t home_qos, away_qos;
static const struct m6_tiermap *wander_map;
static enum m6_tier wander_home;
static int wander_calls, wander_left[1024];  // for every call: did the thread leave the tier?

static int run_until_tier(int home, double max_ms) {
    uint64_t start = m6_now_ns();
    while (m6_now_ns() - start < (uint64_t)(max_ms * 1e6)) {
        m6_ref_chain(2000, NULL, NULL);
        int cpu = m6_current_cpu();
        if (cpu >= 0 && (wander_map->tier_of_cpu[cpu] == (int)wander_home) == home) return 1;
    }
    return 0;
}

static uint64_t wanders(uint64_t iters, void *a, void *b) {
    (void)a, (void)b;
    int left = 0;
    for (uint64_t i = 0; i < iters; i++) {
        pthread_set_qos_class_self_np(away_qos, 0);
        left |= run_until_tier(0, 20);
        pthread_set_qos_class_self_np(home_qos, 0);
        run_until_tier(1, 20);
    }
    if (wander_calls < 1024) wander_left[wander_calls++] = left;
    return 0;
}

// A process that does nothing but start other processes, as a build does. It leaves no trace in the samples of
// the thread under test, yet slows it down on the Efficiency cores by one per cent and more.
static pid_t start_busy_neighbour(void) {
    extern char **environ;
    // bounded, in case nobody is left to stop it
    char *const argv[] = {"sh", "-c", "i=0; while [ $i -lt 20000 ]; do /usr/bin/true; i=$((i+1)); done", NULL};
    pid_t pid;
    return posix_spawn(&pid, "/bin/sh", NULL, NULL, argv, environ) == 0 ? pid : -1;
}

// A walk around a ring of pointers; *a = where it goes on.
static uint64_t walks(uint64_t iters, void *a, void *b) {
    void **p = *(void ***)a;
    (void)b;
    for (uint64_t i = 0; i < iters; i++) p = *p;
    *(void ***)a = p;
    return 0;
}

// A random ring of one pointer per line, which the caches do not hold: afterwards something much larger was written.
static int setup_cold_ring(const struct m6_test *t, struct m6_args *args) {
    const size_t line = 128, n = (size_t)t->param / line, flood = 64 << 20;
    char *ring = m6_scratch_alloc((size_t)t->param), *other = malloc(flood);
    size_t *order = malloc(n * sizeof *order);
    void **position = m6_scratch_alloc(sizeof *position);
    if (!other || !order) return -1;
    uint64_t state = 1;
    for (size_t i = 0; i < n; i++) order[i] = i;
    for (size_t i = n - 1; i > 0; i--) {
        state = state * 6364136223846793005ull + 1442695040888963407ull;
        const size_t j = (size_t)((state >> 33) % (i + 1)), k = order[i];
        order[i] = order[j];
        order[j] = k;
    }
    for (size_t i = 0; i < n; i++) *(void **)(ring + order[i] * line) = ring + order[(i + 1) % n] * line;
    memset(other, 1, flood);
    for (size_t i = 0; i < flood; i += 64) (void)*(volatile char *)(other + i);  // writing alone leaves part of the ring in L2
    *position = other[flood - 1] ? ring + order[0] * line : NULL;
    free(other);
    free(order);
    args->a = position;
    return 0;
}

static struct m6_result measure(m6_kernel_fn fn, uint64_t ops, uint64_t instr, enum m6_tier tier,
                                const struct m6_tiermap *map, struct m6_config cfg, enum m6_backend backend) {
    const struct m6_test t = {.name = "check", .what = "check", .unit = "op", .metric = "cycles_per_op", .fn = fn,
                              .ops_per_iter = ops, .instr_per_iter = instr};
    const struct m6_args none = {NULL, NULL};
    struct m6_result r;
    cfg.backend = backend;
    m6_measure(&t, &none, tier, map, &cfg, &r);
    return r;
}

static void expect_disturbed(const char *what, struct m6_result r) {
    char detail[128];
    snprintf(detail, sizeof detail, "%d valid of %d runs, %d off tier, %d disturbed, status %s", r.n, r.attempts,
             r.rejected_tier, r.rejected_disturbed, r.status);
    // the thread may also be off the tier now and then, but the disturbance itself must have been noticed
    expect(!strcmp(r.status, "failed") && r.n == 0 && 10 * r.rejected_disturbed > r.attempts, what, detail);
}

// Every timed run in which the thread left the tier must have been rejected for that reason.
static void expect_off_tier_noticed(struct m6_result r) {
    int left = 0;
    for (int i = wander_calls - r.attempts; i < wander_calls; i++) left += wander_left[i];
    char detail[128];
    snprintf(detail, sizeof detail, "left it in %d of %d runs, %d rejected as off tier", left, r.attempts, r.rejected_tier);
    expect(wander_calls < 1024 && left > 0 && r.rejected_tier >= left, "visits to another tier are noticed", detail);
}

int main(int argc, char **argv) {
    enum m6_tier tier = M6_TIER_S;
    enum m6_e_mode e_mode = M6_E_BACKGROUND;
    int usage = argc != 3 && argc != 5;
    if (!usage && !strcmp(argv[1], "--tier") && strlen(argv[2]) == 1 && strchr("SPE", argv[2][0]))
        tier = argv[2][0] == 'S' ? M6_TIER_S : argv[2][0] == 'P' ? M6_TIER_P : M6_TIER_E;
    else usage = 1;
    if (!usage && argc == 5) {
        if (!strcmp(argv[3], "--e-mode") && !strcmp(argv[4], "fill")) e_mode = M6_E_FILL;
        else usage = strcmp(argv[3], "--e-mode") || strcmp(argv[4], "background");
    }
    if (usage) {
        fputs("usage: m6check --tier S|P|E [--e-mode background|fill]\n", stderr);
        return 2;
    }
    struct m6_tiermap map;
    struct m6_machine mach;
    struct m6_placement place;
    char err[160];
    if (m6_platform_init(&map, &mach, err, sizeof err) != 0 || m6_claim_machine(err, sizeof err) != 0) {
        fprintf(stderr, "m6check: %s\n", err);
        return 2;
    }
    printf("%s tier%s\n", m6_tier_name[tier], e_mode == M6_E_FILL ? ", fill mode" : "");
    check_statistics();
    if (map.count[tier] == 0) {
        printf("  this machine has no such cores\n");
        return failures ? 1 : 0;
    }
    if (m6_place_begin(tier, e_mode, &map, &place, err, sizeof err) != 0) {
        fprintf(stderr, "m6check: %s\n", err);
        return 2;
    }
    unsigned cpus[M6_MAX_CPUS];
    m6_warmup(400.0, cpus);
    const struct m6_config cfg = M6_DEFAULT_CONFIG;
    const int drifting = tier == M6_TIER_E && e_mode == M6_E_BACKGROUND;  // the clock of the cluster changes

    // the reference chain through the counters
    struct m6_selfcheck self;
    m6_counters_selfcheck(tier, &cfg, &self);
    for (int tries = 0; tries < 10 && !self.ok; tries++) {  // something else may be busy
        sleep(1);
        m6_counters_selfcheck(tier, &cfg, &self);
    }
    expect(self.ok, "self-check of the counters", "");
    expect_near("reference chain, cycles per add", self.cycles_per_add, 1.0, 0.003);
    expect_near("reference chain, instructions per iteration", self.instr_per_iter, M6_REF_INSTR, 0.0005);

    // kernels with a known cost, through both backends; refchain can follow a changing clock only roughly
    const double loose = drifting ? 0.03 : 0.01;
    struct m6_result one = measure(m6c_chain, 16, 18, tier, &map, cfg, M6_BACKEND_COUNTERS);
    expect(!strcmp(one.status, "ok"), "one-cycle chain, status", one.status);
    expect_near("one-cycle chain, cycles per operation", one.cycles_per_op.median, 1.0, 0.002);
    // on busy Efficiency cores every run may contain an interrupt, whose instructions count too
    expect_near("one-cycle chain, instructions per iteration", one.instr_per_iter, 18, drifting ? 0.005 : 0.0005);
    struct m6_result half = measure(m6c_diluted_chain, 16, 18, tier, &map, cfg, M6_BACKEND_COUNTERS);
    expect_near("half-cycle operations, cycles per operation", half.cycles_per_op.median, 0.5, 0.002);
    struct m6_result one_ref = measure(m6c_chain, 16, 18, tier, &map, cfg, M6_BACKEND_REFCHAIN);
    expect_near("one-cycle chain, refchain backend", one_ref.cycles_per_op.median, 1.0, loose);
    struct m6_result nops = measure(m6c_nops, 256, 256, tier, &map, cfg, M6_BACKEND_COUNTERS);
    struct m6_result nops_ref = measure(m6c_nops, 256, 256, tier, &map, cfg, M6_BACKEND_REFCHAIN);
    expect_near("nops, refchain against counters", nops_ref.cycles_per_op.median, nops.cycles_per_op.median, loose);

    // the length of a run: from a third to three times the wanted one where the clock changes in that range
    const double low = drifting ? 0.25 : 0.7, high = drifting ? 4.0 : 1.4;
    char detail[96];
    snprintf(detail, sizeof detail, "%.2f ms, wanted %.2f", one.run_ms, cfg.run_ms);
    expect(one.run_ms > low * cfg.run_ms && one.run_ms < high * cfg.run_ms, "length of a run", detail);
    struct m6_config brief = cfg;
    brief.run_ms = 0.2;
    if (!drifting)
        expect_near("one-cycle chain in runs of 0.2 ms, cycles per operation",
                    measure(m6c_chain, 16, 18, tier, &map, brief, M6_BACKEND_COUNTERS).cycles_per_op.median, 1.0, 0.002);
    brief.run_ms = 0.01;
    brief.max_rounds = 1;
    struct m6_result hasty = measure(m6c_chain, 16, 18, tier, &map, brief, M6_BACKEND_COUNTERS);
    expect(!strcmp(hasty.status, "short") || !strcmp(hasty.status, "failed"),
           "runs that are too short are not accepted", hasty.status);

    // a declaration that contradicts the kernel is noticed, in both directions and in a long body too
    static const struct {
        m6_kernel_fn fn;
        uint64_t ops, wrong;
    } lies[] = {{m6c_chain, 16, 17}, {m6c_chain, 16, 19}, {m6c_nops, 256, 255}, {m6c_nops, 256, 257}};
    for (size_t i = 0; i < sizeof lies / sizeof lies[0]; i++) {
        snprintf(detail, sizeof detail, "%llu declared", (unsigned long long)lies[i].wrong);
        expect(!strcmp(measure(lies[i].fn, lies[i].ops, lies[i].wrong, tier, &map, cfg, M6_BACKEND_COUNTERS).status,
                       "mismatch"), "one instruction too few or too many is a mismatch", detail);
    }

    // data that fits into the L2 cache is there before the first sample
    const struct m6_test ring = {.name = "ring", .what = "check", .unit = "load", .metric = "cycles_per_op", .fn = walks,
                                 .ops_per_iter = 1, .param = tier == M6_TIER_E ? 4 << 20 : 12 << 20};
    struct m6_args cell;
    struct m6_result walk = {.n = 0};
    struct m6_config first_try = cfg;  // a second round would find the ring warm because of the first
    first_try.max_rounds = 1;
    if (setup_cold_ring(&ring, &cell) == 0) m6_measure(&ring, &cell, tier, &map, &first_try, &walk);
    snprintf(detail, sizeof detail, "first sample %.1f cycles per load, median %.1f, %.2f ms per run", walk.n ? walk.raw[0] : NAN,
             walk.cycles_per_op.median, walk.run_ms);
    expect(walk.n > 0 && walk.raw[0] < 1.3 * walk.cycles_per_op.median && walk.run_ms > low * cfg.run_ms,
           "data that fits into the L2 cache is there from the first sample on", detail);
    m6_scratch_reset();

    // disturbed runs are thrown away
    struct m6_config few = cfg;
    few.samples = M6_MIN_SAMPLES;
    few.max_rounds = 1;
    expect_disturbed("a kernel that sleeps gives no sample", measure(sleeps, 1, 0, tier, &map, few, M6_BACKEND_COUNTERS));
    zeros = open("/dev/zero", O_RDONLY);
    expect_disturbed("a kernel that works mostly in system calls gives no sample",
                     measure(lives_in_the_kernel, 1, 0, tier, &map, few, M6_BACKEND_COUNTERS));
    home_qos = qos_class_self();
    away_qos = tier == M6_TIER_E ? QOS_CLASS_USER_INTERACTIVE : QOS_CLASS_BACKGROUND;
    wander_map = &map;
    wander_home = tier;
    if (e_mode == M6_E_BACKGROUND)  // in fill mode there is no QoS class that would bring the thread back
        expect_off_tier_noticed(measure(wanders, 1, 0, tier, &map, few, M6_BACKEND_COUNTERS));

    // a core slowed down by other processes is noticed
    if (drifting) {
        pid_t neighbour[3];
        for (int i = 0; i < 3; i++) neighbour[i] = start_busy_neighbour();
        usleep(200000);
        struct m6_config once = cfg;
        once.max_rounds = 1;
        struct m6_result r = measure(m6c_nops, 256, 256, tier, &map, once, M6_BACKEND_COUNTERS);
        for (int i = 0; i < 3; i++)
            if (neighbour[i] > 0) {
                kill(neighbour[i], SIGKILL);
                waitpid(neighbour[i], NULL, 0);
            }
        snprintf(detail, sizeof detail, "reference chain at %.4f cycles/add, status %s", r.ref_cycles_per_add, r.status);
        expect(strcmp(r.status, "ok") != 0, "a result taken beside busy processes is not accepted", detail);
    }

    m6_place_end();
    printf("  %s\n", failures ? "FAILED" : "passed");
    return failures ? 1 : 0;
}
