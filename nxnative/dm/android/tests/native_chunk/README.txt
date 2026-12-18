Native command chunk offline regression

Run on Linux with cc/c++, glslc, a Vulkan loader, and a host Mesa build containing
Turnip plus the freedreno no-op DRM shim:

  python3 nxnative/dm/android/tests/native_chunk/run.py --mesa-build /path/to/mesa/dist/host-dbg

The private C++ inspector is compiled with the Mesa build's own flags and current
headers. The driver must export tu_x_chunk_supported/begin/end/execute/destroy/bytes and
tu_x_cmd_dwords. Output stays in the nx2android worktree's dist/native-chunk-test.

The runner selects synthetic Adreno 830, TU_DEBUG=sysmem and TU_X_UBO_STATE=0.
It records Vulkan commands; it never submits GPU work. Synthetic shaders read
ordinary uniform buffers and, in one variant, a storage-buffer descriptor in
live table set0.

Checks:
- Cheap preflight accepts forced sysmem and refuses an ordinary tiling-capable
  pass without allocation or command mutation.
- Native state disables preserve pass-owned input-attachment groups15/16.
- Cold capture inherits pipeline, descriptors and vertex state.
- A second draw changes pipeline and vertex offset inside the chunk.
- Repeated native execution uses the current table, including a different set.
- Missing set0 is refused without mutation when the shader needs it.
- Null set0 is accepted when neither shader reads that set.
- Source command-buffer reset cannot invalidate the reusable chunk.
- Ordinary drawing after native execution restores its table and vertex state.
- Execution outside a render pass refuses without changing command words.
- An indirect-draw capture cannot seal, but its raw fallback is appended exactly
  once and remains owned until the caller destroys it.
- Active occlusion queries begin/end outside captured chunks. Capture under q0,
  execute under q1, reset the source command buffer and execute under q2.
- Exact ZPASS sample-count event flags/addresses and counter-control writes
  remain at live query boundaries; reusable chunks add no frozen query address.
- A discard fragment shader with no depth writes and compare ALWAYS uses LATE_Z
  for every query-active draw. Query-activity mismatch refuses without mutation.
- Query commands inside capture force one raw fallback. A fragment-only active
  pipeline-statistics query refuses preflight and begin without mutation.
- Packet headers/counts, draw counts, live table addresses and vertex addresses
  are decoded from the actual emitted PM4 stream.

This regression caught two overly broad dynamic-rendering eligibility guards
and a malformed set0 address packet (count1 followed by two address words).

Limits:
The decoder models only the packet behavior needed for these checks, including
deferred draw-state execution in sysmem. It does not execute shader instructions,
validate rendered pixels or numeric query results, emulate hardware caches/LRZ,
or measure GPU performance.
Passing is evidence for command shape, selected state and ownership. A real
device visual/performance run is separate validation.

