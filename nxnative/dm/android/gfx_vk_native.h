// Record-time packet validation, independent of Vulkan for offline regressions.
#ifndef GFX_VK_NATIVE_H
#define GFX_VK_NATIVE_H
#include <stdint.h>

typedef struct { uint64_t address, size; } vk_nat_value;
typedef struct { uint64_t mask; vk_nat_value value[64]; } vk_nat_bindings;

// 0..47: VS/FS/GS uniform registers; 48..63: vertex streams.
static inline int vk_nat_slot(unsigned kind, unsigned stage, unsigned reg) {
    if (reg >= 16) return -1;
    if (kind == 0 && stage < 3) return (int)(stage * 16 + reg);
    return kind == 1 ? (int)(48 + reg) : -1;
}
static inline void vk_nat_bind(vk_nat_bindings *b, unsigned kind, unsigned stage,
                               unsigned reg, uint64_t address, uint64_t size) {
    int slot = vk_nat_slot(kind, stage, reg); if (slot < 0) return;
    b->mask |= UINT64_C(1) << slot;
    b->value[slot] = (vk_nat_value){address, size};
}
// Pending packets execute first, then this draw's packets. Counts alone cannot
// distinguish a stale UBO0 hint from a current UBO1 bind at a reused record address.
// Last-writer values also catch a bind after a pending hint to the same slot.
static inline int vk_nat_bindings_match(const vk_nat_bindings *actual,
                                        const vk_nat_bindings *pending,
                                        const vk_nat_bindings *draw) {
    if (actual->mask != (pending->mask | draw->mask)) return 0;
    for (uint64_t m = actual->mask; m; m &= m - 1) {
        unsigned slot = (unsigned)__builtin_ctzll(m);
        const vk_nat_value *v = ((draw->mask >> slot) & 1) ? &draw->value[slot] : &pending->value[slot];
        // Null vertex streams need the full path to bind its zero buffer.
        if (slot >= 48 && !v->address) return 0;
        if (actual->value[slot].address != v->address || actual->value[slot].size != v->size) return 0;
    }
    return 1;
}

typedef struct { uint64_t buffer, address; uint32_t generation, valid; } vk_nat_address;
static inline int vk_nat_address_find(const vk_nat_address cache[8], uint64_t buffer,
                                       uint32_t generation, uint64_t *address) {
    for (unsigned i = 0; i < 8; i++)
        if (cache[i].valid && cache[i].buffer == buffer && cache[i].generation == generation) {
            *address = cache[i].address; return 1;
        }
    return 0;
}
static inline void vk_nat_address_save(vk_nat_address cache[8], unsigned *next,
                                       uint64_t buffer, uint32_t generation, uint64_t address) {
    cache[(*next)++ & 7] = (vk_nat_address){buffer, address, generation, 1};
}
#endif
