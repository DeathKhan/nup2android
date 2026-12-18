Native host ownership and dependency regressions

Run from a Linux host with cc and AddressSanitizer/UndefinedBehaviorSanitizer:

  python3 nxnative/dm/android/tests/native_host/test_native_arena.py --vulkan-include /path/to/mesa/include
  python3 nxnative/dm/android/tests/native_host/test_native_plan.py --vulkan-include /path/to/mesa/include
  python3 nxnative/dm/android/tests/native_host/test_native_occlusion.py --vulkan-include /path/to/mesa/include

Each script extracts the current production function bodies rather than keeping
a handwritten copy of the implementation. Only external Vulkan allocation,
resource lookup, query-recording, and completion inputs are deterministic stubs.
Generated C and binaries remain in this worktree's dist/native-host-test.

Arena: TLS selection, single sealed ownership, independent arenas, slot overwrite,
4 KiB scratch growth, oversized allocations, exact-layout descriptor pool capacity
and rollover, maximum-use fence retirement, early cancellation and exact frees.

Plan: real recorded operation layouts and state fields; inherited reads, explicit
writes (even same values), read-before-write, partial field writes, program/GS
dependencies, scalar texture handles and sequence identity, uniform range dedup,
half-open overlap refusal including hot-hit rechecks, unsupported effects and
cross-pool refusal. Analysis must restore all original state/generation values.

Occlusion: actual prepare/draw/native-draw/end/reset functions; counting-off no-op,
idempotent preparation with zero recorded draws, cold/hot draw totals, saturation,
ordered end/reset metadata, query pool block growth and completed-slot reuse.
Diagnostic no-query mode must not add its synthetic sample on prepare or refused
native execution; only actual draws begin that segment.

These tests do not run Android, submit GPU work, produce pixels, or validate
numeric hardware query results. The companion native_chunk fixture records real
Turnip Vulkan commands and checks their PM4 stream. Hardware validation remains
separate.

Fast storage: run test_fast_storage.py with the same --vulkan-include argument.
It extracts fd_same, fd_storage_plan_make/apply/verify, set_memo_get, stage_set,
and their normalization helpers. Resource callbacks supply deterministic current
bindings. The correctness oracle forces a fresh production stage_set collection
and compares every declared descriptor and every Vulkan-ordered dynamic offset.
Cases cover VS/FS/GS stage ranges, changed and untouched stages, resource aliases
requiring no bind, ordinary state changes alongside storage changes, stale
epochs/pools/descriptors, alignment/size/overflow failures, numeric types, and
partial planning failure with no descriptor-bind side effect. Checked-mode
negative controls deliberately corrupt offsets and descriptor hashes.

Optional --bundle /path/to/shaders.dmsv reads three representative local shader
reflections (VS 02cf8a8ca2e6bbd4, FS 0021380e1ec1bb49, GS 10e32316b34bc8ff)
at run time. Their complete 7/24/5 binding declarations run through the same
collector and oracle. No bundle contents belong in the repository. Resource
addresses/data remain synthetic; this is not a captured NVN frame.

Optional --benchmark disables sanitizers and runs an ABBA component comparison:
normal memo-enabled stage_set for both active stages versus the storage planner
and apply helper. Both variants resolve current c0/SSBO dependencies. Source
entry probes count actual collector and memo calls; resource callbacks count
resolves, allocations and binds. Fresh oracle collection is outside timing.
The benchmark excludes prepare_draw pipeline-key/layout/pipeline lookup,
dynamic-state setup, xubo_send, driver execution and GPU work. It cannot establish
a whole-draw/frame speedup. A reduced memo call count is not fewer resource
resolves, descriptor allocations or GPU draws.

The companion tests/native_storage_driver fixture checks the ordinary Turnip
dynamic descriptor path and bind-before-xubo ordering against real driver data.
It does not submit GPU work. Device pixel and CPU/GPU performance validation
remain separate.

The offset-export bridge cases cover the production direct and queued branches:
missing export, native/canonical return values without retry, no DQ copy when
inactive, and a delayed copied payload surviving caller-stack/cache overwrites.
Counters advance on actual callback execution. The DQ stub models its copy/FIFO
contract; driver integration and timing use actual Turnip in native_storage_driver.

Queue-fence lifetime regression:
  python3 nxnative/dm/android/tests/native_host/test_queue_fence.py

Extracts QueueFenceSync, SyncWait, nvn_async, job_wait, nvn_fence_now and
nvn_fence_wait from current hle_nvn.c. Actual pthread condition waits exercise
CPU replay followed by a modeled backend completion gate (including CPU-visible
completion effects), before the application reuses an externally referenced
buffer. Covers polls/timeouts, before/after-present snapshots, later submissions,
ring rollover, acquire wait dispatch, synchronous/logical queue dispatch, and
stale DM_NVN_FENCE_LAG=1. Historical lag helpers and QueueFenceSync from a pinned
source revision are the required failing negative control. GPU readers/completion
are modeled: this proves host fence ownership, not Adreno rendering or pixels.
Outputs queue-fence-source.c, binary and queue-fence-asan.log in the same
dist/native-host-test directory.

Vertex-buffer contiguous binding:
  python3 nxnative/dm/android/tests/native_host/test_vb_batch.py --vulkan-include /path/to/mesa/include

Extracts current vb_bind_runs and actual DQ w_vkCmdBindVertexBuffers,
BEGIN/DIRECT/ARR macros, put helper and decode case. All13107217-bit dirty
masks run through direct and delayed paths against the old singleton-call
oracle, plus aliases,64-bit offsets and slot16 edge cases. Checks exact final
binding state, ascending minimal contiguous runs and intermediate state
snapshots; no hole, unchanged or initially unbound slot may be included.
Deferred arrays are overwritten before decode; the direct fallback must drain
earlier queued copies before applying its current bind.

The queue allocator and Vulkan callback are deterministic state models.
Snapshot-allocation counts model one snapshot per binder call; they are not
measurements of Turnip allocations or CPU/GPU time. Real driver recording
validation is in native_storage_driver. Full17changed bindings require17old
calls or1batch; alternating changed slots remain separate. Exhaustive-mask
aggregate reductions are not representative game workload or frame gains.


The VB fixture also extracts the actual fd_vb vertex-resolution/binding loop,
the complete g_bc declaration, and bc_fresh. Its original-loop oracle is pinned
to revision6ad8873bfe8d76ff5629c827217e0b324af81220 and SHA256 checked.
36integration cases compare exact whole bind-cache state, resolved binding
state, vertex signature, cross-range callbacks and call counts in direct and
queued modes: fresh generation, stale cache, unchanged values, active/changed
holes, singleton mode, no-cache per-binding reset, debugbit2, forced-zero
variant, invalid pool fallback and synthetic slot16. External resource
resolution inputs are deterministic models. This adds caller integration
coverage; it does not submit GPU work.

Legacy FIFO registry ownership
Run python3 nxnative/dm/android/tests/native_host/test_registry_fifo.py from the repository root.
It extracts the real legacy enqueue/replay/unpin and texture/sampler registry functions under ASan/UBSan. Backend execution and native-image pin callbacks are models; it performs no GPU work. Queued submit/artifact/present jobs retain their versions across later registration rewrites, then release them before completion is published. Missing-pin and early-release negative controls must fail. Allocation/exhaustion cases must not publish a job ID. Explicit active-job/history/image-pin assertions check retirement; process-lifetime worker/static state is excluded from leak scanning. Outputs and source provenance remain in dist/native-host-test.

Sampler snapshot cache
Run python3 nxnative/dm/android/tests/native_host/test_sampler_snapshot_cache.py from the repository root.
Extracts production sampler registration, historical job lookup, parameter hash cache and samp_cached. Native VkSampler creation and held-job metadata are modeled; no GPU work. ASan/UBSan with leak checks compares the draw cache to actual uncached lookup across FIFO/logical/inline jobs, zero snapshot, retained history, global generation changes and colliding sampler IDs. Repeated same-job hits must avoid another registry lookup. Restoring the old logical-only job key must fail on the second queued snapshot with unchanged global generation. This tests a sampler-cache invariant, not the reported flower pixels. Outputs and source hashes are in dist/native-host-test.
