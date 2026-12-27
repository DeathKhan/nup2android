# Mesa Turnip for Adreno 830

This arm64 driver targets Snapdragon 8 Elite. It includes the NX2A dynamic descriptor ABI, limits optimization rounds for standalone shader libraries and preserves both NV12 planes when importing Qualcomm Venus UBWC movies. The latter fixes green and magenta corruption while keeping hardware decoding and GPU sampling.

- SHA-256 of `libvulkan_freedreno.so` is `d44eacea7391443ea55c8ec89dc4ccc85586afe93752861bbedeb74cc3c54aca`.
- [Mesa source at fix30](https://github.com/DeathKhan/mesa-turnip-a830/tree/7f324a756b28d7103bc93f038a027ca94700abbe) and [local changes](odin.patch). Apply the patch from the root of that checkout with `git apply /path/to/odin.patch`. The patch uses a shared format constant for the tested Android driver’s Venus format check.
- [Mesa licenses](https://github.com/DeathKhan/mesa-turnip-a830/blob/7f324a756b28d7103bc93f038a027ca94700abbe/docs/license.rst)

See [shared Turnip setup and rollback](../../docs/SHARED_TURNIP.md) for installation.
