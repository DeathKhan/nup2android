# Meshlaunch GPU regression

This standalone fixture runs the original and current production mesh launch
helper through one exact Android Turnip library. It opens the library's HMI
HAL and obtains dispatch directly from its Vulkan device. It never falls back
to Android's stock Vulkan loader. A non-Qualcomm / non-Mesa-Turnip device fails.

Build from the repository root:

    python3 nxnative/dm/android/tests/native_meshlaunch_gpu/build.py \
      --baseline /path/to/meshlaunch.before-small.comp \
      --mesa /path/to/mesa/worktree

The builder requires the original shader SHA b53e53557aff753eee64913447b5e1d955d8f0d99a6c94fc3fb480ca5aaebf6c
and driver SHA 6cf63b3c8eb286b9c3929f6bea40cff5daad36122c06003a8dbcad7b7988a5bd.
Both shaders use production flags: glslc --target-env=vulkan1.1 -O.
Generated SPIR-V, headers, binaries and manifest remain in
dist/native-meshlaunch-test/gpu-v2-*. spirv-val runs when installed.
A native host build runs only the independent scalar oracle self-test.

An authorized operator stages only the Android binary and that exact driver,
verifies their hashes against gpu-v2-build-manifest.json, then runs:

    MESA_SHADER_CACHE_DISABLE=true ./gpu-v2-meshlaunch-android ./libvulkan_freedreno.so \
      --batch 128 --cycles 4

Use the task's permitted device directory; this test does not prescribe a
temporary directory or call ADB. Root owns device access and cleanup. For a
correctness-only run add --correctness-only.

Version2 creates candidate specialization constant0:uint32 pipelines with
value0 (original general scan) and value1 (small-only algorithm). The exact
production mesh_launch_pipeline selector is extracted during the build.
Known direct counts0..4 may select small; indirect inputs and larger bounds
always select general. Missing small pipeline falls back to general. The
host self-test checks these actual-selector cases. The small specialization
has no general-T fallback and is never invoked with T>4.

The fixture checks 140 scenarios with the original and candidate general
pipeline, plus92 valid scenarios with the candidate small pipeline: T=0/1/2/3/4/5/32/257,
zero/one/32/64/256/1024/over-1024/mixed launch counts, packed dispatches, cap
boundaries including zero, every header word, full launch order, and untouched
header/list sentinels. A scalar implementation builds the full expected
output independently. All candidate outputs also compare directly with the original. Inputs and output are reset for every submission; each
submission completes before host reuse. Non-coherent memory flush/invalidate
is handled. Every timed sample also validates all output words.

Timing uses the same three buffers, descriptors, push range and 32-byte push,
single workgroup of 256 threads, and production narrow mesh_bar access/stage
masks. Each timestamp batch records pipeline/set/push/dispatch/barrier for
each repeat; it measures GPU dispatch plus barrier/command processing, not a
shader-only instruction time. Buffers and pipelines are created before timing.
Both arms warm for each workload. Samples alternate ABBA, then BAAB, repeating
for --cycles. Query valid bits and timestamp period are logged; wrap is
handled. Per-sample values, medians and min/max are printed. No CPU recording,
allocation, shader compilation or fence-wait time is represented by the GPU
timestamp metric.

The 19 timed workloads include T=1..4 with counts32/64/256/1024 and larger-T
controls. They are synthetic distributions using OOT's observed payload64,
cap2048 and index scale378. Actual OOT launch-count frequency is unknown, so
there is no justified weighted game estimate. Run with the game stopped to
avoid concurrent GPU work; inspect variance and general-path controls before
interpreting a difference. This benchmark does not establish frame time,
FPS, power, visual correctness of the game, or full mesh-emulation speed.

Success requires exit0, CORRECTNESS PASS and COMPLETE PASS. Any Vulkan,
device identity, timestamp or output failure exits nonzero. Preserve full
stdout/stderr and the manifest. Device cleanup removes only the staged
fixture and exact driver after evidence is archived; no source or output
cleanup outside the operator's task scope is performed.


The v1 combined-runtime-branch benchmark is retained in dated task evidence.
It passed correctness and improved the small-T cases but regressed larger-T
controls. Version2 exists specifically to test removal of that general-path
cost. Old binary, manifest and device log must remain unchanged. V2 filenames
have a distinct prefix; report v1/v2 evidence separately.
