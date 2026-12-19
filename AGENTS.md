# Agent Instructions (`nup2android`)

Read `CLAUDE.md` and `docs/BENCHMARKING.md` before modifying code, benchmarking on Android hardware, or cutting releases.

## Core Rules Summary

1. **Isolated Benchmarking Only (`devtools/bench_profile.py`):**
   - Never overwrite or invalidate the device's daily-driver `vk_pipeline_cache.bin`, `vk_gpl_warm.done`, or production `env.txt` during optimization experiments.
   - Always use `devtools/bench_profile.py` (or `~/bin/odin-bench --game oot|dk|smo` on the `arch` host) for all A/B testing; it atomically stashes daily-driver state and restores it unconditionally on exit (including `svc power stayon false`).
   - Always warm before measuring (`--warm-s`), compare at identical GPU clocks (`--gpu-freq`), wait for SoC cooldown (`--cool-to 65`), and visually inspect `--screenshot` captures before accepting any optimization.
   - Never commit bench-only flags (`DM_VK_PREWARM=0`, `DM_VK_NOPREWARM=1`, `DM_VK_GPL_WARM=0`, `DM_VK_COMPUTE_FILL=0`, `DM_VK_FAST_DRAW=2`) to game profiles in `nxnative/dm/games/*/android.tsv`.
2. **No Game Files or Keys:** Never commit copyrighted game files, `.nup`/`.nsp`/`.xci`, `shaders.dmsv`, saves, pipeline caches, signing keys, or decryption code.
3. **Validation:** Always run `python3 tests/arch_rules.py` and relevant unit tests (`python3 -m unittest tests/test_dmsv.py`, etc.) before committing.
