// Output: one JSON object per line. The record layout is described in docs/framework.md; bump M6_SCHEMA
// when a field changes meaning.
#include <math.h>
#include <time.h>

#include "core.h"

const char *const m6_tier_letter[M6_NTIERS] = {"E", "P", "S"};
const char *const m6_tier_name[M6_NTIERS] = {"Efficiency", "Performance", "Super"};
const char *const m6_backend_name[] = {[M6_BACKEND_COUNTERS] = "counters", [M6_BACKEND_REFCHAIN] = "refchain"};
static const enum m6_tier tier_order[M6_NTIERS] = {M6_TIER_S, M6_TIER_P, M6_TIER_E};

static void put_str(FILE *f, const char *s) {
    fputc('"', f);
    for (; s && *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') fprintf(f, "\\%c", c);
        else if (c < 0x20) fprintf(f, "\\u%04x", c);
        else fputc(c, f);
    }
    fputc('"', f);
}

static void put_num(FILE *f, double v) {
    if (isfinite(v)) fprintf(f, "%.6g", v);
    else fputs("null", f);
}

// Every record starts with its "type" field, so each further field is written with a leading comma.
static void field_str(FILE *f, const char *key, const char *s) {
    fprintf(f, ",\"%s\":", key);
    if (s) put_str(f, s);
    else fputs("null", f);
}

static void field_num(FILE *f, const char *key, double v) {
    fprintf(f, ",\"%s\":", key);
    put_num(f, v);
}

static void field_int(FILE *f, const char *key, long long v) { fprintf(f, ",\"%s\":%lld", key, v); }

static void field_stats(FILE *f, const char *key, const struct m6_stats *st, int valid) {
    fprintf(f, ",\"%s\":", key);
    if (!valid) {
        fputs("null", f);
        return;
    }
    fprintf(f, "{\"median\":%.6g,\"min\":%.6g,\"q1\":%.6g,\"q3\":%.6g,\"max\":%.6g}", st->median, st->min, st->q1,
            st->q3, st->max);
}

static void field_cpu_counts(FILE *f, const char *key, const unsigned *counts) {
    fprintf(f, ",\"%s\":{", key);
    for (int cpu = 0, first = 1; cpu < M6_MAX_CPUS; cpu++)
        if (counts[cpu]) {
            fprintf(f, "%s\"%d\":%u", first ? "" : ",", cpu, counts[cpu]);
            first = 0;
        }
    fputc('}', f);
}

static void field_test(FILE *f, const struct m6_test *t) {
    field_str(f, "what", t->what);
    field_str(f, "explains", t->explains);
    field_str(f, "unit", t->unit);
    field_str(f, "metric", t->metric);
    field_int(f, "ops_per_iter", (long long)t->ops_per_iter);
    if (t->instr_per_iter) field_int(f, "instr_declared", (long long)t->instr_per_iter);
    else fputs(",\"instr_declared\":null", f);
    field_int(f, "param", t->param);
}

void m6_report_test(FILE *f, const struct m6_test *t) {
    fputs("{\"type\":\"test\"", f);
    field_str(f, "name", t->name);
    field_test(f, t);
    fputs(",\"tiers\":\"", f);
    for (int i = 0; i < M6_NTIERS; i++)
        if (t->tiers == M6_TIERS_ALL || (t->tiers & M6_TIER_BIT(tier_order[i]))) fputs(m6_tier_letter[tier_order[i]], f);
    fputs("\"}\n", f);
}

void m6_report_run(FILE *f, const struct m6_run *run) {
    char when[32];
    time_t now = time(NULL);
    struct tm utc;
    gmtime_r(&now, &utc);
    strftime(when, sizeof when, "%Y-%m-%dT%H:%M:%SZ", &utc);

    fputs("{\"type\":\"run\"", f);
    field_int(f, "schema", M6_SCHEMA);
    field_str(f, "run_id", run->run_id);
    field_int(f, "invocation", run->invocation);
    field_str(f, "started_utc", when);
    field_str(f, "chip", run->mach->chip);
    field_str(f, "model", run->mach->model);
    field_str(f, "os_version", run->mach->os_version);
    field_str(f, "os_build", run->mach->os_build);
    const int all = run->team && run->team->tier < 0;
    field_str(f, "tier", all ? "A" : m6_tier_letter[run->tier]);
    field_str(f, "tier_name", all ? "All" : m6_tier_name[run->tier]);
    field_str(f, "mode", run->team ? "team" : "single");
    fputs(",\"tier_cpus\":{", f);
    for (int i = 0; i < M6_NTIERS; i++) {
        fprintf(f, "%s\"%s\":[", i ? "," : "", m6_tier_letter[tier_order[i]]);
        for (int cpu = 0, first = 1; cpu < M6_MAX_CPUS; cpu++)
            if (run->map->tier_of_cpu[cpu] == (int)tier_order[i]) {
                fprintf(f, "%s%d", first ? "" : ",", cpu);
                first = 0;
            }
        fputc(']', f);
    }
    fputc('}', f);
    field_str(f, "qos", run->place->qos);
    field_int(f, "spinners", run->place->spinners);
    field_str(f, "e_mode", run->tier != M6_TIER_E ? NULL : run->e_mode == M6_E_FILL ? "fill" : "background");
    field_cpu_counts(f, "warmup_cpus", run->warmup_cpus);
    field_str(f, "backend", m6_backend_name[run->cfg->backend]);
    // the reference chain as the counters see it; null when the counters are missing or fail the check
    fputs(",\"counters_selfcheck\":", f);
    if (run->selfcheck->ok)
        fprintf(f, "{\"cycles_per_add\":%.6g,\"instr_per_iter\":%.6g,\"sampling_cycles\":%.6g,\"sampling_instructions\":%.6g}",
                run->selfcheck->cycles_per_add, run->selfcheck->instr_per_iter, run->selfcheck->sampling_cycles,
                run->selfcheck->sampling_instructions);
    else fputs("null", f);
    field_int(f, "samples", run->cfg->samples);
    field_num(f, "run_ms", run->cfg->run_ms);
    field_num(f, "warm_ms_per_mib", M6_WARM_MS_PER_MIB);
    field_num(f, "warm_ms_max", M6_WARM_MS_MAX);
    if (run->team) {
        field_num(f, "window_ms", run->team->window_ms);
        field_num(f, "max_system_share", run->team->max_system);
        field_num(f, "max_offcpu_share", run->team->max_offcpu);
        field_num(f, "max_away_share", run->team->max_away);
        field_num(f, "max_spread", run->team->max_spread);
    } else if (run->cfg->backend == M6_BACKEND_COUNTERS) {
        field_num(f, "max_system_share", run->cfg->max_system);
        field_num(f, "max_offcpu_share", run->cfg->max_offcpu);
        field_num(f, "max_slowdown", run->cfg->max_slowdown);
    } else {
        field_num(f, "ref_tolerance", run->cfg->ref_tol);
    }
    if (!run->team) field_num(f, "max_spread", run->cfg->max_spread);
    fputs("}\n", f);
    fflush(f);
}

void m6_report_result(FILE *f, const struct m6_run *run, const struct m6_test *t, const struct m6_result *r) {
    int valid = r->n > 0;
    fputs("{\"type\":\"result\"", f);
    field_int(f, "schema", M6_SCHEMA);
    field_str(f, "run_id", run->run_id);
    field_int(f, "invocation", run->invocation);
    field_str(f, "test", t->name);
    field_test(f, t);
    field_str(f, "tier", m6_tier_letter[run->tier]);
    field_str(f, "backend", m6_backend_name[run->cfg->backend]);
    field_str(f, "status", r->status);
    field_int(f, "iters", (long long)r->iters);
    field_int(f, "rounds", r->rounds);
    field_int(f, "samples", r->n);
    field_int(f, "attempts", r->attempts);
    field_int(f, "rejected_tier", r->rejected_tier);
    field_int(f, "rejected_disturbed", r->rejected_disturbed);
    field_stats(f, "cycles_per_op", &r->cycles_per_op, valid);
    field_num(f, "ops_per_cycle", valid ? 1.0 / r->cycles_per_op.median : NAN);
    field_num(f, "ns_per_op", r->ns_per_op);
    field_num(f, "freq_ghz", r->freq_ghz);
    field_num(f, "warm_ms", r->warm_ms);
    field_num(f, "run_ms", r->run_ms);
    field_num(f, "instr_per_iter", r->instr_per_iter);
    field_num(f, "system_share", r->system_share);
    field_num(f, "offcpu_share", r->offcpu_share);
    field_num(f, "ref_cycles_per_add", r->ref_cycles_per_add);
    field_num(f, "power_w", r->power_w);
    field_num(f, "energy_pj_per_op", r->energy_pj_per_op);
    field_num(f, "energy_ghz", r->energy_ghz);
    field_cpu_counts(f, "cpus", r->cpus);
    fputs(",\"raw_cycles_per_op\":[", f);
    for (int i = 0; i < r->n; i++) fprintf(f, "%s%.7g", i ? "," : "", r->raw[i]);
    fputs("]}\n", f);
    fflush(f);
}

static void field_per_tier(FILE *f, const char *key, const double *v) {
    fprintf(f, ",\"%s\":{", key);
    for (int i = 0; i < M6_NTIERS; i++) {
        fprintf(f, "%s\"%s\":", i ? "," : "", m6_tier_letter[tier_order[i]]);
        put_num(f, v[tier_order[i]]);
    }
    fputc('}', f);
}

void m6_report_team(FILE *f, const struct m6_run *run, const struct m6_test *t, const struct m6_team_result *r) {
    fputs("{\"type\":\"team\"", f);
    field_int(f, "schema", M6_SCHEMA);
    field_str(f, "run_id", run->run_id);
    field_int(f, "invocation", run->invocation);
    field_str(f, "test", t->name);
    field_test(f, t);
    field_str(f, "tier", run->team->tier < 0 ? "A" : m6_tier_letter[run->tier]);
    field_int(f, "threads", r->threads);
    field_per_tier(f, "threads_on", r->on);
    field_str(f, "status", r->status);
    field_int(f, "iters", (long long)r->iters);
    field_int(f, "samples", r->n);
    field_int(f, "attempts", r->attempts);
    field_int(f, "rejected_tier", r->rejected_tier);
    field_int(f, "rejected_disturbed", r->rejected_disturbed);
    field_num(f, "warm_ms", r->warm_ms);
    field_stats(f, "ops_per_ns", &r->ops_per_ns, r->n > 0);
    field_per_tier(f, "freq_ghz", r->freq_ghz);
    fputs(",\"raw_ops_per_ns\":[", f);
    for (int i = 0; i < r->n; i++) fprintf(f, "%s%.6g", i ? "," : "", r->raw[i]);
    fputs("]}\n", f);
    fflush(f);
}
