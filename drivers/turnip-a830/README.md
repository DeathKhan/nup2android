# Bundled Mesa Turnip A830 Driver (OOT-fix19)

- **Driver:** Mesa 27.0-devel Turnip Vulkan driver for Qualcomm Adreno 830 (Snapdragon 8 Elite / AYN Odin 3)
- **Build:** ARMv8.6-A + Full-LTO (`-fno-math-errno -fno-trapping-math -Wl,--icf=safe`) with `TU_KGSL_POLL_SYNCFD`, `TU_COPY_REINTERP`, dynamic descriptor bit-scan + `ST6_UBO` coalescing, general compute NIR passes (`IR3_X_TILE_OPT`, `IR3_X_ATOMIC_ZEROSKIP`), `tu_cs_reset` BO retention, and non-root `KGSL_PROP_PWR_CONSTRAINT` (`tu_x_set_pwr_constraint`)
- **Source & Releases:** https://github.com/DeathKhan/mesa-turnip-a830 (`v1.2.0-oot-fix19`)
- **SHA-256 (`libvulkan_freedreno.so`):** `0c082b485e7ec802ddc94d35e7e4fd085cf282f6db67f174a03d9841a761a6cb`
- **License:** MIT / Mesa licenses (see `docs/license.rst` in the source repository)
