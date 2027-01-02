/* Clock shim, preloaded into the scanned program and all its children.
 *
 * Moves CLOCK_REALTIME by DOOMSDATE_SHIFT_US microseconds for every library
 * of the process (Python, OpenSSL, SQLite, ...), and counts the readings, which
 * lets the scanner notice native code that looks at the clock by itself.
 * Monotonic clocks are left alone.  Files touched since DOOMSDATE_START_NS
 * (the start of the scan) show a shifted timestamp, so that a program comparing
 * "now" with the age of a file it has just written sees a consistent world.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#if __has_include(<execinfo.h>)
#include <execinfo.h>
#else
#define backtrace(frames, n) 0
#endif
#include <pthread.h>
#include <semaphore.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>

#define NS 1000000000LL
#define DAY_NS (86400LL * NS)
#define EXPORT __attribute__((visibility("default")))
#define NEXT(name) \
    static __typeof__(&name) next; \
    if (!next) next = (__typeof__(&name))dlsym(RTLD_NEXT, #name)

static volatile long long shift_ns;
static long long start_ns;
static atomic_int ready, counting;
static _Atomic unsigned long long reads, apart_reads;

static void setup(void) {
    if (atomic_load_explicit(&ready, memory_order_acquire)) return;
    const char *s = getenv("DOOMSDATE_SHIFT_US"), *t = getenv("DOOMSDATE_START_NS");
    shift_ns = s ? atoll(s) * 1000 : 0;
    start_ns = t ? atoll(t) : 0;
    atomic_store_explicit(&ready, 1, memory_order_release);
}

__attribute__((constructor)) static void init(void) { setup(); }

/* Number of wall-clock readings made in this process so far. */
EXPORT unsigned long long doomsdate_reads(void) {
    if (!atomic_load(&counting)) {
        void *f[2];
        backtrace(f, 2);  /* the first call loads a library: now rather than in the middle of anything */
        atomic_store(&counting, 1);
    }
    return atomic_load(&reads);
}
/* Those of the OpenSSL inside the "cryptography" package, not in the above. */
EXPORT unsigned long long doomsdate_reads_apart(void) { return atomic_load(&apart_reads); }
EXPORT long long doomsdate_shift_us(void) { setup(); return shift_ns / 1000; }
EXPORT void doomsdate_set_shift_us(long long us) { setup(); shift_ns = us * 1000; }

/* To let midnight pass in the middle of a test: the clock does not reach the
 * instant before its reading number "left", and has reached it then, as if the
 * program had been held up just long enough. */
static volatile long long turn_ns;
static atomic_int turn_left;
EXPORT void doomsdate_turn(long long us, int left) {
    atomic_store(&turn_left, left);
    turn_ns = us * 1000;
}
EXPORT int doomsdate_turn_left(void) { return atomic_load(&turn_left); }

static long long turn(long long t, int counts) {
    int left = counts ? atomic_fetch_sub(&turn_left, 1) : atomic_load(&turn_left) + 1;
    if (left > 1) return t < turn_ns ? t : turn_ns - 1000;
    if (left == 1 && counts && t < turn_ns) {
        shift_ns += turn_ns - t;
        return turn_ns;
    }
    return t;
}

static int real_gettime(clockid_t id, struct timespec *ts) {
    NEXT(clock_gettime);
    return next(id, ts);
}

static long long ns_of(const struct timespec *t) { return t->tv_sec * NS + t->tv_nsec; }
static struct timespec ts_of(long long n) {
    struct timespec t = {n / NS, n % NS};
    if (t.tv_nsec < 0) { t.tv_nsec += NS; t.tv_sec -= 1; }
    return t;
}
static long long now_ns(void) {
    struct timespec t;
    real_gettime(CLOCK_REALTIME, &t);
    return ns_of(&t);
}

static int is_wall(clockid_t id) {
    return id == CLOCK_REALTIME
#ifdef CLOCK_REALTIME_COARSE
        || id == CLOCK_REALTIME_COARSE
#endif
#ifdef CLOCK_TAI
        || id == CLOCK_TAI
#endif
        ;
}

static int shifted(clockid_t id, struct timespec *ts, int counts) {
    int r = real_gettime(id, ts);
    if (r == 0 && is_wall(id)) {
        setup();
        if (counts) atomic_fetch_add_explicit(&reads, 1, memory_order_relaxed);
        if (turn_ns) *ts = ts_of(turn(ns_of(ts) + shift_ns, counts));
        else if (shift_ns) *ts = ts_of(ns_of(ts) + shift_ns);
    }
    return r;
}

/* Who is asking?  OpenSSL reads the clock for its random generator (as salt with
 * clock_gettime(), to renew its seed with time()), which no program can notice,
 * and to judge certificates (time(), gettimeofday()), which matters.  The copy
 * of OpenSSL inside the "cryptography" package only does the latter for
 * pyOpenSSL: its readings are counted apart and the scanner decides.  The
 * "regex" package measures its own timeouts; readline and ncurses stamp what
 * they remember. */
enum { ANYONE, OPENSSL, CRYPTOGRAPHY, HARMLESS };

static int asker(void *from) {
    static struct { _Atomic(void *) from; atomic_int who; } known[64];
    unsigned i = ((unsigned long)from >> 2) % 64;
    if (atomic_load(&known[i].from) == from) return atomic_load(&known[i].who);
    Dl_info info;
    int who = ANYONE;
    if (dladdr(from, &info) && info.dli_fname) {
        if (strstr(info.dli_fname, "/cryptography/hazmat/")) who = CRYPTOGRAPHY;
        else if (strstr(info.dli_fname, "/libcrypto")) who = OPENSSL;
        else if (strstr(info.dli_fname, "/_regex.") || strstr(info.dli_fname, "/libreadline") ||
                 strstr(info.dli_fname, "/libtinfo") || strstr(info.dli_fname, "/libncurses")) who = HARMLESS;
    }
    atomic_store(&known[i].from, NULL);
    atomic_store(&known[i].who, who);
    atomic_store(&known[i].from, from);
    return who;
}

/* Does this call of time() come from the random generator of OpenSSL (or from
 * the start of libxml2, which draws a number as well)?  While
 * numbers are drawn on purpose, the places that ask are remembered.  Other
 * copies of OpenSSL are recognised if the functions they are entered by have a
 * visible name. */
static _Atomic(void *) places[16];
static atomic_int learning;
EXPORT void doomsdate_learn(int on) { atomic_store(&learning, on); }

static int for_random(void *from) {
    static __thread int busy;
    void *f[24];
    int found = 0;
    if (busy || !atomic_load(&counting)) return 0;
    for (int i = 0; i < 16; i++) {
        void *p = atomic_load(&places[i]);
        if (p == from) return 1;
        if (!p) {
            if (atomic_load(&learning)) {
                atomic_store(&places[i], from);
                return 1;
            }
            break;
        }
    }
    busy = 1;
    int n = backtrace(f, 24);
    Dl_info self = {0};
    dladdr(from, &self);
    for (int i = 0; i < n && !found; i++) {
        Dl_info info;
        if (dladdr(f[i], &info) && info.dli_sname)
            found = !strncmp(info.dli_sname, "EVP_RAND_", 9) || !strncmp(info.dli_sname, "RAND_", 5) ||
                    !strncmp(info.dli_sname, "ossl_prov_drbg_", 15) || strstr(info.dli_sname, "xmlInit") ||
                    /* Python looks for the offset of the local zone when its "time" module is made. */
                    (i < 6 && info.dli_fbase == self.dli_fbase && !strcmp(info.dli_sname, "PyModule_ExecDef"));
    }
    busy = 0;
    return found;
}

static int asked(void *from, struct timespec *ts, int counts) {
    int who = asker(from);
    if (who == CRYPTOGRAPHY) atomic_fetch_add_explicit(&apart_reads, 1, memory_order_relaxed);
    return shifted(CLOCK_REALTIME, ts, counts && (who == ANYONE || who == OPENSSL));
}

EXPORT int clock_gettime(clockid_t id, struct timespec *ts) {
    return shifted(id, ts, is_wall(id) && asker(__builtin_return_address(0)) == ANYONE);
}

EXPORT int gettimeofday(struct timeval *restrict tv, void *restrict tz) {
    struct timespec ts;
    if (tz) ((struct timezone *)tz)->tz_minuteswest = ((struct timezone *)tz)->tz_dsttime = 0;
    asked(__builtin_return_address(0), &ts, 1);
    tv->tv_sec = ts.tv_sec;
    tv->tv_usec = ts.tv_nsec / 1000;
    return 0;
}

EXPORT time_t time(time_t *out) {
    struct timespec ts;
    asked(__builtin_return_address(0), &ts, !for_random(__builtin_return_address(0)));
    if (out) *out = ts.tv_sec;
    return ts.tv_sec;
}

EXPORT int timespec_get(struct timespec *ts, int base) {
    if (base != TIME_UTC) return 0;
    return asked(__builtin_return_address(0), ts, 1) == 0 ? base : 0;
}

/* -- absolute deadlines expressed in shifted time ------------------------- */

static const struct timespec *deadline(const struct timespec *t, struct timespec *room) {
    setup();
    if (!t || !shift_ns) return t;
    long long d = ns_of(t), real = now_ns();
    /* Far from the real clock and near the shifted one: it was built from it. */
    long long to_real = d > real ? d - real : real - d;
    long long to_fake = d > real + shift_ns ? d - real - shift_ns : real + shift_ns - d;
    if (to_fake >= to_real) return t;
    *room = ts_of(d - shift_ns);
    return room;
}

EXPORT int clock_nanosleep(clockid_t id, int flags, const struct timespec *req, struct timespec *rem) {
    NEXT(clock_nanosleep);
    struct timespec room;
    if ((flags & TIMER_ABSTIME) && is_wall(id)) req = deadline(req, &room);
    return next(id, flags, req, rem);
}

EXPORT int sem_timedwait(sem_t *restrict s, const struct timespec *restrict t) {
    NEXT(sem_timedwait);
    struct timespec room;
    return next(s, deadline(t, &room));
}

EXPORT int pthread_mutex_timedlock(pthread_mutex_t *restrict m, const struct timespec *restrict t) {
    NEXT(pthread_mutex_timedlock);
    struct timespec room;
    return next(m, deadline(t, &room));
}

EXPORT int pthread_cond_timedwait(pthread_cond_t *restrict c, pthread_mutex_t *restrict m,
                                  const struct timespec *restrict t) {
    static int (*next)(pthread_cond_t *, pthread_mutex_t *, const struct timespec *);
    struct timespec room;
    if (!next) {
#if defined(__GLIBC__) && defined(__x86_64__)
        next = (__typeof__(next))dlvsym(RTLD_NEXT, "pthread_cond_timedwait", "GLIBC_2.3.2");
#endif
        if (!next) next = (__typeof__(next))dlsym(RTLD_NEXT, "pthread_cond_timedwait");
    }
    /* pthread_cond_timedwait can use CLOCK_MONOTONIC. In a past replay,
     * a monotonic timestamp also looks closer to the shifted wall clock
     * than the real one. Keep deadlines closest to the monotonic clock. */
    if (t && shift_ns < 0 && real_gettime(CLOCK_MONOTONIC, &room) == 0) {
        long long d = ns_of(t);
        if (llabs(d - ns_of(&room)) < llabs(d - (now_ns() + shift_ns)))
            return next(c, m, t);
    }
    return next(c, m, deadline(t, &room));
}

/* -- timestamps of files written during the scan -------------------------- */

static void age(struct timespec *t) {
    setup();
    if (!shift_ns || !start_ns) return;
    long long v = ns_of(t);
    if (v >= start_ns && v <= now_ns() + NS) *t = ts_of(v + shift_ns);
}

#define AGE(st) do { age(&(st)->st_mtim); age(&(st)->st_atim); age(&(st)->st_ctim); } while (0)

#define STAT2(name, type, first) \
    EXPORT int name(first, struct type *restrict st) { \
        static int (*next)(first, struct type *); \
        if (!next) next = (__typeof__(next))dlsym(RTLD_NEXT, #name); \
        if (!next) { errno = ENOSYS; return -1; } \
        int r = next(where, st); \
        if (r == 0) AGE(st); \
        return r; \
    }
STAT2(stat, stat, const char *restrict where)
STAT2(lstat, stat, const char *restrict where)
STAT2(fstat, stat, int where)
#ifdef __GLIBC__
STAT2(stat64, stat64, const char *restrict where)
STAT2(lstat64, stat64, const char *restrict where)
STAT2(fstat64, stat64, int where)
#endif

#define STATAT(name, type) \
    EXPORT int name(int d, const char *restrict p, struct type *restrict st, int flags) { \
        static int (*next)(int, const char *, struct type *, int); \
        if (!next) next = (__typeof__(next))dlsym(RTLD_NEXT, #name); \
        if (!next) { errno = ENOSYS; return -1; } \
        int r = next(d, p, st, flags); \
        if (r == 0) AGE(st); \
        return r; \
    }
STATAT(fstatat, stat)

#ifdef __GLIBC__  /* entry points of programs built against glibc < 2.33 */
STATAT(fstatat64, stat64)

#define XSTAT(name, type, first) \
    EXPORT int name(int v, first, struct type *st) { \
        static int (*next)(int, first, struct type *); \
        if (!next) next = (__typeof__(next))dlsym(RTLD_NEXT, #name); \
        if (!next) { errno = ENOSYS; return -1; } \
        int r = next(v, where, st); \
        if (r == 0) AGE(st); \
        return r; \
    }
XSTAT(__xstat, stat, const char *where)
XSTAT(__xstat64, stat64, const char *where)
XSTAT(__lxstat, stat, const char *where)
XSTAT(__lxstat64, stat64, const char *where)
XSTAT(__fxstat, stat, int where)
XSTAT(__fxstat64, stat64, int where)

#define XSTATAT(name, type) \
    EXPORT int name(int v, int d, const char *p, struct type *st, int flags) { \
        static int (*next)(int, int, const char *, struct type *, int); \
        if (!next) next = (__typeof__(next))dlsym(RTLD_NEXT, #name); \
        if (!next) { errno = ENOSYS; return -1; } \
        int r = next(v, d, p, st, flags); \
        if (r == 0) AGE(st); \
        return r; \
    }
XSTATAT(__fxstatat, stat)
XSTATAT(__fxstatat64, stat64)
#endif

#ifdef STATX_MTIME
static void agex(struct statx_timestamp *t) {
    struct timespec v = {t->tv_sec, t->tv_nsec};
    age(&v);
    t->tv_sec = v.tv_sec;
    t->tv_nsec = (unsigned)v.tv_nsec;
}
EXPORT int statx(int d, const char *restrict p, int flags, unsigned mask, struct statx *restrict st) {
    NEXT(statx);
    int r = next(d, p, flags, mask, st);
    if (r == 0) { agex(&st->stx_mtime); agex(&st->stx_atime); agex(&st->stx_ctime); agex(&st->stx_btime); }
    return r;
}
#endif
