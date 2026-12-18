// Hold + to skip (Pokémon Legends: Arceus Definitive Edition: cutscene_patches.py "hold Plus to skip"). The event runner asks whether Plus was just pressed on every
// update of a skippable event (an event whose metadata allows skipping, not already skipping, no choice or decision menu open). With the profile's stub that query
// no longer reads the pad: it counts itself at the state page +0x300 and writes the stub's mark (+0x304, "PIKS") on every call, and it answers yes only once the host
// has set +0x308, which the stub takes back atomically (one skip per yes). The host acknowledges with the same mark at +0x30c; until it has (an older host) the stub
// asks the pad as before.
// Here, on every present: the query counted within the last quarter second means a skip can be asked for now, and the port draws "+ Hold to skip" in the bottom right
// corner (gfx_vk_present.c ov_skip) with a ring that fills while + is held. Held for a second while the prompt is up, the host sets +0x308; letting go before that empties
// the ring, and a hold that already skipped must be let go before the next one counts. A tap never skips. + keeps its own meaning everywhere else: only this query changed.
// A yes the game never collected (the event ended first) is taken back when the prompt goes.
#include "hle.h"
#include "dm_input.h"
#include <stdatomic.h>

enum { ST_POLLS = 0x300, ST_MARK = 0x304, ST_YES = 0x308, ST_ACK = 0x30c };
#define HOLDSKIP_MARK 0x534b4950u   // "PIKS"
#define HOLDSKIP_HOLD_NS 1000000000ull   // the hold that skips
#define HOLDSKIP_SEEN_NS 250000000ull    // the prompt stays this long after the game's last query

uint64_t dm_input_held(void);   // hle_hid.c
static _Atomic int g_progress = -1;   // -1: no prompt, else the ring's fill in thousandths
int dm_holdskip_progress(void) { return atomic_load_explicit(&g_progress, memory_order_relaxed); }

void dm_holdskip_tick(void) {
    if (!dm_fps_state) return;
    uint32_t *st = (uint32_t *)(dm_fps_state + ST_POLLS);
    if (__atomic_load_n(&st[1], __ATOMIC_ACQUIRE) != HOLDSKIP_MARK) return;   // no stub (another game, or the stock skip)
    static int logged; static uint32_t last; static uint64_t seen, t0; static int done;
    if (!logged) { logged = 1; LOG("[skip] hold + to skip: the event skip waits for + held %.1f s (cutscene_patches.py)", HOLDSKIP_HOLD_NS / 1e9); }
    __atomic_store_n(&st[3], HOLDSKIP_MARK, __ATOMIC_RELEASE);
    uint64_t now = now_ns(); uint32_t polls = __atomic_load_n(&st[0], __ATOMIC_RELAXED);
    if (polls != last) { last = polls; seen = now; }
    int live = seen && now - seen < HOLDSKIP_SEEN_NS, held = (dm_input_held() & DM_BTN_PLUS) != 0;
    if (!held) { t0 = 0; done = 0; }
    else if (live && !t0 && !done) t0 = now;
    if (!live) {
        t0 = 0;
        if (__atomic_exchange_n(&st[2], 0, __ATOMIC_ACQ_REL)) LOG("[skip] the event ended before it took the skip; taken back");
        atomic_store_explicit(&g_progress, -1, memory_order_relaxed);
        return;
    }
    int p = done ? 1000 : t0 ? (int)((now - t0) * 1000 / HOLDSKIP_HOLD_NS) : 0;
    if (p >= 1000 && !done) { done = 1; t0 = 0; __atomic_store_n(&st[2], 1, __ATOMIC_RELEASE); LOG("[skip] + held %.1f s: skip", HOLDSKIP_HOLD_NS / 1e9); }
    atomic_store_explicit(&g_progress, p > 1000 ? 1000 : p, memory_order_relaxed);
}
