// Owned recording graph frontend. Included after ctl_iter / ctl_handle_ok.
// The registry owns roots, callers own child edges, queued jobs own snapshots.
// Its LRU is bounded independently of in-flight and nested recording ownership.
#include "nvn_hmap.h"
typedef struct artifact_entry {
    uint64_t handle; nvn_cmd_artifact *artifact;
    struct artifact_entry *prev, *next;
} artifact_entry;
typedef struct {
    nvn_cmd_artifact **children; size_t n, cap;
    const uint8_t *pending; size_t pending_bytes;
    int suppress;
} artifact_builder;
static nvn_hmap g_artifacts = {.klen = 8};
static nvn_cmd_revisions *g_artifact_revisions;
static artifact_entry *g_artifact_oldest, *g_artifact_newest;
static size_t g_artifact_root_bytes;
static pthread_mutex_t g_artifact_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t g_artifact_call_links;
static uint64_t g_artifact_recorded, g_artifact_acquired, g_artifact_changed, g_artifact_rebuilt, g_artifact_evicted;
static pthread_once_t g_artifact_once = PTHREAD_ONCE_INIT;
static int g_artifact_on;
static void artifact_config(void) {
#ifdef __ANDROID__
    const char *e = getenv("DM_NVN_NATIVE_ARTIFACTS"), *capture = getenv("DM_NVN_CAPTURE");
    int requested = e && !strcmp(e, "1"), capturing = capture && *capture;
    g_artifact_on = requested && !nvn_logical_queues_on() && !capturing;
    if (requested && capturing) LOG("[nvn] owned command artifacts disabled for DM_NVN_CAPTURE: preserving the canonical capture path");
    else if (requested && !g_artifact_on) LOG("[nvn] owned command artifacts require FIFO queues; logical queue mode keeps its retained descriptors");
    if (g_artifact_on) {
        g_artifact_revisions = nvn_cmd_revisions_create(4096, 16u << 20);
        if (!g_artifact_revisions) die("NVN artifacts: revision memo allocation failed");
    }
    if (g_artifact_on) LOG("[nvn] owned command artifacts enabled: immutable Call/Copy snapshots; registry limit 65536 roots / 256 MiB; backend compiles eligible spans");
#endif
}
int nvn_cmd_artifacts_enabled(void) { pthread_once(&g_artifact_once, artifact_config); return g_artifact_on; }
static void artifact_unlink(artifact_entry *e) {
    if (e->prev) e->prev->next = e->next; else g_artifact_oldest = e->next;
    if (e->next) e->next->prev = e->prev; else g_artifact_newest = e->prev;
}
static void artifact_touch(artifact_entry *e) {
    e->prev = g_artifact_newest; e->next = NULL;
    if (e->prev) e->prev->next = e; else g_artifact_oldest = e;
    g_artifact_newest = e;
}
static void artifact_remove(artifact_entry *e) {
    nvn_hm_del(&g_artifacts, &e->handle); artifact_unlink(e);
    g_artifact_root_bytes -= nvn_cmd_bytes(e->artifact); nvn_cmd_unref(e->artifact); free(e);
}
static void artifact_put(uint64_t handle, nvn_cmd_artifact *a) {
    artifact_entry *e = nvn_hm_get(&g_artifacts, &handle);
    if (e) artifact_remove(e);
    e = calloc(1, sizeof *e); if (!e) die("NVN artifacts: registry allocation failed");
    e->handle = handle; e->artifact = nvn_cmd_ref(a); artifact_touch(e);
    nvn_hm_put(&g_artifacts, &handle, e); g_artifact_root_bytes += nvn_cmd_bytes(a);
    while (g_artifacts.n > 65536 || g_artifact_root_bytes > (256u << 20)) {
        artifact_remove(g_artifact_oldest); g_artifact_evicted++;
    }
}
static void artifact_control_write(uintptr_t addr) {
    if (!nvn_cmd_artifacts_enabled()) return;
    pthread_mutex_lock(&g_artifact_mu);
    artifact_entry *e = nvn_hm_get(&g_artifacts, &addr); if (e) artifact_remove(e);
    pthread_mutex_unlock(&g_artifact_mu);
}
static void artifact_forget_source(uintptr_t lo, size_t size) {
    if (!nvn_cmd_artifacts_enabled() || !size) return;
    pthread_mutex_lock(&g_artifact_mu);
    for (artifact_entry *e = g_artifact_oldest; e; e = e->next) nvn_cmd_invalidate_source(e->artifact, lo, size);
    nvn_cmd_revisions_invalidate_source(g_artifact_revisions, lo, size);
    pthread_mutex_unlock(&g_artifact_mu);
}
static uint32_t artifact_slots(int first, int n) {
    if (first < 0 || first >= 32 || n <= 0 || n > 32 - first) return 0;
    return n == 32 ? UINT32_MAX : ((UINT32_C(1) << n) - 1) << first;
}
static size_t artifact_relocations(const uint8_t *p, size_t bytes, size_t *fields, size_t cap) {
    op_hdr h; memcpy(&h, p, 8); size_t n = 0;
#define FIELD(T, f) do { size_t off = 8 + offsetof(T, f); if (n == cap || off > bytes - 8) return SIZE_MAX; fields[n++] = off; } while (0)
    switch (h.op) {
    case OP_SET_RT:
        if (bytes < 8 + sizeof(p_set_rt)) return SIZE_MAX;
        for (unsigned i = 0; i < 8; i++) fields[n++] = 8 + offsetof(p_set_rt, color) + i * 8;
        FIELD(p_set_rt, depth); break;
    case OP_COPY_B2T: case OP_COPY_T2B: FIELD(p_copy_b2t, tex); break;
    case OP_COPY_T2T: FIELD(p_copy_t2t, src); FIELD(p_copy_t2t, dst); break;
    case OP_CLEAR_TEX: FIELD(p_clear_tex, tex); break;
    case OP_DLSS:
        if (bytes < 8 + sizeof(p_dlss) || cap < DLSS_TEXTURES) return SIZE_MAX;
        for (unsigned i = 0; i < DLSS_TEXTURES; i++) fields[n++] = 8 + offsetof(p_dlss, tex) + i * 8;
        break;
    }
#undef FIELD
    return n;
}
static void artifact_summarize(const uint8_t *p, size_t n, nvn_cmd_summary *out) {
    for (size_t at = 0; at < n;) {
        op_hdr h; memcpy(&h, p + at, 8); const void *arg = p + at + 8;
        nvn_cmd_summary s = {0};
        size_t need = 8;
        switch (h.op) {
        case OP_BIND_UBO: case OP_BIND_SSBO: need += sizeof(p_bind_buf); break;
        case OP_BIND_UBO_SMALL: need += sizeof(p_bind_ubo_small); break;
        case OP_BIND_VBUF1: need += sizeof(p_bind_vbuf1); break;
        case OP_BIND_VBUF: need += 8; break;
        case OP_BIND_TEX: case OP_BIND_SAMP: case OP_BIND_IMG: need += 16; break;
        }
        if (h.size < need) { out->flags |= NVN_CMD_UNKNOWN; at += h.size; continue; }
        switch (h.op) {
        case OP_BIND_UBO: case OP_BIND_UBO_SMALL: case OP_BIND_SSBO: {
            p_bind_buf tmp; const p_bind_buf *b = bind_buf_rec(h.op, arg, &tmp);
            uint32_t slots = artifact_slots(b->index, 1);
            if (b->stage < 0 || b->stage >= 6 || !slots) { s.flags = NVN_CMD_UNKNOWN; break; }
            (h.op == OP_BIND_SSBO ? s.ssbo_write : s.ubo_write)[b->stage] = slots; break;
        }
        case OP_BIND_VBUF: case OP_BIND_VBUF1: {
            p_bind_vbuf tmp; const p_bind_vbuf *b = vbuf_rec(h.op, arg, &tmp);
            s.vb_write = artifact_slots(b->first, b->n); if (!s.vb_write) s.flags = NVN_CMD_UNKNOWN; break;
        }
        case OP_BIND_PROGRAM: s.reads = s.writes = NVN_CMD_PROGRAM; break;
        case OP_BIND_VATTR: case OP_BIND_VSTREAM: s.reads = s.writes = NVN_CMD_VERTEX_INPUT; break;
        case OP_BIND_STATE: case OP_STENCIL: case OP_POLY_OFFSET: case OP_BLEND_COLOR:
        case OP_DEPTH_CLAMP: case OP_RAST_DISCARD: case OP_PRIM_RESTART: case OP_ALPHA_REF:
            s.reads = s.writes = NVN_CMD_RASTER; break;
        case OP_VIEWPORTS: case OP_SCISSOR: case OP_DEPTH_RANGE: case OP_VP_SWIZZLE:
            s.reads = s.writes = NVN_CMD_VIEW; break;
        case OP_SET_RT: s.writes = NVN_CMD_TARGETS; break;
        case OP_BIND_TEX: case OP_BIND_TEX1: case OP_BIND_SAMP: case OP_BIND_IMG:
            s.reads = s.writes = NVN_CMD_TEXTURES;
            if (h.op != OP_BIND_TEX1 && ((const p_bind_handles *)arg)->defer) s.flags |= NVN_CMD_DEFERRED;
            break;
        case OP_SET_TEX_POOL: case OP_SET_SAMP_POOL: s.reads = s.writes = NVN_CMD_POOLS; break;
        case OP_PUSH_CONST: s.reads = s.writes = NVN_CMD_PUSH; break;
        case OP_DRAW: case OP_DRAW_IDX:
            s.reads = NVN_CMD_PROGRAM | NVN_CMD_RASTER | NVN_CMD_VERTEX_INPUT | NVN_CMD_VIEW |
                      NVN_CMD_TARGETS | NVN_CMD_TEXTURES | NVN_CMD_PUSH | NVN_CMD_POOLS | NVN_CMD_QUERY | NVN_CMD_TRANSFORM_FEEDBACK;
            for (int st = 0; st < 6; st++) s.ubo_read[st] = s.ssbo_read[st] = UINT32_MAX;
            s.vb_read = UINT32_MAX; s.flags = NVN_CMD_HAS_DRAW;
            // Indirect arguments are GPU-time state; isolate them from direct draw islands.
            if (h.op == OP_DRAW) {
                p_draw tmp; const p_draw *d = draw_rec(arg, h.size, &tmp);
                if (d->ind || d->mdi_cnt) s.flags |= NVN_CMD_DEFERRED;
            } else {
                p_draw_idx tmp; const p_draw_idx *d = draw_idx_rec(arg, h.size, &tmp);
                if (d->ind || d->mdi_cnt) s.flags |= NVN_CMD_DEFERRED;
            }
            break;
        default: s.flags = NVN_CMD_UNKNOWN | NVN_CMD_HAS_SIDE_EFFECT; s.reads = s.writes = UINT64_MAX; break;
        }
        nvn_cmd_summary_then(out, &s); at += h.size;
    }
}
static void artifact_builder_add(artifact_builder *b, nvn_cmd_artifact *a) {
    if (!a) die("NVN artifacts: invalid canonical recording or allocation failed");
    if (b->n == b->cap) { size_t cap = b->cap ? b->cap * 2 : 8; void *p = realloc(b->children, cap * sizeof *b->children); if (!p) die("NVN artifacts: builder allocation failed"); b->children = p; b->cap = cap; }
    b->children[b->n++] = a; // consume
}
// Control-memory chunks describe storage, not execution boundaries. Keep
// side effects in order while exposing maximal pure draw islands to lowering.
static void artifact_add_spans(artifact_builder *b, const uint8_t *p, size_t n) {
    size_t start = 0, at = 0; unsigned draws = 0;
    while (at < n) {
        op_hdr h;
        if (n - at < sizeof h) die("NVN artifacts: truncated canonical record");
        memcpy(&h, p + at, sizeof h);
        if (h.size < sizeof h || (h.size & 7) || h.size > n - at) die("NVN artifacts: invalid canonical record size");
        nvn_cmd_summary summary = {0}; artifact_summarize(p + at, h.size, &summary);
        int boundary = (summary.flags & (NVN_CMD_UNKNOWN | NVN_CMD_DEFERRED | NVN_CMD_HAS_SIDE_EFFECT)) ||
                       (summary.writes & (NVN_CMD_TARGETS | NVN_CMD_POOLS));
        int draw = !!(summary.flags & NVN_CMD_HAS_DRAW);
        if (boundary || (draw && draws == 64)) {
            if (at != start) artifact_builder_add(b, nvn_cmd_span_create(p + start, at - start, artifact_summarize, artifact_relocations));
            start = at; draws = 0;
        }
        if (boundary) {
            artifact_builder_add(b, nvn_cmd_span_create(p + at, h.size, artifact_summarize, artifact_relocations));
            start = at + h.size;
        } else draws += draw;
        at += h.size;
    }
    if (at != start) artifact_builder_add(b, nvn_cmd_span_create(p + start, at - start, artifact_summarize, artifact_relocations));
}
static void artifact_pending(cmd_t *o) {
    artifact_builder *b = o->native_builder;
    if (!b || !b->pending) return;
    artifact_add_spans(b, b->pending, b->pending_bytes);
    b->pending = NULL; b->pending_bytes = 0;
}
static void artifact_piece(cmd_t *o, uint64_t v) {
    artifact_builder *b = o->native_builder; if (!b || b->suppress) return;
    artifact_pending(o);
    size_t n = ctl_chunk_bytes(v); if (!n) return;
    b->pending = ctl_addr(v); b->pending_bytes = n;
}
static void artifact_builder_free(cmd_t *o) {
    artifact_builder *b = o->native_builder; if (!b) return;
    for (size_t i = 0; i < b->n; i++) nvn_cmd_unref(b->children[i]);
    free(b->children); free(b); o->native_builder = NULL;
}
static void artifact_begin(cmd_t *o) {
    artifact_builder_free(o); if (!nvn_cmd_artifacts_enabled()) return;
    o->native_builder = calloc(1, sizeof(artifact_builder)); if (!o->native_builder) die("NVN artifacts: builder allocation failed");
}
static void artifact_end(cmd_t *o, uint64_t handle) {
    artifact_builder *b = o->native_builder; if (!b) return;
    artifact_pending(o);
    nvn_cmd_artifact *a = nvn_cmd_list_create((const nvn_cmd_artifact *const *)b->children, b->n);
    if (!a) die("NVN artifacts: cannot seal recording");
    pthread_mutex_lock(&g_artifact_mu); artifact_put(handle, a); g_artifact_recorded++; pthread_mutex_unlock(&g_artifact_mu);
    nvn_cmd_unref(a); artifact_builder_free(o);
}
nvn_cmd_artifact *nvn_cmd_acquire(uint64_t handle) {
    if (!nvn_cmd_artifacts_enabled() || !ctl_handle_ok(handle)) return NULL;
    pthread_mutex_lock(&g_artifact_mu);
    artifact_entry *e = nvn_hm_get(&g_artifacts, &handle);
    nvn_cmd_artifact *a = NULL;
    if (e) {
        a = nvn_cmd_snapshot_cached(e->artifact, g_artifact_revisions);
        if (a) {
            if (nvn_cmd_serial(a) != nvn_cmd_serial(e->artifact)) { g_artifact_changed++; artifact_put(handle, a); }
            else { artifact_unlink(e); artifact_touch(e); }
        }
    } else {
        artifact_builder b = {0}; ctl_iter it = {(const uint8_t *)(uintptr_t)handle, 0}; uint64_t v;
        while (ctl_next(&it, &v)) if (ctl_chunk_bytes(v)) artifact_add_spans(&b, ctl_addr(v), ctl_chunk_bytes(v));
        a = nvn_cmd_list_create((const nvn_cmd_artifact *const *)b.children, b.n);
        for (size_t i = 0; i < b.n; i++) nvn_cmd_unref(b.children[i]);
        free(b.children);
        if (a) artifact_put(handle, a);
        g_artifact_rebuilt++;
    }
    g_artifact_acquired++;
    if (!(g_artifact_acquired % 6000)) {
        uint64_t objects, bytes; nvn_cmd_memory_stats(&objects, &bytes);
        nvn_cmd_artifact_stats stats; nvn_cmd_get_stats(&stats);
        LOG("[nvn] artifacts: recorded %llu acquired %llu patched %llu rebuilt %llu evicted %llu; %u registry roots; %llu live objects / %.1f MiB", (unsigned long long)g_artifact_recorded, (unsigned long long)g_artifact_acquired, (unsigned long long)g_artifact_changed, (unsigned long long)g_artifact_rebuilt, (unsigned long long)g_artifact_evicted, g_artifacts.n, (unsigned long long)objects, bytes / 1048576.0);
        LOG("[nvn] artifact work: Call links %llu, span checks %llu / %.1f MiB, canonical copied %.1f MiB, unchanged nodes %llu, patched spans %llu",
            (unsigned long long)g_artifact_call_links, (unsigned long long)stats.span_checks, stats.bytes_checked / 1048576.0,
            stats.bytes_copied / 1048576.0, (unsigned long long)stats.unchanged_nodes, (unsigned long long)stats.patched_spans);
    }
    pthread_mutex_unlock(&g_artifact_mu); return a;
}
static void artifact_call(cmd_t *o, uint64_t handle) {
    artifact_builder *b = o->native_builder; if (!b) return;
    artifact_pending(o);
    // Call retains the source graph and observes patches at queue acquisition.
    // Unlike Copy, it does not need a byte scan while the caller is recorded.
    pthread_mutex_lock(&g_artifact_mu);
    artifact_entry *e = nvn_hm_get(&g_artifacts, &handle);
    nvn_cmd_artifact *a = e ? nvn_cmd_ref(e->artifact) : NULL;
    if (e) { artifact_unlink(e); artifact_touch(e); g_artifact_call_links++; }
    pthread_mutex_unlock(&g_artifact_mu);
    artifact_builder_add(b, a ? a : nvn_cmd_acquire(handle));
}
static void artifact_suppress(cmd_t *o, int on) { artifact_builder *b = o->native_builder; if (b) b->suppress = on; }
static void artifact_copy_record(uint8_t *dest, const uint8_t *src, size_t size) {
    memcpy(dest, src, size);
    size_t fields[16], count = artifact_relocations(src, size, fields, 16);
    if (count > 16) die("NVN artifacts: invalid embedded texture snapshot");
    for (size_t i = 0; i < count; i++) { size_t k = fields[i]; uintptr_t w; memcpy(&w, dest + k, 8);
        if (w >= (uintptr_t)src && w < (uintptr_t)src + size) { w += (uintptr_t)dest - (uintptr_t)src; memcpy(dest + k, &w, 8); }
    }
}
static int artifact_copy_span(void *ctx, const nvn_cmd_artifact *a, const uint8_t *p, size_t n) {
    (void)a; cmd_t *o = ctx;
    for (size_t at = 0; at < n;) { op_hdr h; memcpy(&h, p + at, 8); uint8_t *d = cmd_alloc(o, h.size); artifact_copy_record(d, p + at, h.size); cs_op(h.op, h.size); at += h.size; }
    return 0;
}
static void artifact_copy(cmd_t *o, uint64_t handle) {
    nvn_cmd_artifact *a = nvn_cmd_acquire(handle); if (!a) die("NVN artifacts: cannot copy invalidated command memory");
    nvn_cmd_visitor v = {.span = artifact_copy_span};
    if (nvn_cmd_walk(a, &v, o)) die("NVN artifacts: copy graph nesting too deep");
    nvn_cmd_unref(a);
}
