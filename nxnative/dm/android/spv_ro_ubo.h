#pragma once
// DM_SPV_RO_SSBO_UBO=1 (start-up, opt-in): promote read-only, provably uniform-indexed fragment SSBOs
// (BufferBlock + OpTypeRuntimeArray<uint> in Uniform storage class) to Uniform Block (OpTypeArray<uint, 131072>)
// so Adreno 830 Turnip emits ldc.u into shared registers instead of isam.v into GPRs, unlocking hardware early-preamble.
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

#define SPV_RO_UBO_EXTRA 28u

static inline int spv_ro_ubo_pure_alu(uint32_t op) {
    return (op >= 80 && op <= 82) ||      // CompositeConstruct/Extract/Insert
           (op >= 109 && op <= 124) ||    // Convert* / Bitcast
           op == 126 ||                   // SNegate
           op == 128 || op == 130 || op == 132 || // IAdd, ISub, IMul
           (op >= 169 && op <= 179) ||    // Select, IEqual..SGreaterThanEqual
           (op >= 194 && op <= 205);      // Shifts, Bitwise, BitField*
}

// cand_mask: bit i set => binding cand_binding[i] is a read-only RK_SBUF candidate (i < ncand <= 64).
// Returns new word count (>0) and sets *out_promo_mask (subset of cand_mask) if >=1 binding promoted; else 0.
static size_t spv_ro_ubo_rewrite(const uint32_t *w, size_t nw, uint64_t cand_mask,
                                 const uint32_t *cand_binding, int ncand,
                                 uint32_t *out, size_t cap, uint64_t *out_promo_mask) {
    *out_promo_mask = 0;
    if (!cand_mask || nw < 5 || w[0] != 0x07230203u) return 0;
    uint32_t bound = w[3];
    if (bound < 8 || bound > 524288u) return 0;

    uint32_t *binding_of = calloc(bound, sizeof(uint32_t));
    uint8_t  *has_bind   = calloc(bound, 1);
    uint8_t  *is_block   = calloc(bound, 1);
    uint8_t  *is_bufblk  = calloc(bound, 1);
    uint32_t *rt_elem    = calloc(bound, sizeof(uint32_t));
    uint32_t *st_mem0    = calloc(bound, sizeof(uint32_t));
    uint8_t  *st_nmem    = calloc(bound, 1);
    uint32_t *ptr_pointee = calloc(bound, sizeof(uint32_t));
    uint8_t  *ptr_sc     = calloc(bound, 1);
    uint8_t  *var_kind   = calloc(bound, 1); // 1=uniform_block/pc, 2=cand_ssbo, 3=fn_var, 4=other
    int8_t   *var_cand   = malloc(bound);
    uint32_t *base_var   = calloc(bound, sizeof(uint32_t));
    uint8_t  *divg       = calloc(bound, 1);
    uint8_t  *var_used   = calloc(bound, 1);
    if (!binding_of || !has_bind || !is_block || !is_bufblk || !rt_elem || !st_mem0 || !st_nmem ||
        !ptr_pointee || !ptr_sc || !var_kind || !var_cand || !base_var || !divg || !var_used) {
        free(binding_of); free(has_bind); free(is_block); free(is_bufblk); free(rt_elem); free(st_mem0); free(st_nmem);
        free(ptr_pointee); free(ptr_sc); free(var_kind); free(var_cand); free(base_var); free(divg); free(var_used);
        return 0;
    }
    memset(var_cand, -1, bound);

    uint32_t uint_id = 0;
    size_t last_dec_end = 5, first_promo_var_pos = 0, first_fn_pos = nw;

    // Pass 1: parse decorations, types, global variables
    for (size_t i = 5; i < nw;) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if (!n || i + n > nw) goto fail;
        if (op == 54) { first_fn_pos = i; break; }
        if (op == 71 && n >= 3 && w[i + 1] < bound) {
            uint32_t t = w[i + 1], dec = w[i + 2];
            if (dec == 2) is_block[t] = 1;
            else if (dec == 3) is_bufblk[t] = 1;
            else if (dec == 33 && n >= 4) { binding_of[t] = w[i + 3]; has_bind[t] = 1; }
            last_dec_end = i + n;
        } else if (op == 72) {
            last_dec_end = i + n;
        } else if (op == 21 && n == 4 && w[i + 1] < bound) {
            if (w[i + 2] == 32 && w[i + 3] == 0 && !uint_id) uint_id = w[i + 1];
        } else if (op == 29 && n == 3 && w[i + 1] < bound) {
            rt_elem[w[i + 1]] = w[i + 2];
        } else if (op == 30 && n >= 3 && w[i + 1] < bound) {
            st_mem0[w[i + 1]] = w[i + 2];
            st_nmem[w[i + 1]] = (uint8_t)(n - 2 > 255 ? 255 : n - 2);
        } else if (op == 32 && n == 4 && w[i + 1] < bound) {
            ptr_sc[w[i + 1]] = (uint8_t)(w[i + 2] < 255 ? w[i + 2] : 255);
            ptr_pointee[w[i + 1]] = w[i + 3];
        } else if (op == 59 && n >= 4 && w[i + 2] < bound) {
            uint32_t ty = w[i + 1], id = w[i + 2], sc = w[i + 3];
            base_var[id] = id;
            if (sc == 9) { // PushConstant
                var_kind[id] = 1;
            } else if (sc == 2 && ty < bound) { // Uniform
                uint32_t st = ptr_pointee[ty];
                if (st < bound && is_block[st]) {
                    var_kind[id] = 1;
                } else if (st < bound && is_bufblk[st] && st_nmem[st] == 1 &&
                           st_mem0[st] < bound && rt_elem[st_mem0[st]] == uint_id && uint_id &&
                           has_bind[id]) {
                    int matched = -1;
                    for (int c = 0; c < ncand && c < 64; c++) {
                        if (((cand_mask >> c) & 1) && cand_binding[c] == binding_of[id]) {
                            matched = c; break;
                        }
                    }
                    if (matched >= 0) {
                        var_kind[id] = 2;
                        var_cand[id] = (int8_t)matched;
                    } else {
                        var_kind[id] = 4;
                    }
                } else {
                    var_kind[id] = 4;
                }
            } else {
                var_kind[id] = 4;
            }
        }
        i += n;
    }

    if (!uint_id || first_fn_pos >= nw) goto fail;

    // Pass 2: fixed-point uniformity & read-only analysis in function bodies
    uint64_t ok_mask = 0;
    for (uint32_t id = 0; id < bound; id++)
        if (var_kind[id] == 2 && var_cand[id] >= 0) ok_mask |= 1ull << var_cand[id];
    if (!ok_mask) goto fail;

    // Mark Function variables first
    for (size_t i = first_fn_pos; i < nw;) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if (!n || i + n > nw) goto fail;
        if (op == 59 && n >= 4 && w[i + 2] < bound && w[i + 3] == 7) {
            var_kind[w[i + 2]] = 3;
            base_var[w[i + 2]] = w[i + 2];
        }
        i += n;
    }

    for (int iter = 0; iter < 6; iter++) {
        int changed = 0;
        for (size_t i = first_fn_pos; i < nw;) {
            uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
            if (op == 65 || op == 66) { // OpAccessChain / OpInBoundsAccessChain
                if (n >= 4 && w[i + 2] < bound && w[i + 3] < bound) {
                    uint32_t res = w[i + 2], b = w[i + 3];
                    uint32_t bv = base_var[b];
                    base_var[res] = bv;
                    uint8_t d = 0;
                    if (bv < bound && var_kind[bv] != 1 && var_kind[bv] != 2 && var_kind[bv] != 3) d = 1;
                    else if (bv < bound && var_kind[bv] == 3) d = divg[bv];
                    for (uint32_t k = 4; k < n; k++)
                        if (w[i + k] < bound && divg[w[i + k]]) d = 1;
                    if (d && !divg[res]) { divg[res] = 1; changed = 1; }
                }
            } else if (op == 61) { // OpLoad
                if (n >= 4 && w[i + 2] < bound && w[i + 3] < bound) {
                    uint32_t res = w[i + 2], ptr = w[i + 3];
                    uint32_t bv = base_var[ptr];
                    uint8_t d = 1;
                    if (bv < bound && (var_kind[bv] == 1 || var_kind[bv] == 2)) d = divg[ptr];
                    else if (bv < bound && var_kind[bv] == 3) d = divg[bv] | divg[ptr];
                    if (d && !divg[res]) { divg[res] = 1; changed = 1; }
                }
            } else if (op == 62) { // OpStore
                if (n >= 3 && w[i + 1] < bound && w[i + 2] < bound) {
                    uint32_t ptr = w[i + 1], obj = w[i + 2];
                    uint32_t bv = base_var[ptr];
                    if (bv < bound && var_kind[bv] == 2) ok_mask &= ~(1ull << var_cand[bv]);
                    else if (bv < bound && var_kind[bv] == 3 && (divg[obj] || divg[ptr]) && !divg[bv]) {
                        divg[bv] = 1; changed = 1;
                    }
                }
            } else if ((op >= 227 && op <= 244) || (op >= 248 && op <= 250)) { // Atomics
                if (n >= 4 && w[i + 3] < bound) {
                    uint32_t bv = base_var[w[i + 3]];
                    if (bv < bound && var_kind[bv] == 2) ok_mask &= ~(1ull << var_cand[bv]);
                }
                if (n >= 3 && w[i + 2] < bound && !divg[w[i + 2]]) { divg[w[i + 2]] = 1; changed = 1; }
            } else if (spv_ro_ubo_pure_alu(op)) {
                if (n >= 3 && w[i + 2] < bound) {
                    uint32_t res = w[i + 2];
                    uint8_t d = 0;
                    for (uint32_t k = 3; k < n; k++)
                        if (w[i + k] < bound && divg[w[i + k]]) { d = 1; break; }
                    if (d && !divg[res]) { divg[res] = 1; changed = 1; }
                }
            } else if (op == 54 || op == 55 || op == 56 || op == 246 || op == 247 ||
                       op == 248 || op == 249 || op == 250 || op == 251 || op == 252 ||
                       op == 253 || op == 254 || op == 59 || op == 255) {
                // Control flow / labels / function headers / OpVariable: no divergent result
            } else {
                // Conservatively mark result ID of any other instruction (OpPhi, Image, Subgroup, etc.) divergent
                if (n >= 3 && w[i + 2] < bound && op != 63 && op != 64 && op != 224 && op != 225) {
                    if (!divg[w[i + 2]]) { divg[w[i + 2]] = 1; changed = 1; }
                }
            }
            i += n;
        }
        if (!changed) break;
    }

    // Disqualify any candidate with a divergent access chain, and require >=1 use
    for (size_t i = first_fn_pos; i < nw;) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if ((op == 65 || op == 66) && n >= 4 && w[i + 2] < bound && w[i + 3] < bound) {
            uint32_t bv = base_var[w[i + 3]];
            if (bv < bound && var_kind[bv] == 2) {
                var_used[bv] = 1;
                if (divg[w[i + 2]]) ok_mask &= ~(1ull << var_cand[bv]);
            }
        }
        i += n;
    }
    for (uint32_t id = 0; id < bound; id++)
        if (var_kind[id] == 2 && !var_used[id]) ok_mask &= ~(1ull << var_cand[id]);

    if (!ok_mask || nw + SPV_RO_UBO_EXTRA > cap) goto fail;

    // Locate first promoted OpVariable to insert our 4 new type/const instructions right before it
    for (size_t i = 5; i < first_fn_pos;) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if (op == 59 && n >= 4 && w[i + 2] < bound && var_kind[w[i + 2]] == 2 &&
            ((ok_mask >> var_cand[w[i + 2]]) & 1)) {
            first_promo_var_pos = i;
            break;
        }
        i += n;
    }
    if (!first_promo_var_pos) goto fail;

    // Pass 3: emit rewritten SPIR-V (only 4 new IDs + OpVariable type swap!)
    uint32_t id_len = bound, id_arr = bound + 1, id_st = bound + 2, id_ptr = bound + 3;
    size_t o = 0;
    for (size_t k = 0; k < 5; k++) out[o++] = w[k];
    out[3] = bound + 4;

    int dec_done = 0, ty_done = 0;
    for (size_t i = 5; i < nw;) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if (!dec_done && i == last_dec_end) {
            out[o++] = (4u << 16) | 71u; out[o++] = id_arr; out[o++] = 6u; out[o++] = 4u; // ArrayStride 4
            out[o++] = (3u << 16) | 71u; out[o++] = id_st;  out[o++] = 2u;                 // Block
            out[o++] = (5u << 16) | 72u; out[o++] = id_st;  out[o++] = 0u; out[o++] = 35u; out[o++] = 0u; // Offset 0
            dec_done = 1;
        }
        if (!ty_done && i == first_promo_var_pos) {
            out[o++] = (4u << 16) | 43u; out[o++] = uint_id; out[o++] = id_len; out[o++] = 131072u; // 512 KB
            out[o++] = (4u << 16) | 28u; out[o++] = id_arr;  out[o++] = uint_id; out[o++] = id_len;
            out[o++] = (3u << 16) | 30u; out[o++] = id_st;   out[o++] = id_arr;
            out[o++] = (4u << 16) | 32u; out[o++] = id_ptr;  out[o++] = 2u; out[o++] = id_st;
            ty_done = 1;
        }
        if (op == 59 && n >= 4 && w[i + 2] < bound && var_kind[w[i + 2]] == 2 &&
            ((ok_mask >> var_cand[w[i + 2]]) & 1)) {
            out[o++] = w[i];
            out[o++] = id_ptr;
            for (uint32_t k = 2; k < n; k++) out[o++] = w[i + k];
        } else {
            for (uint32_t k = 0; k < n; k++) out[o++] = w[i + k];
        }
        i += n;
    }

    *out_promo_mask = ok_mask;
    free(binding_of); free(has_bind); free(is_block); free(is_bufblk); free(rt_elem); free(st_mem0); free(st_nmem);
    free(ptr_pointee); free(ptr_sc); free(var_kind); free(var_cand); free(base_var); free(divg); free(var_used);
    return o;

fail:
    free(binding_of); free(has_bind); free(is_block); free(is_bufblk); free(rt_elem); free(st_mem0); free(st_nmem);
    free(ptr_pointee); free(ptr_sc); free(var_kind); free(var_cand); free(base_var); free(divg); free(var_used);
    return 0;
}
