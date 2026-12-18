// Mesh-emulation compute outputs feed a depth pre-pass and an EQUAL colour
// pass. GLSL.std.450 Fma without NoContraction is allowed to fuse or split
// differently in those shaders. Old bundles protected core arithmetic only.
// This compatibility pass adds only the missing Fma decorations to an owned
// copy; the bundle, result IDs, operations and resource interface stay intact.
#ifndef GFX_VK_MESH_PRECISION_H
#define GFX_VK_MESH_PRECISION_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// >=0: number of decorations added (0 leaves *out NULL); -1: malformed/OOM.
static int spv_mesh_fma_precise(const uint32_t *w, uint32_t nw,
                              uint32_t **out, uint32_t *onw) {
    *out = NULL; *onw = nw;
    if (!w || nw < 5 || w[0] != 0x07230203 || !w[3]) return -1;
    uint32_t bound = w[3], at = 0, count = 0;
    uint8_t *ids = calloc(bound, 1);
    if (!ids) return -1;
    // Pass one validates all lengths and collects import and precise IDs. The
    // decorations precede their instructions; imports can have different IDs.
    for (uint32_t i = 5; i < nw;) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if (!n || n > nw - i) goto fail;
        if (!at && op >= 19 && op <= 39) at = i; // before the type section
        if (op == 11 && n >= 6 && !memcmp(w + i + 2, "GLSL.std.450", 13)) {
            if (w[i + 1] >= bound) goto fail;
            ids[w[i + 1]] |= 1;
        }
        if (op == 71 && n >= 3 && w[i + 2] == 42) {
            if (w[i + 1] >= bound) goto fail;
            ids[w[i + 1]] |= 2;
        }
        i += n;
    }
    for (uint32_t i = 5; i < nw; i += w[i] >> 16) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if (op != 12 || n < 5 || w[i + 3] >= bound || !(ids[w[i + 3]] & 1) || w[i + 4] != 50) continue;
        if (n != 8 || w[i + 2] >= bound) goto fail; // Fma has three operands
        uint32_t id = w[i + 2];
        if (!(ids[id] & (2 | 4))) { ids[id] |= 4; count++; }
    }
    if (!count) { free(ids); return 0; }
    if (!at || count > (UINT32_MAX - nw) / 3) goto fail;
    uint64_t bytes = ((uint64_t)nw + count * 3) * 4;
    if (bytes > SIZE_MAX) goto fail;
    uint32_t *o = malloc((size_t)bytes);
    if (!o) goto fail;
    memcpy(o, w, (size_t)at * 4);
    uint32_t p = at;
    for (uint32_t id = 0; id < bound; id++) if (ids[id] & 4) {
        o[p++] = 3u << 16 | 71; o[p++] = id; o[p++] = 42;
    }
    memcpy(o + p, w + at, (size_t)(nw - at) * 4);
    free(ids); *out = o; *onw = nw + count * 3; return (int)count;
fail:
    free(ids); return -1;
}
// DM_VK_VS_PRECISE (gfx_vk_shader.c): every float multiply / add / subtract / divide / dot / vector and matrix product (OpFMul 133, OpFAdd 129, OpFSub 131,
// OpFDiv 136, OpDot 148, OpVectorTimesScalar 142, OpMatrixTimesScalar 143, OpVectorTimesMatrix 144, OpMatrixTimesVector 145, OpMatrixTimesMatrix 146) and
// GLSL.std.450 Fma gets NoContraction. >=0: decorations added (0 leaves *out NULL); -1: malformed/OOM
static int spv_all_precise(const uint32_t *w, uint32_t nw, uint32_t **out, uint32_t *onw) {
    *out = NULL; *onw = nw;
    if (!w || nw < 5 || w[0] != 0x07230203 || !w[3]) return -1;
    uint32_t bound = w[3], at = 0, count = 0;
    uint8_t *ids = calloc(bound, 1);
    if (!ids) return -1;
    for (uint32_t i = 5; i < nw;) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff;
        if (!n || n > nw - i) goto fail;
        if (!at && op >= 19 && op <= 39) at = i;
        if (op == 11 && n >= 6 && !memcmp(w + i + 2, "GLSL.std.450", 13)) { if (w[i + 1] >= bound) goto fail; ids[w[i + 1]] |= 1; }
        if (op == 71 && n >= 3 && w[i + 2] == 42) { if (w[i + 1] >= bound) goto fail; ids[w[i + 1]] |= 2; }
        i += n;
    }
    for (uint32_t i = 5; i < nw; i += w[i] >> 16) {
        uint32_t n = w[i] >> 16, op = w[i] & 0xffff; uint32_t id = 0;
        if ((op == 133 || op == 129 || op == 131 || op == 136 || op == 148 || (op >= 142 && op <= 146)) && n >= 4) id = w[i + 2];
        else if (op == 12 && n == 8 && w[i + 3] < bound && (ids[w[i + 3]] & 1) && w[i + 4] == 50) id = w[i + 2];
        if (!id) continue;
        if (id >= bound) goto fail;
        if (!(ids[id] & (2 | 4))) { ids[id] |= 4; count++; }
    }
    if (!count) { free(ids); return 0; }
    if (!at || count > (UINT32_MAX - nw) / 3) goto fail;
    uint32_t *o = malloc(((size_t)nw + (size_t)count * 3) * 4);
    if (!o) goto fail;
    memcpy(o, w, (size_t)at * 4);
    uint32_t p = at;
    for (uint32_t id = 0; id < bound; id++) if (ids[id] & 4) { o[p++] = 3u << 16 | 71; o[p++] = id; o[p++] = 42; }
    memcpy(o + p, w + at, (size_t)(nw - at) * 4);
    free(ids); *out = o; *onw = nw + count * 3; return (int)count;
fail:
    free(ids); return -1;
}
#endif
