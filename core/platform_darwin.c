// macOS on Apple silicon. There is no thread affinity here, so a tier is reached through QoS classes plus
// busy threads that occupy the faster tiers, and every timed run is checked afterwards (sample.c).
#include <CoreFoundation/CoreFoundation.h>
#include <errno.h>
#include <fcntl.h>
#include <IOKit/IOKitLib.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <time.h>

#include "platform.h"

#define M6_MAX_LEVELS 8

// The kernel counts instructions, cycles, time and energy for every thread, separately for each
// performance level (in the order of sysctl hw.perflevelN), and hands the counts of the calling thread
// to unprivileged code. libsystem_kernel exports the call but no public header declares it, so the
// counts are verified against the reference chain before they are trusted (m6_counters_selfcheck).
extern int thread_selfcounts(uint32_t kind, void *buf, size_t size) __attribute__((weak_import));
enum { SELFCOUNTS_PER_LEVEL = 6, SELFCOUNTS_FIELDS = 5 };  // instructions, cycles, user, system, energy

static int nlevels;                    // performance levels of this machine
static int level_tier[M6_MAX_LEVELS];  // enum m6_tier of each level
static double tick_ns;                 // length of one mach time unit

uint64_t m6_now_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

int m6_current_cpu(void) {
    size_t cpu = 0;
    return pthread_cpu_number_np(&cpu) == 0 ? (int)cpu : -1;
}

static void sysctl_str(const char *name, char *buf, size_t len) {
    size_t n = len;
    if (sysctlbyname(name, buf, &n, NULL, 0) != 0) buf[0] = 0;
    buf[len - 1] = 0;
}

static int sysctl_int(const char *name, int *out) {
    size_t n = sizeof *out;
    return sysctlbyname(name, out, &n, NULL, 0);
}

size_t m6_physical_memory(void) {
    uint64_t bytes = 0;
    size_t n = sizeof bytes;
    return sysctlbyname("hw.memsize", &bytes, &n, NULL, 0) == 0 ? (size_t)bytes : 0;
}

// Copies a data property of a device-tree node; returns the number of bytes the property has (at most len).
static size_t dt_bytes(io_registry_entry_t node, CFStringRef key, void *buf, size_t len) {
    size_t n = 0;
    CFTypeRef v = IORegistryEntryCreateCFProperty(node, key, kCFAllocatorDefault, 0);
    if (v && CFGetTypeID(v) == CFDataGetTypeID()) {
        n = (size_t)CFDataGetLength(v);
        if (n > len) n = len;
        memcpy(buf, CFDataGetBytePtr(v), n);
    }
    if (v) CFRelease(v);
    return n;
}

// sysctl gives the tier names and sizes; the device tree gives the cluster type of every cpu number:
// E, P (the fastest cores) or M (the middle tier). On a chip whose fastest tier macOS calls "Super",
// device-tree P is our S and M is our P. The two sources must agree on the size of every tier.
static int read_tiermap(struct m6_tiermap *map, char *err, size_t errlen) {
    int has_super = 0, want[M6_NTIERS] = {0};
    nlevels = 0;
    if (sysctl_int("hw.nperflevels", &nlevels) != 0 || nlevels < 1 || nlevels > M6_MAX_LEVELS) {
        nlevels = 0;
        snprintf(err, errlen, "sysctl hw.nperflevels is not available or out of range");
        return -1;
    }
    for (int i = 0; i < nlevels; i++) {
        char key[64], name[32];
        int n = 0;
        snprintf(key, sizeof key, "hw.perflevel%d.name", i);
        sysctl_str(key, name, sizeof name);
        snprintf(key, sizeof key, "hw.perflevel%d.logicalcpu", i);
        sysctl_int(key, &n);
        int tier = name[0] == 'S' ? M6_TIER_S : name[0] == 'P' ? M6_TIER_P : name[0] == 'E' ? M6_TIER_E : -1;
        if (tier < 0) {
            snprintf(err, errlen, "unknown performance level name \"%s\"", name);
            return -1;
        }
        want[tier] = n;
        level_tier[i] = tier;
        if (tier == M6_TIER_S) has_super = 1;
    }

    memset(map, 0, sizeof *map);
    for (int i = 0; i < M6_MAX_CPUS; i++) map->tier_of_cpu[i] = -1;
    io_registry_entry_t cpus = IORegistryEntryFromPath(kIOMainPortDefault, "IODeviceTree:/cpus");
    io_iterator_t it = IO_OBJECT_NULL;
    if (cpus == IO_OBJECT_NULL || IORegistryEntryGetChildIterator(cpus, "IODeviceTree", &it) != KERN_SUCCESS) {
        snprintf(err, errlen, "cannot read the cpu nodes of the device tree");
        return -1;
    }
    for (io_registry_entry_t node; (node = IOIteratorNext(it)) != IO_OBJECT_NULL; IOObjectRelease(node)) {
        char type = 0;
        uint32_t cpu = 0;
        if (dt_bytes(node, CFSTR("cluster-type"), &type, 1) != 1 || dt_bytes(node, CFSTR("cpu-id"), &cpu, 4) != 4)
            continue;  // not a cpu node
        int tier = type == 'E' ? M6_TIER_E : type == 'M' ? M6_TIER_P : type == 'P' ? (has_super ? M6_TIER_S : M6_TIER_P) : -1;
        if (tier < 0 || cpu >= M6_MAX_CPUS) {
            snprintf(err, errlen, "unexpected device-tree cpu node (cluster type '%c', cpu %u)", type, cpu);
            return -1;
        }
        map->tier_of_cpu[cpu] = tier;
        map->count[tier]++;
        map->ncpu++;
    }
    IOObjectRelease(it);
    IOObjectRelease(cpus);

    static const char *const names[M6_NTIERS] = {"Efficiency", "Performance", "Super"};
    for (int t = 0; t < M6_NTIERS; t++)
        if (map->count[t] != want[t]) {
            snprintf(err, errlen, "%s cores: the device tree lists %d, sysctl lists %d", names[t], map->count[t],
                     want[t]);
            return -1;
        }
    return 0;
}

int m6_platform_init(struct m6_tiermap *map, struct m6_machine *mach, char *err, size_t errlen) {
    sysctl_str("machdep.cpu.brand_string", mach->chip, sizeof mach->chip);
    sysctl_str("hw.model", mach->model, sizeof mach->model);
    sysctl_str("kern.osproductversion", mach->os_version, sizeof mach->os_version);
    sysctl_str("kern.osversion", mach->os_build, sizeof mach->os_build);
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    tick_ns = (double)tb.numer / (double)tb.denom;
    return read_tiermap(map, err, errlen);
}

int m6_thread_counts(struct m6_counts out[M6_NTIERS]) {
    uint64_t buf[SELFCOUNTS_FIELDS * M6_MAX_LEVELS] = {0};
    if (thread_selfcounts == NULL || nlevels == 0 || thread_selfcounts(SELFCOUNTS_PER_LEVEL, buf, sizeof buf) != 0)
        return -1;
    memset(out, 0, M6_NTIERS * sizeof out[0]);
    for (int i = 0; i < nlevels; i++) {
        const uint64_t *level = &buf[SELFCOUNTS_FIELDS * i];
        struct m6_counts *c = &out[level_tier[i]];
        c->instructions += level[0];
        c->cycles += level[1];
        c->user_ns += (double)level[2] * tick_ns;
        c->system_ns += (double)level[3] * tick_ns;
        c->energy_nj += (double)level[4];
    }
    return 0;
}

int m6_claim_machine(char *err, size_t errlen) {
    static const char path[] = "/tmp/m6bench.lock";  // the same file for every copy of the program
    int fd = open(path, O_CREAT | O_RDWR | O_CLOEXEC, 0666);
    if (fd < 0) {
        snprintf(err, errlen, "cannot open %s: %s", path, strerror(errno));
        return -1;
    }
    fchmod(fd, 0666);  // whatever the umask, so that other users can claim the machine too
    if (flock(fd, LOCK_EX | LOCK_NB) == 0) return 0;  // held until the process exits
    fputs("m6bench: waiting for another measurement on this machine to finish\n", stderr);
    while (flock(fd, LOCK_EX) != 0)
        if (errno != EINTR) {
            snprintf(err, errlen, "cannot lock %s: %s", path, strerror(errno));
            return -1;
        }
    return 0;
}

static pthread_t spin_thread[M6_MAX_CPUS];
static int spin_count;
static atomic_int spin_stop;
static qos_class_t measuring_qos;

static void *spin(void *arg) {
    (void)arg;
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
    while (!atomic_load_explicit(&spin_stop, memory_order_relaxed)) {
    }
    return NULL;
}

// A lone busy thread at any QoS above background runs on the fastest tier, and background QoS confines
// it to the Efficiency tier. A slower tier is reached at full speed by occupying every faster core with
// a user-interactive busy thread and running the measuring thread at utility QoS. Were the measuring
// thread user-interactive too, the scheduler would rotate all of them over the fast cores and the
// measuring thread would spend most of its time there.
int m6_place_begin(enum m6_tier tier, enum m6_e_mode e_mode, const struct m6_tiermap *map,
                   struct m6_placement *out, char *err, size_t errlen) {
    qos_class_t qos = QOS_CLASS_USER_INTERACTIVE;
    int spinners = 0;
    out->qos = "user-interactive";
    if (tier == M6_TIER_E && e_mode == M6_E_BACKGROUND) {
        qos = QOS_CLASS_BACKGROUND;
        out->qos = "background";
    } else if (tier != M6_TIER_S) {
        for (int faster = tier + 1; faster < M6_NTIERS; faster++) spinners += map->count[faster];
        if (spinners > 0) {
            qos = QOS_CLASS_UTILITY;
            out->qos = "utility";
        }
    }
    out->spinners = spinners;

    measuring_qos = qos;

    atomic_store(&spin_stop, 0);
    for (spin_count = 0; spin_count < spinners; spin_count++)
        if (pthread_create(&spin_thread[spin_count], NULL, spin, NULL) != 0) {
            snprintf(err, errlen, "cannot start busy thread %d", spin_count);
            m6_place_end();
            return -1;
        }
    if (pthread_set_qos_class_self_np(qos, 0) != 0) {
        snprintf(err, errlen, "cannot set the QoS class of the measuring thread");
        m6_place_end();
        return -1;
    }
    return 0;
}

void m6_place_worker(void) { pthread_set_qos_class_self_np(measuring_qos, 0); }

void m6_place_end(void) {
    atomic_store(&spin_stop, 1);
    while (spin_count > 0) pthread_join(spin_thread[--spin_count], NULL);
}
