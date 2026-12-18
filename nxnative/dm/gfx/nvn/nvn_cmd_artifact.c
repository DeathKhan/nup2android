#include "nvn_cmd_artifact.h"
#include "nvn_hmap.h"
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

struct reloc { size_t field, target; };
struct nvn_cmd_artifact {
    atomic_uint refs;
    uint64_t serial;
    size_t bytes, allocated, nchild, nreloc;
    nvn_cmd_summary summary;
    nvn_cmd_summarize_fn summarize;
    nvn_cmd_relocate_fn relocate;
    const uint8_t *source;
    atomic_int source_valid;
    uint8_t *data;
    struct reloc *relocs;
    nvn_cmd_artifact **children;
};
static atomic_uint_fast64_t next_serial = 1, live_objects, live_bytes;
static atomic_uint_fast64_t stat_snapshots, stat_span_checks, stat_checked, stat_copied, stat_unchanged, stat_patched;
void nvn_cmd_get_stats(nvn_cmd_artifact_stats *s) {
    *s = (nvn_cmd_artifact_stats){atomic_load(&stat_snapshots), atomic_load(&stat_span_checks),
        atomic_load(&stat_checked), atomic_load(&stat_copied), atomic_load(&stat_unchanged), atomic_load(&stat_patched)};
}
static nvn_cmd_artifact *new_artifact(void) {
    nvn_cmd_artifact *a = calloc(1, sizeof *a);
    if (!a) return NULL;
    atomic_init(&a->refs, 1); atomic_init(&a->source_valid, 1);
    a->serial = atomic_fetch_add(&next_serial, 1);
    a->allocated = sizeof *a;
    atomic_fetch_add(&live_objects, 1); atomic_fetch_add(&live_bytes, sizeof *a);
    return a;
}
static void account(nvn_cmd_artifact *a, size_t n) { a->allocated += n; atomic_fetch_add(&live_bytes, n); }
nvn_cmd_artifact *nvn_cmd_ref(const nvn_cmd_artifact *a) {
    if (a) atomic_fetch_add(&((nvn_cmd_artifact *)a)->refs, 1);
    return (nvn_cmd_artifact *)a;
}
void nvn_cmd_unref(const nvn_cmd_artifact *ca) {
    nvn_cmd_artifact *a = (nvn_cmd_artifact *)ca;
    if (!a || atomic_fetch_sub(&a->refs, 1) != 1) return;
    for (size_t i = 0; i < a->nchild; i++) nvn_cmd_unref(a->children[i]);
    atomic_fetch_sub(&live_objects, 1); atomic_fetch_sub(&live_bytes, a->allocated);
    free(a->children); free(a->relocs); free(a->data); free(a);
}
uint64_t nvn_cmd_serial(const nvn_cmd_artifact *a) { return a ? a->serial : 0; }
const nvn_cmd_summary *nvn_cmd_get_summary(const nvn_cmd_artifact *a) { return a ? &a->summary : NULL; }
size_t nvn_cmd_bytes(const nvn_cmd_artifact *a) { return a ? a->bytes : 0; }
const uint8_t *nvn_cmd_data(const nvn_cmd_artifact *a, size_t *n) { if (n) *n = a && a->data ? a->bytes : 0; return a ? a->data : NULL; }
size_t nvn_cmd_child_count(const nvn_cmd_artifact *a) { return a ? a->nchild : 0; }
const nvn_cmd_artifact *nvn_cmd_child(const nvn_cmd_artifact *a, size_t i) { return a && i < a->nchild ? a->children[i] : NULL; }
void nvn_cmd_memory_stats(uint64_t *objects, uint64_t *bytes) { if (objects) *objects = atomic_load(&live_objects); if (bytes) *bytes = atomic_load(&live_bytes); }
void nvn_cmd_summary_then(nvn_cmd_summary *a, const nvn_cmd_summary *b) {
    a->reads |= b->reads & ~a->writes; a->writes |= b->writes;
    for (int i = 0; i < 6; i++) {
        a->ubo_read[i] |= b->ubo_read[i] & ~a->ubo_write[i]; a->ubo_write[i] |= b->ubo_write[i];
        a->ssbo_read[i] |= b->ssbo_read[i] & ~a->ssbo_write[i]; a->ssbo_write[i] |= b->ssbo_write[i];
    }
    a->vb_read |= b->vb_read & ~a->vb_write; a->vb_write |= b->vb_write; a->flags |= b->flags;
}
nvn_cmd_artifact *nvn_cmd_span_create(const uint8_t *source, size_t n, nvn_cmd_summarize_fn summarize, nvn_cmd_relocate_fn relocate) {
    if (!source || !n) return NULL;
    size_t nr = 0;
    for (size_t p = 0; p < n;) {
        uint32_t sz; if (n - p < 8) return NULL; memcpy(&sz, source + p + 4, 4);
        if (sz < 8 || (sz & 7) || sz > n - p) return NULL;
        size_t fields[16], count = relocate ? relocate(source + p, sz, fields, 16) : 0;
        if (count > 16) return NULL;
        for (size_t i = 0; i < count; i++) {
            size_t k = fields[i]; if (k < 8 || k > sz - 8 || (i && k < fields[i-1] + 8)) return NULL;
            uintptr_t w; memcpy(&w, source + p + k, 8);
            if (w >= (uintptr_t)(source + p) && w < (uintptr_t)(source + p + sz)) nr++;
        }
        p += sz;
    }
    nvn_cmd_artifact *a = new_artifact(); if (!a) return NULL;
    a->data = malloc(n); a->relocs = nr ? malloc(nr * sizeof *a->relocs) : NULL;
    if (!a->data || (nr && !a->relocs)) { nvn_cmd_unref(a); return NULL; }
    account(a, n + nr * sizeof *a->relocs); a->bytes = n; a->source = source; a->summarize = summarize; a->relocate = relocate;
    memcpy(a->data, source, n); atomic_fetch_add(&stat_copied, n);
    for (size_t p = 0; p < n;) {
        uint32_t sz; memcpy(&sz, source + p + 4, 4);
        size_t fields[16], count = relocate ? relocate(source + p, sz, fields, 16) : 0;
        for (size_t i = 0; i < count; i++) {
            size_t k = fields[i]; uintptr_t w; memcpy(&w, source + p + k, 8);
            if (w >= (uintptr_t)(source + p) && w < (uintptr_t)(source + p + sz)) {
                size_t target = w - (uintptr_t)source;
                a->relocs[a->nreloc++] = (struct reloc){p + k, target};
                w = (uintptr_t)a->data + target; memcpy(a->data + p + k, &w, 8);
            }
        }
        p += sz;
    }
    if (summarize) summarize(a->data, n, &a->summary); else a->summary.flags = NVN_CMD_UNKNOWN;
    return a;
}
nvn_cmd_artifact *nvn_cmd_list_create(const nvn_cmd_artifact *const *children, size_t n) {
    if (n > SIZE_MAX / sizeof *children) return NULL;
    nvn_cmd_artifact *a = new_artifact(); if (!a) return NULL;
    a->children = n ? calloc(n, sizeof *a->children) : NULL;
    if (n && !a->children) { nvn_cmd_unref(a); return NULL; }
    account(a, n * sizeof *a->children);
    for (size_t i = 0; i < n; i++) {
        if (!children[i] || SIZE_MAX - a->bytes < children[i]->bytes) { nvn_cmd_unref(a); return NULL; }
        a->children[a->nchild++] = nvn_cmd_ref(children[i]); a->bytes += children[i]->bytes;
        nvn_cmd_summary_then(&a->summary, &children[i]->summary);
    }
    return a;
}
static int walk(const nvn_cmd_artifact *a, const nvn_cmd_visitor *v, void *ctx, unsigned depth) {
    if (!a || depth > 1024) return -1;
    int skip = v->enter ? v->enter(ctx, a) : 0; if (skip < 0) return skip;
    int result = 0;
    if (!skip) {
        if (a->data) result = v->span ? v->span(ctx, a, a->data, a->bytes) : 0;
        else for (size_t i = 0; !result && i < a->nchild; i++) result = walk(a->children[i], v, ctx, depth + 1);
    }
    if (v->leave) { int leave = v->leave(ctx, a, !!skip); if (!result) result = leave; }
    return result;
}
int nvn_cmd_walk(const nvn_cmd_artifact *a, const nvn_cmd_visitor *v, void *ctx) { return v ? walk(a, v, ctx, 0) : -1; }
static int unchanged(const nvn_cmd_artifact *a) {
    atomic_fetch_add(&stat_span_checks, 1); atomic_fetch_add(&stat_checked, a->bytes);
    size_t pos = 0;
    for (size_t i = 0; i < a->nreloc; i++) {
        struct reloc r = a->relocs[i]; uintptr_t w;
        if (memcmp(a->source + pos, a->data + pos, r.field - pos)) return 0;
        memcpy(&w, a->source + r.field, 8);
        if (w != (uintptr_t)a->source + r.target) return 0;
        pos = r.field + 8;
    }
    return !memcmp(a->source + pos, a->data + pos, a->bytes - pos);
}
typedef struct revision_entry {
    uint64_t serial;
    nvn_cmd_artifact *latest;
    struct revision_entry *prev, *next;
} revision_entry;
struct nvn_cmd_revisions {
    nvn_hmap map;
    revision_entry *oldest, *newest;
    size_t bytes, max_entries, max_bytes;
};
static void revision_unlink(nvn_cmd_revisions *r, revision_entry *e) {
    if (e->prev) e->prev->next = e->next; else r->oldest = e->next;
    if (e->next) e->next->prev = e->prev; else r->newest = e->prev;
}
static void revision_touch(nvn_cmd_revisions *r, revision_entry *e) {
    e->prev = r->newest; e->next = NULL;
    if (e->prev) e->prev->next = e; else r->oldest = e;
    r->newest = e;
}
static void revision_remove(nvn_cmd_revisions *r, revision_entry *e) {
    nvn_hm_del(&r->map, &e->serial); revision_unlink(r, e);
    r->bytes -= e->latest->bytes; nvn_cmd_unref(e->latest); free(e);
}
nvn_cmd_revisions *nvn_cmd_revisions_create(size_t max_entries, size_t max_bytes) {
    nvn_cmd_revisions *r = calloc(1, sizeof *r); if (!r) return NULL;
    nvn_hm_init(&r->map, 8); r->max_entries = max_entries; r->max_bytes = max_bytes; return r;
}
void nvn_cmd_revisions_destroy(nvn_cmd_revisions *r) {
    if (!r) return;
    while (r->oldest) revision_remove(r, r->oldest);
    free(r->map.keys); free(r->map.vals); free(r);
}
static nvn_cmd_artifact *revision_get(nvn_cmd_revisions *r, uint64_t serial) {
    if (!r || !r->map.n) return NULL;
    revision_entry *e = nvn_hm_get(&r->map, &serial); if (!e) return NULL;
    revision_unlink(r, e); revision_touch(r, e);
    return nvn_cmd_ref(e->latest); // Recursive updates may evict this entry.
}
static void revision_put(nvn_cmd_revisions *r, uint64_t serial, nvn_cmd_artifact *latest) {
    if (!r || !r->max_entries || latest->bytes > r->max_bytes) return;
    revision_entry *old = nvn_hm_get(&r->map, &serial);
    if (old) {
        if (old->latest == latest) { revision_unlink(r, old); revision_touch(r, old); return; }
        revision_remove(r, old);
    }
    revision_entry *e = calloc(1, sizeof *e); if (!e) return; // A memo miss only loses reuse.
    e->serial = serial; e->latest = nvn_cmd_ref(latest); revision_touch(r, e);
    nvn_hm_put(&r->map, &serial, e); r->bytes += latest->bytes;
    while (r->map.n > r->max_entries || r->bytes > r->max_bytes) revision_remove(r, r->oldest);
}
void nvn_cmd_revisions_invalidate_source(nvn_cmd_revisions *r, uintptr_t lo, size_t size) {
    if (r) for (revision_entry *e = r->oldest; e; e = e->next) nvn_cmd_invalidate_source(e->latest, lo, size);
}
static nvn_cmd_artifact *snapshot(const nvn_cmd_artifact *original, nvn_hmap *seen, nvn_cmd_revisions *revisions, unsigned depth) {
    const nvn_cmd_artifact *a = original;
    if (!a || depth > 1024) return NULL;
    uint64_t key = (uintptr_t)a;
    nvn_cmd_artifact *s = nvn_hm_get(seen, &key); if (s) return nvn_cmd_ref(s);
    nvn_cmd_artifact *latest = revision_get(revisions, a->serial); if (latest) a = latest;
    if (a->data) {
        if (!atomic_load(&a->source_valid)) { nvn_cmd_unref(latest); return NULL; }
        if (unchanged(a)) s = nvn_cmd_ref(a);
        else { s = nvn_cmd_span_create(a->source, a->bytes, a->summarize, a->relocate); if (s) atomic_fetch_add(&stat_patched, 1); }
    } else {
        nvn_cmd_artifact **children = NULL; size_t i;
        for (i = 0; i < a->nchild; i++) {
            nvn_cmd_artifact *child = snapshot(a->children[i], seen, revisions, depth + 1);
            if (!child) break;
            if (child != a->children[i] && !children) {
                children = calloc(a->nchild, sizeof *children);
                if (!children) { nvn_cmd_unref(child); break; }
                for (size_t j = 0; j < i; j++) children[j] = nvn_cmd_ref(a->children[j]);
            }
            if (children) children[i] = child; else nvn_cmd_unref(child);
        }
        if (i == a->nchild) s = children ? nvn_cmd_list_create((const nvn_cmd_artifact *const *)children, a->nchild) : nvn_cmd_ref(a);
        if (children) for (size_t j = 0; j < i; j++) nvn_cmd_unref(children[j]);
        free(children);
    }
    if (s == a) atomic_fetch_add(&stat_unchanged, 1);
    if (s) {
        if (s != a) revision_put(revisions, a->serial, s);
        if (s != original) revision_put(revisions, original->serial, s);
        nvn_hm_put(seen, &key, nvn_cmd_ref(s));
    }
    nvn_cmd_unref(latest); return s;
}
static void release(void *a) { nvn_cmd_unref(a); }
nvn_cmd_artifact *nvn_cmd_snapshot_cached(const nvn_cmd_artifact *a, nvn_cmd_revisions *revisions) {
    atomic_fetch_add(&stat_snapshots, 1);
    nvn_hmap seen; nvn_hm_init(&seen, 8); nvn_cmd_artifact *s = snapshot(a, &seen, revisions, 0);
    nvn_hm_clear(&seen, release); free(seen.keys); free(seen.vals); return s;
}
nvn_cmd_artifact *nvn_cmd_snapshot(const nvn_cmd_artifact *a) { return nvn_cmd_snapshot_cached(a, NULL); }
static int invalidate(void *ctx, const nvn_cmd_artifact *ca) {
    const uintptr_t *range = ctx; nvn_cmd_artifact *a = (nvn_cmd_artifact *)ca;
    uintptr_t p = (uintptr_t)a->source;
    if (a->data && p < range[1] && range[0] < p + a->bytes) atomic_store(&a->source_valid, 0);
    return 0;
}
void nvn_cmd_invalidate_source(nvn_cmd_artifact *a, uintptr_t lo, size_t n) {
    uintptr_t range[] = {lo, n > UINTPTR_MAX - lo ? UINTPTR_MAX : lo + n};
    nvn_cmd_visitor visitor = {.enter = invalidate}; nvn_cmd_walk(a, &visitor, range);
}
