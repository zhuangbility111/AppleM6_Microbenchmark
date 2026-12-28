// Everything that depends on the operating system: which cpu belongs to which tier, how the measuring
// thread gets onto a tier, the clock, the per-thread hardware counters and the machine description.
// Only macOS is implemented.
#ifndef M6_PLATFORM_H
#define M6_PLATFORM_H

#include <stddef.h>
#include <stdint.h>

#include "m6.h"

#define M6_MAX_CPUS 64

struct m6_tiermap {
    int ncpu;
    int tier_of_cpu[M6_MAX_CPUS];  // enum m6_tier, or -1 for a cpu number that does not exist
    int count[M6_NTIERS];
};

struct m6_machine {
    char chip[64], model[32], os_version[32], os_build[32];
};

// How to reach the Efficiency tier: background QoS (always on the tier, but the cluster runs at a low and
// changing frequency) or filling the faster tiers with busy threads (top frequency, but the thread is on
// the tier only part of the time).
enum m6_e_mode { M6_E_BACKGROUND, M6_E_FILL };

struct m6_placement {
    const char *qos;  // QoS class of the measuring thread
    int spinners;     // busy threads started to occupy the faster tiers
};

// What the calling thread has done so far on the cores of one tier.
struct m6_counts {
    uint64_t instructions, cycles;
    double user_ns, system_ns;  // time on a cpu, in user code and in the kernel
    double energy_nj;           // of the core; brought up to date only every few milliseconds
};

int m6_platform_init(struct m6_tiermap *map, struct m6_machine *mach, char *err, size_t errlen);

// Waits until no other process on this machine is measuring; the claim ends with the process. Two
// measurements at once would compete for cores, the shared L2 and memory bandwidth, which the validity
// checks of the samples do not notice.
int m6_claim_machine(char *err, size_t errlen);

size_t m6_physical_memory(void);  // bytes; 0 when unknown

uint64_t m6_now_ns(void);
int m6_current_cpu(void);  // -1 when unknown

// Arranges for the calling thread to run on `tier` as far as the OS allows. Placement is a preference,
// not a guarantee: every timed run must still be checked (see sample.c).
int m6_place_begin(enum m6_tier tier, enum m6_e_mode e_mode, const struct m6_tiermap *map,
                   struct m6_placement *out, char *err, size_t errlen);
void m6_place_worker(void);  // puts the calling thread into the QoS class that m6_place_begin chose
void m6_place_end(void);

// Hardware counters of the calling thread, split by tier; needs no privileges. Returns 0 on success and
// -1 when the OS does not provide them. Call m6_platform_init() first.
int m6_thread_counts(struct m6_counts out[M6_NTIERS]);

#endif
