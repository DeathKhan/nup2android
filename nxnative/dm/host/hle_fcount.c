// Frame counters of a game that counts 30 fps frames, at 60 fps (Pokémon Legends: Arceus: patches.py "frame counters").
// The game steps most of its time by the frame period the host hands it, but it also counts frames: a member incremented by one every update, compared with a number of
// frames. At 60 fps such a counter runs out in half the time. The profile's stubs at those increments (one slot each in the state page's last three pages: +0x1000 + 2 x slot,
// a byte of hits and a byte of mode) let the host
//   - find the ones that run: DM_FCOUNT_AUDIT=1 logs, every 300 presents, the slots whose increment ran in nearly every one of them since the last line (those that started
//     and those that stopped; a slot is the row of the profile's frame_counters.tsv), and
//   - convert them: a slot whose mode byte is 1 adds the tick at the state page +0x214 instead of 1. The host sets the tick once per 1/30 s of the frame step's steps
//     (every present at 30 fps, every second one at 60), so the counter counts 30 fps frames again whatever the rate, and passes every whole value once.
//     DM_FCOUNT_ON=<file> names the slots to convert (numbers and a-b ranges separated by spaces, commas or line ends; # comments); the file is read again when it changes.
// Without stubs the bytes are never touched and the tick is unused.
#include "hle.h"
#include "sprint_mode.h"
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

// Runtime preference only; game-specific hooks consume these words. No profile
// opt-in means no writes, so this never remaps input behind another game's back.
static _Atomic int g_sprint_choice = -1;
int dm_sprint_choice(void) {
    int base = dm_sprint_parse(getenv("DM_SPRINT_MODE"), getenv("DM_SPRINT_BUTTON"));
    if (base < 0) return -1;
    int chosen = atomic_load(&g_sprint_choice);
    return chosen >= 0 ? chosen : base;
}
void dm_sprint_set(int choice) {
    if (choice >= 0 && choice <= 4 && dm_sprint_choice() >= 0) atomic_store(&g_sprint_choice, choice);
}

enum { SLOTS = 0x3000 / 2, SLOT0 = 0x1000, TICK = 0x214, WINDOW = 300 };

static void modes_load(const char *path) {
    static time_t seen_s; static long seen_n; static int had;
    struct stat st; int have = !stat(path, &st);
    if (have == had && (!have || (st.st_mtime == seen_s && st.st_size == seen_n))) return;
    had = have; if (have) { seen_s = st.st_mtime; seen_n = st.st_size; }
    for (int i = 0; i < SLOTS; i++) dm_fps_state[SLOT0 + 2 * i + 1] = 0;
    int n = 0; FILE *f = have ? fopen(path, "r") : NULL; char line[4096];
    while (f && fgets(line, sizeof line, f)) {
        char *h = strchr(line, '#'); if (h) *h = 0;
        for (char *t = strtok(line, " ,\t\r\n"); t; t = strtok(NULL, " ,\t\r\n")) {
            int a, b; int k = sscanf(t, "%d-%d", &a, &b); if (k < 1) continue; if (k < 2) b = a;
            for (int i = a; i <= b && i < SLOTS; i++) if (i >= 0) { dm_fps_state[SLOT0 + 2 * i + 1] = 1; n++; }
        }
    }
    if (f) fclose(f);
    LOG("[fcount] %d frame counters count 30 fps frames (%s%s)", n, path, have ? "" : ": no such file");
}

void dm_fcount_tick(void) {
    static int init, audit; static const char *on; static float sum; static unsigned n; static uint16_t ran[SLOTS]; static uint8_t live[SLOTS];
    if (!dm_fps_state) return;
    int sprint = dm_sprint_choice();
    if (sprint >= 0) {
        __atomic_store_n((uint32_t *)(dm_fps_state + 0x250), dm_sprint_mode(sprint), __ATOMIC_RELAXED);
        __atomic_store_n((uint32_t *)(dm_fps_state + 0x254), dm_sprint_button(sprint), __ATOMIC_RELAXED);
    }
    if (!init) { init = 1; const char *e = getenv("DM_FCOUNT_AUDIT"); audit = e && atoi(e); on = getenv("DM_FCOUNT_ON"); if (on && !*on) on = NULL;
        if (audit) LOG("[fcount] audit: the frame counter slots that run every present are logged every %d presents (DM_FCOUNT_AUDIT)", WINDOW); }
    // The tick of the update that follows this present
    float step; memcpy(&step, dm_fps_state + 0x2c, 4); uint32_t tick = 1;
    if (step > 0) { sum += step; if (sum >= 1.0f / 32) { sum -= 1.0f / 30; if (sum > 1.0f / 30) sum = 0; } else tick = 0; }
    __atomic_store_n((uint32_t *)(dm_fps_state + TICK), tick, __ATOMIC_RELAXED);
    // The step in 30 fps frames, rounded to quarters (0.5 at 60 fps, 1 at 30; 1 with no step), and 30 over it, for the profile's timing fixes (+0x218, +0x21c)
    float k = step > 0 ? (float)(int)(step * 120.0f + 0.5f) / 4.0f : 1.0f; if (k < 0.25f) k = 0.25f; if (k > 4.0f) k = 4.0f; float per30 = 30.0f / k;
    memcpy(dm_fps_state + 0x218, &k, 4); memcpy(dm_fps_state + 0x21c, &per30, 4);
    n++;
    if (on && n % 120 == 1) modes_load(on);
    if (!audit) return;
    uint8_t *s = dm_fps_state + SLOT0;
    for (int i = 0; i < SLOTS; i++) if (s[2 * i]) { s[2 * i] = 0; ran[i]++; }
    if (n % WINDOW) return;
    char add[1800], del[1800]; int na = 0, nd = 0, la = 0, ld = 0, nlive = 0;
    for (int i = 0; i < SLOTS; i++) {
        int is = ran[i] >= WINDOW * 9 / 10; ran[i] = 0; nlive += is;
        if (is && !live[i]) { na++; if (la < (int)sizeof add - 8) la += snprintf(add + la, sizeof add - la, " %d", i); }
        if (!is && live[i]) { nd++; if (ld < (int)sizeof del - 8) ld += snprintf(del + ld, sizeof del - ld, " %d", i); }
        live[i] = (uint8_t)is;
    }
    if (na || nd) LOG("[fcount] present %u: %d counters run every update; started (%d):%s; stopped (%d):%s", n, nlive, na, na ? add : " -", nd, nd ? del : " -");
}
