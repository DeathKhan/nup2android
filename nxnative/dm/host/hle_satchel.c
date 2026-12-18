// Pokémon Legends: Arceus: the player's own lost satchel can be found again without the online service.
// On a Switch the items a player drops when they faint go to the Lost & Found server; another player picks the satchel up in their own game, and the server then marks the
// drop as returned, which lets its owner take the items back in the Lost & Found menu. A port has no server, so a drop stayed "dropped" for ever and the items were gone.
// Here the drop becomes a satchel in the game's own table of satchels to find, at the place the game recorded for it, and the field shows it like any other lost satchel.
// With the profile's satchel stubs (patches.py "own lost satchel"):
//   - right after the player faints the host asks the field to place the new satchel at once (state page +0x238: its item id; the trigger runs the field's spawner for it),
//     so it is there when the player wakes at camp; satchels already listed when an area loads are placed by the area's own setup
//   - picking it up puts the dropped items straight back in the bag and takes the drop back (the pickup stub); nothing goes through the Lost & Found menu
// Without them (an older main) it is placed from the area's next load, and once picked up the host marks the drop as returned so the Lost & Found menu hands the items back.
//
// The save's lost-and-found block (the frame step stub writes the block object's address to the state page +0x200 on every scene update, and the player status block's to
// +0x208). Offsets from the block object, 1.1.1:
//   +0x10 the object's own address, +0x18 its size (0x137a8)
//   +0x78 the player's drops: 20 records of 0xb08 bytes, a 0x78-byte header then 675 {u16 item, u16 count}
//   +0x10bf8 the satchels to find: 5 areas x 4 slots of 0x7c bytes, a u32 "in use" then the same 0x78-byte header
//   +0x115a8 the game's next satchels, in the same shape: when the game rotates its satchels (an area's load) each slot that has a next one takes it over unless it was picked
//     up, so a drop's copy goes only in a slot with no next satchel
// The header: +0 u32 (a drop: its time stamp; a satchel to find: its field item, 0x6e5 + slot), +4 u8 set for a satchel the game made up itself (nothing is sent to the
// server for those), +8 u32 state (a drop: 0 dropped, 1 request sent, 2 returned, 3 taken back or given up; a satchel to find: 0 in the field, 1 picked up, 2 returned),
// +0xc u32 the drop's id (the menu takes a drop back by id; offline drops have 0, so the host gives each one its own, and the copy carries it for the pickup stub),
// +0x10 the server's id string (0x30 bytes, compared when a satchel changes state), +0x41 u8 area (1..5), +0x44 float x, y, z, +0x50 u32 merit points, +0x54 u16 an item,
// +0x56 u16 the number of item kinds (0 = an unused drop record), +0x58 the owner's name (13 UTF-16 units), +0x72 / +0x73 two bytes of the owner's status block (+0x7d, +0x7f;
// the name is at its +0x88). The copy of a drop is found again by its id string, "own-satchel-<time stamp>" (the records shift when the player faints again; the stamp stays).
// DM_OWN_SATCHEL=0 turns it off. Checked every 32nd present; each step is a state the next check finds again, so a write the game overwrites (it copies a table, changes it
// and writes it back when a satchel changes state) is made again 32 presents later.
#include "hle.h"
#include <mach/mach.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { ST_BLOCK = 0x200, ST_STATUS = 0x208, ST_SPAWNER = 0x230, ST_SPAWN = 0x238, NEXT = 0x115a8, BLOCK_SIZE = 0x137a8, DROPS = 0x78, DROP_SIZE = 0xb08, DROP_N = 20, HDR = 0x78, FIND = 0x10bf8, FIND_SIZE = 0x7c, AREAS = 5, SLOTS = 4,
       ID_STR = 0x10, ID_LEN = 0x30 };
static const char TAG[] = "own-satchel-";

static int rd(uint64_t a, void *out, size_t n) { vm_size_t got = 0; return a >= 0x1000 && vm_read_overwrite(mach_task_self(), (vm_address_t)a, n, (vm_address_t)out, &got) == KERN_SUCCESS && got == n; }
static uint32_t g32(const uint8_t *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static void p32(uint8_t *p, uint32_t v) { memcpy(p, &v, 4); }
// A block object of the save: it holds its own address and its size
static uint8_t *block(uint64_t a, uint64_t least) { uint64_t h[4]; return a && rd(a, h, sizeof h) && h[2] == a && h[3] >= least ? (uint8_t *)a : NULL; }

// The drop's id, its own and unique among the drops (the game gives one to some drops; offline most have 0): from its time stamp, so it stays with the drop when the records shift
static uint32_t drop_id(uint8_t *blk, int i) {
    uint8_t *o = blk + DROPS + i * DROP_SIZE; uint32_t id = g32(o + 0xc); int dup = !id;
    for (int j = 0; j < DROP_N && !dup; j++) { const uint8_t *q = blk + DROPS + j * DROP_SIZE; uint16_t kj; memcpy(&kj, q + 0x56, 2); dup = j != i && kj && g32(q + 0xc) == id; }
    if (dup) { id = 0x4f000000u | (g32(o) & 0xffffffu); p32(o + 0xc, id); }
    return id;
}

// The record of the drop with this time stamp, -1 if none
static int drop_of(const uint8_t *blk, uint32_t stamp) {
    for (int i = 0; i < DROP_N; i++) { const uint8_t *o = blk + DROPS + i * DROP_SIZE; if ((o[0x56] | o[0x57]) && g32(o) == stamp) return i; }
    return -1;
}

void dm_satchel_tick(void) {
    static int on = -1, bad, seeded; static unsigned n; static uint32_t known[64], had[DROP_N]; static int nknown;
    if (!dm_fps_state || !on || ++n % 32) return;
    uint64_t ba, sa; memcpy(&ba, dm_fps_state + ST_BLOCK, 8); memcpy(&sa, dm_fps_state + ST_STATUS, 8);
    if (!ba || !sa) return;   // no stub in this build, or the save is not loaded yet
    if (on < 0) { const char *e = getenv("DM_OWN_SATCHEL"); on = !(e && !strcmp(e, "0")); LOG("own lost satchel: %s", on ? "on (the player's drops can be found in the field again)" : "off (DM_OWN_SATCHEL=0)"); if (!on) return; }
    uint8_t *blk = block(ba, BLOCK_SIZE), *st = block(sa, 0xa2);
    if (!blk || !st) { if (!bad++) LOG("[RED] own lost satchel: the save's blocks are not as expected (%#llx, %#llx); nothing changed", (unsigned long long)ba, (unsigned long long)sa); return; }
    uint8_t *find = blk + FIND, *next = blk + NEXT;
    // The drops there are when the save is first seen: their satchels are placed by an area's load. A drop made after that (a faint) is placed at once
    if (!seeded) { seeded = 1; for (int i = 0; i < DROP_N; i++) { const uint8_t *o = blk + DROPS + i * DROP_SIZE; if (o[0x56] | o[0x57]) if (nknown < 64) known[nknown++] = g32(o); } }
    // Copies whose drop is gone (taken back, given up, the record reused) leave the table: still in the field, or picked up (the pickup stub took the drop back)
    for (int k = 0; k < AREAS * SLOTS; k++) {
        uint8_t *f = find + k * FIND_SIZE, *h = f + 4; unsigned stamp; char end;
        if (!f[0] || h[4] != 1 || memcmp(h + ID_STR, TAG, sizeof TAG - 1) || sscanf((const char *)h + ID_STR + sizeof TAG - 1, "%8x%c", &stamp, &end) != 1) continue;
        int i = drop_of(blk, stamp);
        if (i >= 0 && g32(blk + DROPS + i * DROP_SIZE + 8) < 3) continue;
        if (g32(h + 8) <= 1) { __atomic_store_n(f, 0, __ATOMIC_RELEASE); LOG("own lost satchel: drop %08x is gone (%s), its satchel leaves area %d slot %d", stamp, g32(h + 8) ? "its items are back in the bag" : "taken back", k / SLOTS + 1, k % SLOTS); }
    }
    for (int i = 0; i < DROP_N; i++) {
        uint8_t *o = blk + DROPS + i * DROP_SIZE; uint16_t kinds; memcpy(&kinds, o + 0x56, 2);
        uint32_t state = g32(o + 8); int area = o[0x41];
        if (!kinds || state >= 2 || area < 1 || area > AREAS) continue;
        uint32_t id = drop_id(blk, i);
        char tag[ID_LEN] = {0}; snprintf(tag, sizeof tag, "%s%08x", TAG, g32(o));
        uint8_t *c = NULL;
        for (int k = 0; k < AREAS * SLOTS && !c; k++) { uint8_t *f = find + k * FIND_SIZE; if (f[0] && !memcmp(f + 4 + ID_STR, tag, ID_LEN)) c = f; }
        if (c) {
            if (g32(c + 4 + 0xc) != id) p32(c + 4 + 0xc, id);   // a copy made before the pickup stub read the id there
            if (g32(c + 4 + 8) == 0) continue;   // still in the field
            p32(o + 8, 2);   // picked up and the drop still there: a main without the pickup stub, so the Lost & Found menu hands the items back
            LOG("own lost satchel: the player picked up the satchel of drop %d (%u item kinds); the drop is marked returned, the Lost & Found menu hands the items back", i, kinds);
            continue;
        }
        // A drop made since the save was first seen, or one whose copy was there at the last check and went (the game took its slot over): placed at once
        int fresh = 1; for (int j = 0; j < nknown; j++) if (known[j] == g32(o)) fresh = 0;
        for (int j = 0; j < DROP_N; j++) if (had[j] && had[j] == g32(o)) fresh = 1;
        // A slot free here and with no next satchel of the game's (which would take it over), from the last: the game fills its own in from the first
        int slot = SLOTS - 1; uint8_t *area0 = find + (area - 1) * SLOTS * FIND_SIZE, *next0 = next + (area - 1) * SLOTS * FIND_SIZE;
        while (slot >= 0 && (area0[slot * FIND_SIZE] || next0[slot * FIND_SIZE])) slot--;
        if (slot < 0) { static unsigned full; if (!(full >> i & 1)) { full |= 1u << i; LOG("own lost satchel: area %d has no free satchel slot for drop %d yet", area, i); } continue; }
        if (fresh && __atomic_load_n((uint32_t *)(dm_fps_state + ST_SPAWN), __ATOMIC_ACQUIRE)) continue;   // one placement at a time: the next check
        uint8_t e[FIND_SIZE] = {0}, *h = e + 4, *f = area0 + slot * FIND_SIZE;
        memcpy(h, o, HDR);
        p32(h, 0x6e5u + (uint32_t)slot); p32(h + 4, 1); p32(h + 8, 0); p32(h + 0xc, id);
        memcpy(h + ID_STR, tag, ID_LEN);
        memset(h + 0x58, 0, 26); memcpy(h + 0x58, st + 0x88, 24);   // 12 units and the terminator
        h[0x72] = st[0x7d]; h[0x73] = st[0x7f];
        memcpy(f + 1, e + 1, FIND_SIZE - 1); __atomic_store_n(f, 1, __ATOMIC_RELEASE);
        uint64_t sp; memcpy(&sp, dm_fps_state + ST_SPAWNER, 8);
        int now = fresh && sp;
        if (now) __atomic_store_n((uint32_t *)(dm_fps_state + ST_SPAWN), 0x6e5u + (uint32_t)slot, __ATOMIC_RELEASE);
        if (fresh && nknown < 64) known[nknown++] = g32(o);
        float x, y, z; memcpy(&x, o + 0x44, 4); memcpy(&y, o + 0x48, 4); memcpy(&z, o + 0x4c, 4);
        LOG("own lost satchel: drop %d (%u item kinds) is a satchel to find in area %d, slot %d, at %.0f %.0f %.0f (%s)", i, kinds, area, slot, x, y, z,
            now ? "placed in the field now" : "in the field from the area's next load");
    }
    // The drops that have a copy now, for the next check
    for (int i = 0; i < DROP_N; i++) {
        const uint8_t *o = blk + DROPS + i * DROP_SIZE; had[i] = 0;
        if (!(o[0x56] | o[0x57])) continue;
        char tag[ID_LEN] = {0}; snprintf(tag, sizeof tag, "%s%08x", TAG, g32(o));
        for (int k = 0; k < AREAS * SLOTS; k++) { const uint8_t *f = find + k * FIND_SIZE; if (f[0] && !memcmp(f + 4 + ID_STR, tag, ID_LEN)) had[i] = g32(o); }
    }
}
