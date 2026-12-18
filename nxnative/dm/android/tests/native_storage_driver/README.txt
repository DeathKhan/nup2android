Offline mixed dynamic descriptor regression and CPU recording benchmark

Run with an existing host Mesa/Turnip build and no-op DRM shim:
  python3 run.py --mesa-build /path/to/mesa/dist/host-dbg
  python3 run.py --mesa-build /path/to/mesa/dist/host-dbg --benchmark

This extends the existing storage fixture. Only this fixture and its shaders are
compiled; output stays in the host project's dist/native-storage-test. No queue
is submitted and no GPU is used. The runner derives matching private Mesa headers
from compile_commands.json and prints the tested driver SHA-256.

Both paths use identical shaders, pipeline changes, resources, descriptor handles,
dynamic offsets, CBUF addresses and tu_x_draw payloads. The baseline uses
vkCmdBindDescriptorSets loaded through vkGetDeviceProcAddr, like the production
host. The candidate changes only that bind to tu_x_bind_offsets.
The return value reports an already-performed bind: 1 native, 0 canonical.
Neither the fixture nor host retries a zero return.

Each VS/FS reads a CBUF dynamic UBO, driver/c0 dynamic UBO and dynamic SSBO.
CBUF stays fixed through many c0/storage changes. Half the draws repeat offsets;
the descriptor-set base changes halfway through. Tests include both-stage and
VS-only ranges, fresh/reset command buffers, compatible alternate layouts,
pipeline changes, native coverage, and canonical fallback on fresh/new sets.
Descriptors remain immutable since their ordinary bind, as the API requires.

The inspector walks retained draw_cs packets and ordered deferred state blocks
for BINNING, GMEM and SYSMEM group modes. At each draw it resolves the reserved
bindless table in driver-owned GPU memory, checks effective CBUF/c0/SSBO addresses
and UBO sizes, and compares all meaningful descriptor words, including both A8xx
physical SSBO descriptors. Semantic checksums exclude internal allocation-address
differences. Initial recording must cross descriptor BO boundaries. Later resets
may correctly reuse a larger BO; those streams are checked again after timing.
The wrong-order control applies CBUF before refreshing sets and must detect
specifically overwritten CBUF descriptors.

--benchmark runs two ABBA cycles for each of four deterministic workloads:
32/1024 draws per command buffer, with VS-only/VS+FS offset ranges.
Eight warm recordings per arm precede timing. Each measured batch includes actual
command-buffer reset/begin, common state setup, binds, tu_x_draw, descriptor shadow
patching, draw-triggered uploads/deferred state emission, suballocation, rendering
end and command-buffer end. Both arms use the same loop and precomputed inputs.
There are no replacements for the measured driver functions.
Pipeline compilation, input construction, stream inspection and checksum work
are outside timing. The default benchmark affinity is the first allowed CPU;
--cpu chooses another allowed CPU. Thread CPU time and monotonic wall time are
both saved. Summaries report median and range of four samples per arm.

Command/state dwords and owned-BO metrics are reported separately. State words
include descriptor storage, so they are not all command-processor instructions.
Timed warmed resets reuse allocated storage; cold first-allocation inspection is
correctness coverage, not a cold-start timing result. The no-op DRM shim replaces
OS/device operations, so results are x86 host CPU recording costs for this driver
build, not Android kernel costs, GPU timing, pixels or game frame-time savings.
No claim is made about numeric occlusion results, cache/context hardware behavior,
or final render-mode selection. TU_X_UBO_STATE and TU_X_DRAWID_DESC remain off.
