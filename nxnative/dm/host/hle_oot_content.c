// SPDX-License-Identifier: GPL-3.0-or-later
// The Legend of Zelda: Ocarina of Time (Switch 2), main v131072 (build ID e0f3ccfaf50065ae4ea01eb5aeb13b1a): optional content levers, all off by default (the game as it made it):
//   draw distance    the main camera's far plane capped (OBS_OOT_FAR; ported from Banana Native dm/host/android/oot_wide.c far_fix, GPL-3.0-or-later, whose camera sites come
//                    from Hookshot nx2/oot_wide.py (NotRexed, GPL-3.0), NX2navi patches-v111.txt (Ivan0xFF, MIT) and Jbuck7's GameBanana mod 737495)
//   shadow range     the dynamic depth shadow's last cascade split capped (OBS_OOT_SHADOW; ported from Banana Native dm/host/android/oot_shadow.c, MIT)
//   foliage distance the foliage system's LodSetting distances scaled (OBS_OOT_FOLIAGE; ported from Banana Native dm/host/android/oot_foliage.c, MIT)
// The gates are the profile's patches.py OBS rows (fixed addresses of this build, every original word checked by the rewriter). The values are atomics: the pause menu's
// Visuals tab (front_android.c) and the renderer's per-submission env read (gfx_vk_exec.c x_read: DM_OOT_DRAW_DISTANCE, DM_OOT_SHADOW_RANGE, DM_OOT_FOLIAGE_DISTANCE, taken
// only when the env value changes, so a menu choice is not undone) set them; the gates, on game threads, never call getenv (setenv on another thread could move environ under it).
// 0 (draw distance, shadow range) or 100 (foliage percent) leaves the game's own values; every lever reads the game's value each frame and gives it back when switched off.
#include "hle.h"
#include "dm.h"
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define OOT_MAIN_BUILD "e0f3ccfaf50065ae4ea01eb5aeb13b1a"
static _Atomic int g_far_m, g_shadow_m, g_foliage_pct = 100;   // draw distance (game units, about metres; 0 = the game's), shadow range (0 = the game's), foliage percent (100 = the game's)
static _Atomic int g_build_ok = -1;                           // -1 not checked yet, 0 another main build (every gate does nothing), 1 main v131072

void dm_oot_content_set(int far_m, int shadow_m, int foliage_pct) {
    if (far_m >= 0) atomic_store(&g_far_m, far_m >= 10 && far_m <= 20000 ? far_m : 0);
    if (shadow_m >= 0) atomic_store(&g_shadow_m, shadow_m >= 10 && shadow_m <= 20000 ? shadow_m : 0);
    if (foliage_pct >= 0) atomic_store(&g_foliage_pct, foliage_pct >= 25 && foliage_pct <= 200 ? foliage_pct : 100);
    LOG("oot content: draw distance %d, shadow range %d, foliage %d %%", atomic_load(&g_far_m), atomic_load(&g_shadow_m), atomic_load(&g_foliage_pct));
}
int dm_oot_content_build(void) {   // 1 on the build the gates were written for (the menu shows the rows; another build or game: "Not for this game")
    int ok = atomic_load(&g_build_ok);
    if (ok < 0) { ok = !strcmp(dm_main_build(), OOT_MAIN_BUILD); atomic_store(&g_build_ok, ok); }
    return ok;
}
static float rdf(uint64_t a) { float f; memcpy(&f, (void *)(uintptr_t)a, 4); return f; }
static void wrf(uint64_t a, float f) { memcpy((void *)(uintptr_t)a, &f, 4); }

// ---- draw distance (Banana oot_wide.c far_fix) ----
// The main camera's sead::PerspectiveProjection keeps its near plane at +0x98 and far plane at +0x9c (the matrix update at main+0x3485cc0 builds m22 / m23 from them; culling reads
// them too); half-angle tangent +0xac, aspect +0xb0. The game's far plane is 25000 in play. The cap sets far = near + distance on a 16:9 perspective projection; what lies beyond is
// clipped and the game's own frustum culling drops it. A table of the far planes written tells ours from the game's, so a projection is not capped twice and a larger distance (or
// none) gives the game's own plane back once the game writes it again (the camera update rewrites it each frame).
enum { P_NEAR = 0x98, P_FAR = 0x9c, P_TAN = 0xac, P_ASPECT = 0xb0, FAR_NSEEN = 256 };
typedef struct { _Atomic uint64_t proj; _Atomic uint32_t val; } far_seen_t;
static far_seen_t g_far_seen[FAR_NSEEN];
static _Atomic unsigned g_far_logged;
static uint32_t fbits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
static unsigned far_slot(uint64_t p) { return (unsigned)((p >> 4) ^ (p >> 12)) % FAR_NSEEN; }
static void far_fix(uint64_t proj) {
    if (!proj || (proj & 3)) return;
    if (!(fabs(rdf(proj + P_ASPECT) - 16.0 / 9.0) < 0.01)) return;   // the 3D cameras' 16:9 projections only (shadow and light projections have other shapes)
    float tn = rdf(proj + P_TAN);
    if (!(tn > 0.01f && tn < 20.0f)) return;                          // not a perspective lens the game made
    float nr = rdf(proj + P_NEAR), fr = rdf(proj + P_FAR);
    if (!(nr >= 0.0f && nr < fr && fr < 1e8f)) return;               // no planes the game made
    far_seen_t *s = &g_far_seen[far_slot(proj)];
    if (atomic_load_explicit(&s->proj, memory_order_relaxed) == proj && atomic_load_explicit(&s->val, memory_order_relaxed) == fbits(fr)) return;   // ours: not capped twice
    int d = atomic_load_explicit(&g_far_m, memory_order_relaxed);
    unsigned k = atomic_load_explicit(&g_far_logged, memory_order_relaxed);
    if (k < 8 && atomic_compare_exchange_strong_explicit(&g_far_logged, &k, k + 1, memory_order_relaxed, memory_order_relaxed))
        LOG("oot far: projection near %.3f far %.1f (draw distance %d)", nr, fr, d);
    if (!d || fr <= nr + d) return;
    float nf = nr + (float)d;
    wrf(proj + P_FAR, nf);
    atomic_store_explicit(&s->val, fbits(nf), memory_order_relaxed);
    atomic_store_explicit(&s->proj, proj, memory_order_relaxed);
}
static void oot_far_gate(uint64_t *r, int param) {
    if (param < 0 || (param & 31) > 28 || dm_oot_content_build() != 1) return;
    far_fix(r[param & 31]);
}

// ---- shadow range (Banana oot_shadow.c) ----
// agl's DepthShadow keeps its cascade count at +0x250 and a pointer to its n + 1 split distances at +0x330 (view distance). The view update copies them from the scene config each
// frame (near 2, 32, 64, far 3000) and calls the cascade fit (main+0x712f40); the gate is the fit's first load (main+0x712f60, x0 the depth shadow). The last split is capped at the
// range; an inner split that would no longer fit below it is pulled down to its share. A table keeps the game's own values where the game does not copy the splits each frame.
enum { DS_NUM = 0x250, DS_SPLITS = 0x330, DS_MAXNUM = 0x388, SH_MAX = 4, SH_NSEEN = 16 };
typedef struct { uint64_t ds; int n; float orig[SH_MAX + 1], wrote[SH_MAX + 1]; } sh_seen_t;
static sh_seen_t g_sh_seen[SH_NSEEN];
static pthread_mutex_t g_sh_lock = PTHREAD_MUTEX_INITIALIZER;
static float g_sh_logged_range = -1, g_sh_logged_last = -1;
static unsigned g_sh_nlogged;
static void shadow_splits(const float *src, int n, double range, float *out) {
    memcpy(out, src, (size_t)(n + 1) * sizeof *out);
    if (!range || src[n] <= range || range <= src[0]) return;
    out[n] = (float)range;
    for (int i = 1; i < n; i++) { float share = (float)(src[0] + (range - src[0]) * i / n); if (out[i] > share) out[i] = share; }
}
static int same_splits(const float *a, const float *b, int n) { return !memcmp(a, b, (size_t)(n + 1) * sizeof *a); }
static void shadow_fit(uint64_t ds) {
    if (!ds || (ds & 7)) return;
    int n = 0, max = 0; uint64_t sp = 0;
    memcpy(&n, (void *)(uintptr_t)(ds + DS_NUM), 4); memcpy(&max, (void *)(uintptr_t)(ds + DS_MAXNUM), 4); memcpy(&sp, (void *)(uintptr_t)(ds + DS_SPLITS), 8);
    if (n < 1) n = 1;
    if (max < n) n = max;
    if (n < 1 || n > SH_MAX || !sp || (sp & 3)) return;
    float cur[SH_MAX + 1] = {0};
    for (int i = 0; i <= n; i++) {
        cur[i] = rdf(sp + 4 * (uint64_t)i);
        if (!isfinite(cur[i]) || cur[i] < 0 || cur[i] > 1e6f || (i && !(cur[i] > cur[i - 1]))) return;
    }
    double range = atomic_load_explicit(&g_shadow_m, memory_order_relaxed);
    pthread_mutex_lock(&g_sh_lock);
    sh_seen_t *s = NULL, *slot = NULL;
    for (int k = 0; k < SH_NSEEN; k++) { if (g_sh_seen[k].ds == ds) s = &g_sh_seen[k]; else if (!g_sh_seen[k].ds && !slot) slot = &g_sh_seen[k]; }
    const float *src = s && s->n == n && same_splits(cur, s->wrote, n) ? s->orig : cur;   // still our values: the game's own are the ones kept
    float out[SH_MAX + 1] = {0};
    shadow_splits(src, n, range, out);
    if (g_sh_nlogged < 32 && ((float)range != g_sh_logged_range || src[n] != g_sh_logged_last)) {
        g_sh_nlogged++; g_sh_logged_range = (float)range; g_sh_logged_last = src[n];
        char a[96] = "", b[96] = "";
        for (int i = 0, la = 0, lb = 0; i <= n; i++) { la += snprintf(a + la, sizeof a - la, " %.1f", src[i]); lb += snprintf(b + lb, sizeof b - lb, " %.1f", out[i]); }
        LOG("oot shadow: %d cascades, the game's splits%s -> %s (shadow range %.0f)", n, a, same_splits(out, src, n) ? "kept" : b + 1, range);
    }
    if (!same_splits(out, cur, n)) for (int i = 0; i <= n; i++) wrf(sp + 4 * (uint64_t)i, out[i]);
    if (same_splits(out, src, n)) { if (s) s->ds = 0; }
    else {
        if (!s) s = slot ? slot : &g_sh_seen[(ds >> 4) % SH_NSEEN];
        s->ds = ds; s->n = n; memmove(s->orig, src, sizeof s->orig); memcpy(s->wrote, out, sizeof s->wrote);
    }
    pthread_mutex_unlock(&g_sh_lock);
}
static void oot_shadow_gate(uint64_t *r, int param) {
    if (param < 0 || (param & 31) > 28 || dm_oot_content_build() != 1) return;
    shadow_fit(r[param & 31]);
}

// ---- foliage distance (Banana oot_foliage.c) ----
// The foliage system's per-frame, per-view update (main+0x567c80) loads each LodSetting distance with `ldr sN, [x19, #field]`; the gate on each load points x19 at a thread-local copy
// holding value * percent / 100 (x19 is not read again before it is written on any path after these loads), so the game's objects are never written.
enum { F_LOWTREE = 0x38, F_END = 0x50 };
static _Thread_local _Alignas(16) float t_lod[F_END / 4];
static _Atomic unsigned g_fol_logged; static _Atomic int g_fol_logged_pct;
static void oot_foliage_gate(uint64_t *r, int param) {
    int f = param;
    if (f < F_LOWTREE || f >= F_END || (f & 3)) return;
    int pct = atomic_load_explicit(&g_foliage_pct, memory_order_relaxed);
    if (pct == 100 || dm_oot_content_build() != 1) return;
    uint64_t obj = r[19];
    if (!obj || (obj & 3)) return;
    float v; memcpy(&v, (void *)(uintptr_t)(obj + (unsigned)f), 4);
    if (!(v > 0.0f && v < 100000.0f)) return;
    float nv = v * (float)pct / 100.0f;
    t_lod[f / 4] = nv;
    r[19] = (uint64_t)(uintptr_t)t_lod;
    if (atomic_exchange_explicit(&g_fol_logged_pct, pct, memory_order_relaxed) != pct) atomic_store_explicit(&g_fol_logged, 0, memory_order_relaxed);
    unsigned bit = 1u << (f / 4 - F_LOWTREE / 4);
    if (!(atomic_fetch_or_explicit(&g_fol_logged, bit, memory_order_relaxed) & bit)) LOG("oot foliage: field +%#x %.1f -> %.1f (%d %%)", f, v, nv, pct);
}

__attribute__((constructor)) static void oot_content_attach(void) {
    gate_obs_set(OBS_OOT_FAR, oot_far_gate);
    gate_obs_set(OBS_OOT_SHADOW, oot_shadow_gate);
    gate_obs_set(OBS_OOT_FOLIAGE, oot_foliage_gate);
}
