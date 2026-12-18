// Frame counters inside a game's Lua scripts, at any frame rate (Pokémon Legends: Arceus: the player script, bin/haxe/release/field/field_player_script.blua).
// The script counts 30 fps frames in fields it moves by 1 once an update (climbing buffers, talk waits, idle looks, state timers): at 60 fps they ran out in half the time. A patched copy
// of the script (the profile's RomFS overlay, made by dm/games/01001F5010DFA000/patch_player_script.py) moves them by a per-function constant instead: the float 1.0000000000000002
// (bits 0x3ff0000000000001), which this file finds in the loaded script and keeps at the frame step in 30 fps frames (state page +0x2c × 30, rounded to quarters: 0.5 at 60 fps,
// 1 at 30). The constants are Lua 5.3 TValues: the 8-byte value, then the type tag 3 (LUA_TNUMFLT) at +8.
// The game loads the script into several Lua states (8 on the Odin 3, 2026-11-16: 144 constants for 18 functions) and may load it again later. Reading all of guest
// memory costs seconds of a core (through /proc/self/mem, so an unmapped page reads as an error, not a fault): the first form looked every 5 to 15 s and its thread sat at
// 98 % of a core for the whole game (found in a power profile the same day). Now a look is asked for by the file system: each time the game looks the script up in the
// RomFS (hle_fs.c path resolution → dm_overlay_hit) the thread looks 2 s, 8 s and 20 s after the last such lookup, and besides that once every 3 minutes, pausing
// 1 ms a 4 MB chunk read. A constant found once holds the step afterwards, so a later look only finds new copies. Each known constant keeps the 16 bytes in front of it (the
// function's previous constant, which stays as loaded); every 5 s the known ones are checked (144 small reads), one whose bytes changed was freed with its state and is
// dropped, and nothing is written where they differ. Until they are found, or with DM_LUA_STEP=0, the script rounds the sentinel to exactly 1 an update before using it.
#include "hle.h"
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/mman.h>
#include <unistd.h>

#define SENTINEL 0x3ff0000000000001ull
enum { MAXK = 2048 };
typedef struct { uint64_t at; uint8_t pre[16]; } konst_t;
static konst_t g_k[MAXK]; static int g_nk; static _Atomic int g_gen; static int g_fd = -1;
static _Atomic uint64_t g_want;   // the bits the constants hold (a double); 0 until the first present
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;
static _Atomic uint64_t g_hit_ms;   // when the game last resolved a script path in RomFS or an overlay (0: never)
static uint64_t now_ms(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000; }
void dm_overlay_hit(const char *rest) { size_t n = strlen(rest); if (n > 5 && !strcmp(rest + n - 5, ".blua")) atomic_store(&g_hit_ms, now_ms()); }

int dm_guest_spans(uint8_t **a, size_t *n, int max);   // hle_svc.c

// The constant at k still is ours: its 16 bytes in front as found, the tag a float, the value the sentinel or a step this file wrote
static int intact(const konst_t *k) {
    uint8_t b[28]; if (pread(g_fd, b, 28, (off_t)(k->at - 16)) != 28 || memcmp(b, k->pre, 16)) return 0;
    uint64_t v; int32_t tt; memcpy(&v, b + 16, 8); memcpy(&tt, b + 24, 4); double d; memcpy(&d, &v, 8);
    return tt == 3 && (v == SENTINEL || (d >= 0.25 && d <= 4.0 && (int)(d * 4) == d * 4));
}

static void put(const konst_t *k, uint64_t bits) { if (intact(k)) pwrite(g_fd, &bits, 8, (off_t)k->at); }

// Drops the known constants that are gone (cheap: one small read each)
static int check_known(void) {
    int dropped = 0;
    pthread_mutex_lock(&g_mu);
    int w = 0; for (int i = 0; i < g_nk; i++) if (intact(&g_k[i])) g_k[w++] = g_k[i]; else dropped++;
    g_nk = w;
    pthread_mutex_unlock(&g_mu);
    if (dropped) LOG("[lua] script frame-step constants: %d gone (their Lua state was freed), %d held", dropped, g_nk);
    return dropped;
}
// Looks through guest memory for new constants and gives them the current step
static void scan(void) {
    uint8_t *sa[4]; size_t sn[4]; int ns = dm_guest_spans(sa, sn, 4), added = 0; uint64_t t0 = now_ms(), bytes = 0;
    enum { CH = 1 << 22 }; static uint8_t *buf; if (!buf) buf = malloc(CH + 16); if (!buf) return;
    check_known();
    for (int s = 0; s < ns; s++) for (size_t o = 0; o < sn[s]; o += CH) {
        size_t back = o ? 16 : 0, len = (sn[s] - o < CH ? sn[s] - o : CH) + back; uint64_t base = (uint64_t)(uintptr_t)(sa[s] + o) - back;   // 16 bytes back: a constant's bytes in front
        // Most of the span is the block's reserve, never touched: it reads as zeros, 33 GB of them on the Odin 3 (18 s a look). Only chunks with a page in memory are read
        { static unsigned char vec[(CH >> 12) + 1]; uintptr_t pa = (uintptr_t)(sa[s] + o) & ~(uintptr_t)4095; size_t pl = (sn[s] - o < CH ? sn[s] - o : CH) + ((uintptr_t)(sa[s] + o) - pa);
          if (!mincore((void *)pa, pl, vec)) { size_t np = (pl + 4095) >> 12, any = 0; for (size_t q = 0; q < np && !any; q++) any = vec[q] & 1; if (!any) continue; } }
        if (pread(g_fd, buf, len, (off_t)base) != (ssize_t)len) continue;
        bytes += len; usleep(1000);
        for (size_t k = 16; k + 12 <= len; k += 8) {
            uint64_t v; memcpy(&v, buf + k, 8); if (v != SENTINEL) continue;
            int32_t tt; memcpy(&tt, buf + k + 8, 4); if (tt != 3) continue;
            konst_t c = { base + k, {0} }; memcpy(c.pre, buf + k - 16, 16);
            pthread_mutex_lock(&g_mu);
            if (g_nk < MAXK) { g_k[g_nk++] = c; added++; uint64_t want = atomic_load(&g_want); if (want) put(&c, want); }
            pthread_mutex_unlock(&g_mu);
        }
    }
    if (added) { atomic_fetch_add(&g_gen, 1);
        LOG("[lua] script frame-step constants: %d new, %d held at the frame step (the patched player script; looked through %llu MB in %llu ms)", added, g_nk,
            (unsigned long long)(bytes >> 20), (unsigned long long)(now_ms() - t0)); }
}

static void *watch(void *u) {
    (void)u; uint64_t done_for = 0, last_scan = 0; int looks = 0; static const int AFTER[3] = {2000, 8000, 20000};
    for (unsigned t = 0;; t++) {
        sleep(1);
        uint64_t hit = atomic_load(&g_hit_ms), now = now_ms();
        if (hit != done_for) { done_for = hit; looks = 0; }                       // a new lookup: its three looks start over
        if (hit && looks < 3 && now - hit >= (uint64_t)AFTER[looks]) { looks++; scan(); last_scan = now_ms(); continue; }
        if (hit && now - last_scan >= 180000) { scan(); last_scan = now_ms(); continue; }
        if (t % 5 == 4) check_known();
    }
    return NULL;
}

void dm_luastep_tick(void) {
    static int on = -1; static uint64_t last;
    if (on < 0) { const char *e = getenv("DM_LUA_STEP"); on = !(e && !strcmp(e, "0")) && dm_fps_state;
        if (on && (g_fd = open("/proc/self/mem", O_RDWR | O_CLOEXEC)) < 0) on = 0;
        if (on) { pthread_t t; if (pthread_create(&t, NULL, watch, NULL)) on = 0; else pthread_detach(t); } }
    if (!on) return;
    float st; memcpy(&st, dm_fps_state + 0x2c, 4);
    double v = st > 0 ? (double)(int)(st * 120.0f + 0.5f) / 4.0 : 1.0; if (v < 0.25) v = 0.25; if (v > 4.0) v = 4.0;
    uint64_t bits; memcpy(&bits, &v, 8); atomic_store(&g_want, bits);
    if (bits == last) return;   // new constants get the step from the scan itself
    if (pthread_mutex_trylock(&g_mu)) return;   // a scan holds the list: next present
    for (int i = 0; i < g_nk; i++) put(&g_k[i], bits);
    pthread_mutex_unlock(&g_mu);
    last = bits;
}
