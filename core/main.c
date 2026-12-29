// m6bench: runs the selected tests on one core tier and writes one JSON record per line.
// Exit status: 0 every selected test is ok (or merely unsteady), 1 at least one is not,
//              2 usage or start-up error, 3 the machine has no cores of the requested tier,
//              4 a test did not come to an end.
#include <fnmatch.h>
#include <math.h>
#include <getopt.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "core.h"

static void usage(FILE *f) {
    fputs("usage: m6bench --list | --verify [--filter GLOB]\n"
          "       m6bench --tier S|P|E [--filter GLOB] [--out FILE] [--samples N] [--run-ms MS]\n"
          "               [--backend auto|counters|refchain] [--e-mode background|fill] [--run-id ID]\n"
          "       m6bench --tier S|P|E|A --threads N[,N...] [--window-ms MS] [...]\n"
          "  --list     print the declared tests as JSON lines and exit\n"
          "  --verify   run one iteration of every test that computes a result and compare it with a plain C version\n"
          "  --tier     core tier to measure: S (Super), P (Performance) or E (Efficiency)\n"
          "  --filter   shell-style pattern on test names, e.g. 'incore.fp.*' (default: all tests)\n"
          "  --out      append the records to FILE instead of writing them to stdout\n"
          "  --samples  valid samples per test (default 25)\n"
          "  --run-ms   target duration of one timed run in milliseconds (default 1.5, at least 0.2)\n"
          "  --max-spread  largest (q3 - q1) / median of the samples of a steady result (default 0.02, at most 0.1)\n"
          "  --backend  counters: per-thread cycle counters of the OS; refchain: time relative to a chain of\n"
          "             adds; auto (default): counters where the OS has them, else refchain\n"
          "  --e-mode   how to reach the Efficiency tier: background (default) or fill\n"
          "  --threads  run every test on N threads at once and report the rate of the whole team; tier A lets the\n"
          "             threads spread over all cores, the fastest first\n"
          "  --window-ms  time over which a team counts its work (default 10)\n"
          "  --energy   also run every test for 200 ms to measure the energy per operation\n"
          "  --run-id   identifier copied into every record\n"
          "  --invocation  which start of the program this is within the run: copied into every record; from the second start on\n"
          "             the tests run in another order\n",
          f);
}

// A kernel with a mistake may never return. It would keep the machine claimed, so a test has a time limit.
#define TIME_LIMIT_S 900
static const char *volatile running = "";

static void out_of_time(int sig) {
    static const char text[] = "m6bench: no end after 900 s: ";
    (void)sig;
    write(STDERR_FILENO, text, sizeof text - 1);
    write(STDERR_FILENO, running, strlen(running));
    write(STDERR_FILENO, "\n", 1);
    _exit(4);
}

static void start_clock(const struct m6_test *t) {
    running = t->name;
    alarm(TIME_LIMIT_S);
}

static int usable(const char *status) { return !strcmp(status, "ok") || !strcmp(status, "unsteady"); }

static int parse_tier(const char *s, enum m6_tier *tier) {
    if (!s[0] || s[1]) return -1;
    switch (s[0]) {
    case 'S': case 's': *tier = M6_TIER_S; return 0;
    case 'P': case 'p': *tier = M6_TIER_P; return 0;
    case 'E': case 'e': *tier = M6_TIER_E; return 0;
    default: return -1;
    }
}

// "1,2,4" -> {1, 2, 4}; returns how many, or -1
static int parse_threads(const char *s, int out[M6_MAX_CPUS]) {
    int n = 0;
    for (char *end; n < M6_MAX_CPUS; s = end + 1) {
        long v = strtol(s, &end, 10);
        if (end == s || v < 1 || v > M6_MAX_CPUS || (*end && *end != ',')) return -1;
        out[n++] = (int)v;
        if (!*end) return n;
    }
    return -1;
}

static int selected(const struct m6_test *t, const char *filter, enum m6_tier tier) {
    return fnmatch(filter, t->name, 0) == 0 && (t->tiers == M6_TIERS_ALL || (t->tiers & M6_TIER_BIT(tier)));
}

// The tests to run on a tier, in the order in which they run. A result can depend on the test before it, through what that
// left in the caches and in the state of the core. Every start of the program but the first therefore takes another order:
// a result that depends on it differs between the starts and is not used. The list is never freed.
static const struct m6_test **in_order(const struct m6_test *const *tests, size_t ntests, const char *filter, enum m6_tier tier,
                                       int invocation, size_t *n) {
    const struct m6_test **list = malloc((ntests ? ntests : 1) * sizeof *list);
    if (!list) {
        fputs("m6bench: out of memory\n", stderr);
        exit(2);
    }
    *n = 0;
    for (size_t i = 0; i < ntests; i++)
        if (selected(tests[i], filter, tier)) list[(*n)++] = tests[i];
    uint64_t state = (uint64_t)invocation;
    for (size_t i = *n; invocation > 1 && i > 1; i--) {
        state = state * 6364136223846793005ull + 1442695040888963407ull;
        const size_t j = (size_t)((state >> 33) % i);
        const struct m6_test *last = list[i - 1];
        list[i - 1] = list[j];
        list[j] = last;
    }
    return list;
}

static void progress(const struct m6_test *t, enum m6_tier tier, const struct m6_result *r) {
    if (r->n == 0) {
        fprintf(stderr, "%s  %-32s no valid sample in %d runs (%d off tier, %d disturbed)  [%s]\n",
                m6_tier_letter[tier], t->name, r->attempts, r->rejected_tier, r->rejected_disturbed, r->status);
        return;
    }
    double c = r->cycles_per_op.median;
    fprintf(stderr, "%s  %-32s %8.3f cycles/%-6s %8.3f %s/cycle  %3d valid of %-4d [%s]\n", m6_tier_letter[tier],
            t->name, c, t->unit, 1.0 / c, t->unit, r->n, r->attempts, r->status);
}

// One iteration of every test that can check its result. Returns the number of wrong ones.
static int verify_all(const struct m6_test *const *tests, size_t ntests, const char *filter) {
    int checked = 0, wrong = 0;
    for (size_t i = 0; i < ntests; i++) {
        const struct m6_test *t = tests[i];
        if (!t->verify || fnmatch(filter, t->name, 0) != 0) continue;
        struct m6_args args = {NULL, NULL};
        const int bad = (t->setup && t->setup(t, &args) != 0) || t->verify(t, &args, m6_call(t->fn, 1, args.a, args.b)) != 0;
        if (bad) fprintf(stderr, "m6bench: %s computes a wrong result\n", t->name);
        checked++;
        wrong += bad;
        m6_scratch_reset();
    }
    printf("results of %d kernels checked, %d wrong\n", checked, wrong);
    return checked ? wrong : 1;  // finding nothing to check is no success
}

// Every test of the list on teams of the given sizes. Returns 1 if a test failed.
static int run_teams(const struct m6_test *const *tests, size_t ntests, const struct m6_run *run, const int *sizes, int nsizes,
                     FILE *out) {
    int failed = 0;
    for (int k = 0; k < nsizes; k++) {
        const int threads = sizes[k];
        if (m6_team_start(threads) != 0) {
            fprintf(stderr, "m6bench: cannot start %d threads\n", threads);
            return 1;
        }
        for (size_t i = 0; i < ntests; i++) {
            const struct m6_test *t = tests[i];
            int ready = 1;
            start_clock(t);
            for (int j = 0; j < threads && ready; j++) {
                struct m6_args *args = m6_team_args(j);
                *args = (struct m6_args){NULL, NULL};
                ready = !t->setup || t->setup(t, args) == 0;
            }
            struct m6_team_result r = {.status = "failed", .threads = threads, .on = {NAN, NAN, NAN}, .freq_ghz = {NAN, NAN, NAN}};
            if (!ready) {
                fprintf(stderr, "m6bench: setup of %s failed\n", t->name);
                m6_report_team(out, run, t, &r);
                failed = 1;
            } else {
                struct m6_args *a = m6_team_args(0);
                m6_measure_team(t, m6_tune(t->fn, a->a, a->b, 1e5, run->tier, run->map), threads, run->team, &r);
                m6_report_team(out, run, t, &r);
                fprintf(stderr, "%s  %-32s %2d threads (S %.1f P %.1f E %.1f) %10.3f %s/ns  %3d valid of %-4d [%s]\n",
                        run->team->tier < 0 ? "A" : m6_tier_letter[run->tier], t->name, threads, r.on[M6_TIER_S],
                        r.on[M6_TIER_P], r.on[M6_TIER_E], r.ops_per_ns.median, t->unit, r.n, r.attempts, r.status);
                if (!usable(r.status)) failed = 1;
            }
            m6_scratch_reset();
        }
        m6_team_stop(threads);
    }
    return failed;
}

int main(int argc, char **argv) {
    static const struct option options[] = {
        {"list", no_argument, NULL, 'l'},          {"tier", required_argument, NULL, 't'},
        {"verify", no_argument, NULL, 'v'},
        {"filter", required_argument, NULL, 'f'},  {"out", required_argument, NULL, 'o'},
        {"samples", required_argument, NULL, 'n'}, {"run-ms", required_argument, NULL, 'm'},
        {"backend", required_argument, NULL, 'b'}, {"e-mode", required_argument, NULL, 'e'},
        {"run-id", required_argument, NULL, 'r'},  {"help", no_argument, NULL, 'h'},
        {"invocation", required_argument, NULL, 'i'}, {"energy", no_argument, NULL, 'E'},
        {"max-spread", required_argument, NULL, 's'},
        {"threads", required_argument, NULL, 'T'}, {"window-ms", required_argument, NULL, 'w'},
        {NULL, 0, NULL, 0},
    };
    struct m6_config cfg = M6_DEFAULT_CONFIG;
    struct m6_team_config team = {.window_ms = 10, .max_away = 0.02, .max_system = 0.02, .max_offcpu = 0.02, .max_spread = 0.05};
    int sizes[M6_MAX_CPUS], nsizes = 0, all_tiers = 0;
    const char *filter = "*", *out_path = NULL, *run_id = "adhoc", *backend = "auto";
    enum m6_tier tier = M6_TIER_S;
    enum m6_e_mode e_mode = M6_E_BACKGROUND;
    int list = 0, verify = 0, have_tier = 0, invocation = 1;

    for (int c; (c = getopt_long(argc, argv, "", options, NULL)) != -1;) {
        switch (c) {
        case 'l': list = 1; break;
        case 'v': verify = 1; break;
        case 'T': nsizes = parse_threads(optarg, sizes); if (nsizes < 1) { usage(stderr); return 2; } break;
        case 'i': invocation = atoi(optarg); break;
        case 'E': cfg.energy_ms = 200; break;
        case 's': cfg.max_spread = atof(optarg); break;
        case 'w': team.window_ms = atof(optarg); break;
        case 't':
            all_tiers = !strcmp(optarg, "A") || !strcmp(optarg, "a");  // reached like tier S, then spreading out
            have_tier = parse_tier(all_tiers ? "S" : optarg, &tier) == 0; if (!have_tier) { usage(stderr); return 2; } break;
        case 'f': filter = optarg; break;
        case 'o': out_path = optarg; break;
        case 'n': cfg.samples = atoi(optarg); break;
        case 'm': cfg.run_ms = atof(optarg); break;
        case 'b': backend = optarg; break;
        case 'e':
            if (!strcmp(optarg, "fill")) e_mode = M6_E_FILL;
            else if (!strcmp(optarg, "background")) e_mode = M6_E_BACKGROUND;
            else { usage(stderr); return 2; }
            break;
        case 'r': run_id = optarg; break;
        case 'h': usage(stdout); return 0;
        default: usage(stderr); return 2;
        }
    }

    size_t ntests;
    const struct m6_test *const *tests = m6_tests(&ntests);
    if (list) {
        for (size_t i = 0; i < ntests; i++) m6_report_test(stdout, tests[i]);
        return 0;
    }
    if (verify) return verify_all(tests, ntests, filter) ? 1 : 0;
    int want_counters = !strcmp(backend, "counters"), want_refchain = !strcmp(backend, "refchain");
    if ((all_tiers && !nsizes) || !(team.window_ms > 0)) {
        usage(stderr);
        return 2;
    }
    if (!have_tier || cfg.samples < M6_MIN_SAMPLES || cfg.samples > M6_MAX_SAMPLES || !(cfg.run_ms >= 2 * M6_MIN_RUN_MS) || !(cfg.max_spread > 0 && cfg.max_spread <= 0.1) ||
        !(want_counters || want_refchain || !strcmp(backend, "auto"))) {
        usage(stderr);
        return 2;
    }

    struct m6_tiermap map;
    struct m6_machine mach;
    char err[160];
    if (m6_platform_init(&map, &mach, err, sizeof err) != 0) {
        fprintf(stderr, "m6bench: %s\n", err);
        return 2;
    }
    if (map.count[tier] == 0) {
        fprintf(stderr, "m6bench: this machine has no %s cores\n", m6_tier_name[tier]);
        return 3;
    }

    size_t nselected;
    const struct m6_test **queue = in_order(tests, ntests, filter, tier, invocation, &nselected);
    if (nselected == 0) {
        fprintf(stderr, "m6bench: no test matches \"%s\" on the %s tier\n", filter, m6_tier_name[tier]);
        return 2;
    }

    if (m6_claim_machine(err, sizeof err) != 0) {
        fprintf(stderr, "m6bench: %s\n", err);
        return 2;
    }
    struct m6_placement place;
    if (m6_place_begin(tier, e_mode, &map, &place, err, sizeof err) != 0) {
        fprintf(stderr, "m6bench: %s\n", err);
        return 2;
    }
    unsigned warmup_cpus[M6_MAX_CPUS];
    m6_warmup(400.0, warmup_cpus);

    // Other processes can be in the way at the start; give them some time.
    struct m6_selfcheck check;
    m6_counters_selfcheck(tier, &cfg, &check);
    for (int tries = 0; tries < 30 && !check.ok && !want_refchain; tries++) {
        if (tries == 0) fputs("m6bench: the reference chain is off, waiting for the machine to become quiet\n", stderr);
        sleep(1);
        m6_warmup(100.0, warmup_cpus);
        m6_counters_selfcheck(tier, &cfg, &check);
    }
    // refchain is the way out where there are no counters, not where something disturbs the reference chain
    if ((want_counters || isfinite(check.cycles_per_add)) && !want_refchain && !check.ok) {
        fprintf(stderr, "m6bench: the thread counters are missing or failed their self-check on the %s tier "
                        "(%.4f cycles/add, %.3f instructions/iteration)\n",
                m6_tier_name[tier], check.cycles_per_add, check.instr_per_iter);
        m6_place_end();
        return 2;
    }
    cfg.backend = check.ok && !want_refchain ? M6_BACKEND_COUNTERS : M6_BACKEND_REFCHAIN;
    if (check.ok)
        fprintf(stderr, "%s  backend %s; counters see the reference chain as %.4f cycles/add, %.3f instructions/iteration; "
                        "a sample costs %.0f cycles\n",
                m6_tier_letter[tier], m6_backend_name[cfg.backend], check.cycles_per_add, check.instr_per_iter,
                check.sampling_cycles);
    else
        fprintf(stderr, "%s  backend %s: the thread counters are missing or failed their self-check\n",
                m6_tier_letter[tier], m6_backend_name[cfg.backend]);

    FILE *out = out_path ? fopen(out_path, "a") : stdout;
    if (!out) {
        fprintf(stderr, "m6bench: cannot open %s\n", out_path);
        m6_place_end();
        return 2;
    }
    team.tier = all_tiers ? -1 : (int)tier;
    team.samples = cfg.samples;
    struct m6_run run = {run_id, tier, e_mode, &map, &mach, &place, &cfg, nsizes ? &team : NULL, &check, warmup_cpus,
                         invocation};
    m6_report_run(out, &run);

    signal(SIGALRM, out_of_time);
    int failed = 0;
    if (nsizes) failed = run_teams(queue, nselected, &run, sizes, nsizes, out);
    else for (size_t i = 0; i < nselected; i++) {
        const struct m6_test *t = queue[i];
        struct m6_args args = {NULL, NULL};
        struct m6_result result;
        start_clock(t);
        if (t->setup && t->setup(t, &args) != 0) {
            fprintf(stderr, "m6bench: setup of %s failed\n", t->name);
            result = (struct m6_result){.status = "failed", .ns_per_op = NAN, .freq_ghz = NAN, .run_ms = NAN,
                                        .instr_per_iter = NAN, .system_share = NAN, .offcpu_share = NAN,
                                        .ref_cycles_per_add = NAN, .power_w = NAN, .energy_pj_per_op = NAN, .energy_ghz = NAN};
        } else {
            m6_measure(t, &args, tier, &map, &cfg, &result);
        }
        m6_report_result(out, &run, t, &result);
        progress(t, tier, &result);
        if (!usable(result.status)) failed = 1;
        m6_scratch_reset();
    }

    alarm(0);
    m6_place_end();
    if (out != stdout) fclose(out);
    return failed;
}
