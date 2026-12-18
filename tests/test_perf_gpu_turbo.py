"""Exercise perf_android.c DM_GPU_TURBO PWRCTRL primary and KGSL_PROP_PWR_CONSTRAINT fallback."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "nxnative/dm/android/perf_android.c"


class PerfGpuTurboFallback(unittest.TestCase):
    def test_pwrctrl_and_constraint_fallback(self):
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            self.skipTest("a C compiler is required")
        src = SOURCE.read_text(encoding="utf-8")
        start = src.index("static int turbo_want(const char *e)")
        end = src.index("static void hint_init(int64_t target)")
        body = src[start:end]
        harness = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG(...) do { if (0) printf(__VA_ARGS__); } while (0)
#ifdef _WIN32
static int setenv(const char *k, const char *v, int o) { char s[256]; (void)o; snprintf(s, sizeof s, "%s=%s", k, v); return _putenv(s); }
static int unsetenv(const char *k) { char s[256]; snprintf(s, sizeof s, "%s=", k); return _putenv(s); }
#endif
typedef int stub_mutex_t;
#undef PTHREAD_MUTEX_INITIALIZER
#define PTHREAD_MUTEX_INITIALIZER 0
#define pthread_mutex_t stub_mutex_t
#define pthread_mutex_lock(m) ((void)(m))
#define pthread_mutex_unlock(m) ((void)(m))

static int g_pwrctrl_fail, g_constraint_fail;
static int g_pwrctrl_calls, g_pwrctrl_last;
static int g_constraint_calls; static uint32_t g_constraint_last;
static int g_auto_val;
static int turbo_auto(int on) { (void)on; return g_auto_val; }
static pthread_mutex_t g_turbo_mu = PTHREAD_MUTEX_INITIALIZER;
static int g_turbo_on, g_turbo_via, g_turbo_dead;
static int turbo_set_pwrctrl(int want) {
    g_pwrctrl_calls++; g_pwrctrl_last = want;
    if (g_pwrctrl_fail) { errno = EACCES; return -1; }
    return 0;
}
int dm_vk_gpu_pwr_constraint(uint32_t level) {
    g_constraint_calls++; g_constraint_last = level;
    if (g_constraint_fail) { errno = ENOSYS; return -1; }
    return 0;
}
""" + body + r"""
static void reset_state(void) {
    g_turbo_on = g_turbo_via = g_turbo_dead = 0;
    g_pwrctrl_fail = g_constraint_fail = 0;
    g_pwrctrl_calls = g_pwrctrl_last = 0;
    g_constraint_calls = 0; g_constraint_last = 999;
    g_auto_val = 0;
}
int main(void) {
    /* 1. Primary KGSL_PROP_PWRCTRL works: constraint fallback stays unused. */
    reset_state();
    setenv("DM_GPU_TURBO", "1", 1);
    gpu_turbo();
    assert(g_turbo_on == 1 && g_turbo_via == 1 && !g_turbo_dead);
    assert(g_pwrctrl_calls == 1 && g_pwrctrl_last == 1 && g_constraint_calls == 0);
    dm_perf_gpu_release();
    assert(g_turbo_on == 0 && g_pwrctrl_calls == 2 && g_pwrctrl_last == 0 && g_constraint_calls == 0);

    /* 2. PWRCTRL blocked (EACCES): falls back seamlessly to KGSL_PROP_PWR_CONSTRAINT. */
    reset_state();
    g_pwrctrl_fail = 1;
    setenv("DM_GPU_TURBO", "1", 1);
    gpu_turbo();
    assert(g_turbo_on == 1 && g_turbo_via == 2 && !g_turbo_dead);
    assert(g_pwrctrl_calls == 1 && g_constraint_calls == 1 && g_constraint_last == 1);
    dm_perf_gpu_release();
    assert(g_turbo_on == 0 && g_constraint_calls == 2 && g_constraint_last == 0);

    /* 3. Percentage floor (2..100) uses KGSL_PROP_PWR_CONSTRAINT directly. */
    reset_state();
    setenv("DM_GPU_TURBO", "75", 1);
    gpu_turbo();
    assert(g_turbo_on == 75 && g_turbo_via == 2 && !g_turbo_dead);
    assert(g_pwrctrl_calls == 0 && g_constraint_calls == 1 && g_constraint_last == 75);
    dm_perf_gpu_release();
    assert(g_turbo_on == 0 && g_constraint_calls == 2 && g_constraint_last == 0);

    /* 4. Both paths fail: latches g_turbo_dead so we stop retrying. */
    reset_state();
    g_pwrctrl_fail = 1; g_constraint_fail = 1;
    setenv("DM_GPU_TURBO", "1", 1);
    gpu_turbo();
    assert(g_turbo_dead == 1 && g_turbo_on == 0);
    gpu_turbo();
    assert(g_pwrctrl_calls == 1 && g_constraint_calls == 1);
    unsetenv("DM_GPU_TURBO");
    return 0;
}
"""
        with tempfile.TemporaryDirectory(prefix="nx2a_turbo_") as tmp:
            c = Path(tmp) / "check.c"
            exe = Path(tmp) / "check"
            c.write_text(harness, encoding="utf-8")
            res = subprocess.run(
                [cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            res = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
