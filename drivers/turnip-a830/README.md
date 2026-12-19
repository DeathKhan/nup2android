# Bundled Mesa Turnip A830 Driver (OOT-fix21)

- **Driver:** Mesa 27.0-devel Turnip Vulkan driver for Qualcomm Adreno 830 (Snapdragon 8 Elite / AYN Odin 3)
- **Build:** ARMv8.6-A + Full-LTO (`-O3 -march=armv8.6-a+fp16+dotprod -mtune=cortex-x4 -flto=full`) with IR3 ready-prio + FS SAM hoist/cluster scheduling (`IR3_X_SCHED_READY_PRIO`, `IR3_X_FS_SAM_HOIST`, `IR3_X_SAM_CLUSTER`), SYSMEM lean flush-skip (`TU_X_SYSMEM_LEAN`), A8xx LRZFC layout fix, `TU_KGSL_POLL_SYNCFD`, `TU_COPY_REINTERP`, dynamic descriptor bit-scan + `ST6_UBO` coalescing, general compute NIR passes (`IR3_X_TILE_OPT`, `IR3_X_ATOMIC_ZEROSKIP`), `tu_cs_reset` BO retention, and non-root `KGSL_PROP_PWR_CONSTRAINT` (`tu_x_set_pwr_constraint`)
- **Source & Releases:** https://github.com/DeathKhan/mesa-turnip-a830 (`v1.4.0-oot-fix21`)
- **SHA-256 (`libvulkan_freedreno.so`):** `cf22021d3dce862cfb3cbe000d60fd46d9749c268502ddb70ba82e97989f88f7`
- **License:** MIT / Mesa licenses (see `docs/license.rst` in the source repository)
