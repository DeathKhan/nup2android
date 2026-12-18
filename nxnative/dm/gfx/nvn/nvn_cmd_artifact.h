// Owned canonical NVN command graphs. No Vulkan or guest-object dependency.
#pragma once
#include <stddef.h>
#include <stdint.h>

typedef struct nvn_cmd_artifact nvn_cmd_artifact;
enum {
    NVN_CMD_PROGRAM = UINT64_C(1) << 0, NVN_CMD_RASTER = UINT64_C(1) << 1,
    NVN_CMD_VERTEX_INPUT = UINT64_C(1) << 2, NVN_CMD_VIEW = UINT64_C(1) << 3,
    NVN_CMD_TARGETS = UINT64_C(1) << 4, NVN_CMD_TEXTURES = UINT64_C(1) << 5,
    NVN_CMD_PUSH = UINT64_C(1) << 6, NVN_CMD_POOLS = UINT64_C(1) << 7,
    NVN_CMD_QUERY = UINT64_C(1) << 8, NVN_CMD_MEMORY = UINT64_C(1) << 9,
    NVN_CMD_TRANSFORM_FEEDBACK = UINT64_C(1) << 10,
};
enum { NVN_CMD_UNKNOWN = 1, NVN_CMD_DEFERRED = 2, NVN_CMD_HAS_DRAW = 4,
       NVN_CMD_HAS_SIDE_EFFECT = 8 };
typedef struct {
    uint64_t reads, writes;
    uint32_t ubo_read[6], ubo_write[6], ssbo_read[6], ssbo_write[6];
    uint32_t vb_read, vb_write, flags;
} nvn_cmd_summary;
// Enumerate ordered, non-overlapping typed pointer field offsets in one record; SIZE_MAX rejects it.
// Only fields pointing inside that same record are rebased.
typedef size_t (*nvn_cmd_relocate_fn)(const uint8_t *, size_t, size_t *, size_t);
typedef void (*nvn_cmd_summarize_fn)(const uint8_t *, size_t, nvn_cmd_summary *);

typedef struct {
    // enter: 0 visits children/span; 1 means the backend executed this subtree;
    // negative aborts. leave is called after a successful enter (also if skipped).
    int (*enter)(void *, const nvn_cmd_artifact *);
    int (*span)(void *, const nvn_cmd_artifact *, const uint8_t *, size_t);
    int (*leave)(void *, const nvn_cmd_artifact *, int skipped);
} nvn_cmd_visitor;

nvn_cmd_artifact *nvn_cmd_ref(const nvn_cmd_artifact *);
void nvn_cmd_unref(const nvn_cmd_artifact *);
uint64_t nvn_cmd_serial(const nvn_cmd_artifact *);
const nvn_cmd_summary *nvn_cmd_get_summary(const nvn_cmd_artifact *);
size_t nvn_cmd_bytes(const nvn_cmd_artifact *); // sum of canonical bytes in this graph
int nvn_cmd_walk(const nvn_cmd_artifact *, const nvn_cmd_visitor *, void *);
// Returns the span data for a leaf; NULL for a list. Owned by the artifact.
const uint8_t *nvn_cmd_data(const nvn_cmd_artifact *, size_t *);
size_t nvn_cmd_child_count(const nvn_cmd_artifact *);
const nvn_cmd_artifact *nvn_cmd_child(const nvn_cmd_artifact *, size_t);

// Canonical records have an 8-byte {op,size} header. Embedded pointers into
// their own record are rebased into owned memory. Sources are never owned.
nvn_cmd_artifact *nvn_cmd_span_create(const uint8_t *source, size_t, nvn_cmd_summarize_fn, nvn_cmd_relocate_fn);
nvn_cmd_artifact *nvn_cmd_list_create(const nvn_cmd_artifact *const *, size_t);
// Captures patched source spans, validating each shared span once. Unchanged
// nodes retain their serial. The returned immutable data is safe after guest
// command memory is overwritten. NULL: invalidated source, invalid records/OOM.
nvn_cmd_artifact *nvn_cmd_snapshot(const nvn_cmd_artifact *);
// Optional bounded latest-version memo for changed nodes. Immutable queued
// versions remain untouched. The caller serializes access (including destroy
// and invalidation) and invalidates this memo alongside its recording registry.
typedef struct nvn_cmd_revisions nvn_cmd_revisions;
nvn_cmd_revisions *nvn_cmd_revisions_create(size_t max_entries, size_t max_bytes);
void nvn_cmd_revisions_destroy(nvn_cmd_revisions *);
void nvn_cmd_revisions_invalidate_source(nvn_cmd_revisions *, uintptr_t lo, size_t size);
nvn_cmd_artifact *nvn_cmd_snapshot_cached(const nvn_cmd_artifact *, nvn_cmd_revisions *);
void nvn_cmd_invalidate_source(nvn_cmd_artifact *, uintptr_t lo, size_t size);
void nvn_cmd_summary_then(nvn_cmd_summary *, const nvn_cmd_summary *);
void nvn_cmd_memory_stats(uint64_t *objects, uint64_t *bytes);
typedef struct {
    uint64_t snapshots, span_checks, bytes_checked, bytes_copied, unchanged_nodes, patched_spans;
} nvn_cmd_artifact_stats;
void nvn_cmd_get_stats(nvn_cmd_artifact_stats *);

// NVN frontend registry/queue interface (implemented in hle_nvn.c).
int nvn_cmd_artifacts_enabled(void);
nvn_cmd_artifact *nvn_cmd_acquire(uint64_t handle);
// Backend callback: 1 executed completely; 0 must have had no side effects.
// The default returns 0 and the queue walks the owned canonical spans.
int mtl_exec_artifact(const nvn_cmd_artifact *);
