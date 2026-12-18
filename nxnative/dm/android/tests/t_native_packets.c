// Native-packet regressions: stale hints must not stand in for different binds.
#include "../gfx_vk_native.h"
#include <assert.h>
#include <stdio.h>

static void bind_coverage(void) {
    vk_nat_bindings actual = {0}, pending = {0}, draw = {0};
    // Same draw address, same bind count, UBO0 still equals the old hint's A.
    // The recording now binds UBO1=B, which the stale packet never writes.
    vk_nat_bind(&draw, 0, 0, 0, 0x1000, 64);
    vk_nat_bind(&actual, 0, 0, 1, 0x2000, 64);
    assert(!vk_nat_bindings_match(&actual, &pending, &draw));

    // A caller leaves UBO0 packets and its called list binds a vertex stream.
    actual.mask = draw.mask = 0;
    vk_nat_bind(&pending, 0, 0, 0, 0x1000, 64);
    vk_nat_bind(&actual, 0, 0, 0, 0x1000, 64);
    vk_nat_bind(&actual, 1, 0, 2, 0x3000, 512);
    vk_nat_bind(&draw, 1, 0, 2, 0x3000, 512);
    assert(vk_nat_bindings_match(&actual, &pending, &draw));
    vk_nat_bind(&actual, 0, 0, 0, 0x1000, 64); // redundant rebind
    assert(vk_nat_bindings_match(&actual, &pending, &draw));

    // A same-slot bind after the pending hint must be represented too, even
    // when total counts happen to match a stale/reused hint's counts.
    vk_nat_bind(&actual, 0, 0, 0, 0x4000, 64);
    assert(!vk_nat_bindings_match(&actual, &pending, &draw));
    vk_nat_bind(&draw, 0, 0, 0, 0x4000, 64);
    assert(vk_nat_bindings_match(&actual, &pending, &draw));
    vk_nat_bind(&draw, 0, 0, 0, 0x4000, 32);
    assert(!vk_nat_bindings_match(&actual, &pending, &draw));
    vk_nat_bind(&draw, 0, 0, 0, 0x4000, 64);
    assert(vk_nat_bindings_match(&actual, &pending, &draw));

    // Several pending lists overwrite a slot in packet order.
    actual.mask = draw.mask = pending.mask = 0;
    vk_nat_bind(&pending, 0, 2, 15, 0x1000, 16);
    vk_nat_bind(&pending, 0, 2, 15, 0x2000, 128);
    vk_nat_bind(&actual, 0, 2, 15, 0x2000, 128);
    assert(vk_nat_bindings_match(&actual, &pending, &draw));
    vk_nat_bind(&draw, 0, 1, 15, 0x2000, 128); // same register, other stage
    assert(!vk_nat_bindings_match(&actual, &pending, &draw));

    // Draw fields and compute registers are not graphics-buffer packets.
    draw.mask = 0;
    vk_nat_bind(&draw, 2, 0, 0, 1, 2);
    vk_nat_bind(&draw, 0, 5, 0, 1, 2);
    vk_nat_bind(&draw, 0, 0, 16, 1, 2);
    assert(!draw.mask);
    vk_nat_bind(&draw, 1, 0, 15, 0, 0); // high bit, null value still a bind
    assert(draw.mask == (UINT64_C(1) << 63));
    actual.mask = pending.mask = 0;
    vk_nat_bind(&actual, 1, 0, 15, 0, 0);
    assert(!vk_nat_bindings_match(&actual, &pending, &draw)); // zero-stream fallback
    actual.mask = pending.mask = draw.mask = 0; // next draw discards old values
    assert(vk_nat_bindings_match(&actual, &pending, &draw));
}
static void handle_reuse(void) {
    vk_nat_address cache[8] = {0}; unsigned next = 0; uint64_t va = 0;
    assert(!vk_nat_address_find(cache, 0, 0, &va));
    vk_nat_address_save(cache, &next, 0xabc, 7, 0x100000);
    assert(vk_nat_address_find(cache, 0xabc, 7, &va) && va == 0x100000);
    // The allocator reused VkBuffer 0xabc after its original pool was removed.
    assert(!vk_nat_address_find(cache, 0xabc, 8, &va));
    vk_nat_address_save(cache, &next, 0xabc, 8, 0x900000);
    assert(vk_nat_address_find(cache, 0xabc, 8, &va) && va == 0x900000);
    for (unsigned i = 0; i < 8; i++) vk_nat_address_save(cache, &next, i + 1, 8, 0x1000 + i);
    assert(!vk_nat_address_find(cache, 0xabc, 8, &va));
    assert(vk_nat_address_find(cache, 8, 8, &va) && va == 0x1007);
}
int main(void) {
    bind_coverage(); handle_reuse(); puts("native packet coverage and address lifetime: passed"); return 0;
}
