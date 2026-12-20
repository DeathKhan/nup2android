# Bundled Mesa Turnip A830 Driver (OOT-fix23)

- **Driver:** Mesa 27.0-devel Turnip Vulkan driver for Qualcomm Adreno 830 (Snapdragon 8 Elite / AYN Odin 3)
- **Build:** ARMv8.6-A + Full-LTO (`-O3 -march=armv8.6-a+fp16+dotprod -mtune=cortex-x4 -flto=full`) with IR3 post-RA soft-delay latency hiding (`IR3_X_POSTSCHED=1`), Android 15/16 IMapper5 gralloc + UBWC swapchain compression (`MESA_ANDROID_SWAPCHAIN_UBWC`), no-WFI in-pass occlusion queries (`TU_OQ_PASS_BARRIER`), liveness-based IR3 spill-slot reuse (`IR3_SPILL_SLOT_REUSE`), cross-block `IR3_X_SQRT_FROM_RSQ=2`, `IR3_X_WAVE_OPT=3`, `TU_X_INPASS_BATCH=1`, IR3 ready-prio + FS SAM hoist/cluster scheduling (`IR3_X_SCHED_READY_PRIO`, `IR3_X_FS_SAM_HOIST`, `IR3_X_SAM_CLUSTER`), SYSMEM lean flush-skip (`TU_X_SYSMEM_LEAN`), A8xx LRZFC layout fix, `TU_KGSL_POLL_SYNCFD`, `TU_COPY_REINTERP`, dynamic descriptor bit-scan + `ST6_UBO` coalescing, general compute NIR passes (`IR3_X_TILE_OPT`, `IR3_X_ATOMIC_ZEROSKIP`), `tu_cs_reset` BO retention, and non-root `KGSL_PROP_PWR_CONSTRAINT` (`tu_x_set_pwr_constraint`)
- **Source & Releases:** https://github.com/DeathKhan/mesa-turnip-a830 (`v1.5.0-oot-fix23`)
- **SHA-256 (`libvulkan_freedreno.so`):** `20844625d213caa1ba9dc24b111892be05f48cc2902d261e45edbcbebbe66dcd`
- **License:** MIT / Mesa licenses (see `docs/license.rst` in the source repository)
