"""Run the opt-in sprint bridge and verify isolation from unsupported profiles."""
import os
import shutil
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import host_cc

from porter.upstream import android_profile

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "nxnative/dm/host"
HARNESS = r"""
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned char state[0x4000];
static unsigned char *dm_fps_state = state;
static char log_line[8192];
#define LOG(...) ((void)snprintf(log_line, sizeof log_line, __VA_ARGS__))
BLOCK
static unsigned word(unsigned offset) { unsigned value; memcpy(&value, state + offset, 4); return value; }
int main(int argc, char **argv) {
    if (argc == 2) {
        int expected = atoi(argv[1]);
        assert(dm_sprint_choice() == expected);
        memset(state + 0x250, 0xa5, 8); dm_fcount_tick();
        if (expected < 0) assert(word(0x250) == 0xa5a5a5a5 && word(0x254) == 0xa5a5a5a5);
        else assert(word(0x250) == dm_sprint_mode(expected) && word(0x254) == dm_sprint_button(expected));
        puts("packaged profile sprint bridge ok"); return 0;
    }
    const char *modes[] = {"original", "hold", "toggle"};
    assert(dm_sprint_parse(NULL, NULL) == -1);
    assert(dm_sprint_parse("invalid", NULL) == -1);
    assert(dm_sprint_parse("hold", "invalid") == -1);
    for (int mode = 0; mode < 3; mode++) {
        assert(dm_sprint_parse(modes[mode], NULL) == mode);
        assert(dm_sprint_parse(modes[mode], "stick") == mode);
        assert(dm_sprint_parse(modes[mode], "button") == (mode ? mode + 2 : 0));
    }
    unsetenv("DM_SPRINT_MODE"); unsetenv("DM_SPRINT_BUTTON");
    unsetenv("DM_FCOUNT_AUDIT"); unsetenv("DM_FCOUNT_ON");
    memset(state, 0, sizeof state); memset(state + 0x250, 0xa5, 8);
    dm_sprint_set(2); assert(dm_sprint_choice() == -1);
    dm_fcount_tick(); assert(word(0x250) == 0xa5a5a5a5 && word(0x254) == 0xa5a5a5a5);
    setenv("DM_SPRINT_MODE", "hold", 1); assert(dm_sprint_choice() == 1);
    dm_fcount_tick(); assert(word(0x250) == 1 && word(0x254) == 0);
    setenv("DM_SPRINT_MODE", "toggle", 1); assert(dm_sprint_choice() == 2);
    for (int choice = 0; choice <= 4; choice++) {
        dm_sprint_set(choice); dm_fcount_tick();
        assert(dm_sprint_choice() == choice);
        assert(word(0x250) == (choice ? (unsigned)(choice - 1) % 2 + 1 : 0));
        assert(word(0x254) == (unsigned)(choice >= 3));
        // The sprint bridge cannot touch the game-owned latch words beside it.
        for (int i = 0x258; i <= 0x26b; i++) assert(state[i] == 0);
    }
    dm_sprint_set(-1); dm_sprint_set(5); assert(dm_sprint_choice() == 4);
    setenv("DM_SPRINT_MODE", "invalid", 1); assert(dm_sprint_choice() == -1);
    memset(state + 0x250, 0x5a, 8); dm_fcount_tick();
    assert(word(0x250) == 0x5a5a5a5a && word(0x254) == 0x5a5a5a5a);
    unsetenv("DM_SPRINT_MODE"); assert(dm_sprint_choice() == -1);
    dm_sprint_set(1); dm_fcount_tick();
    assert(word(0x250) == 0x5a5a5a5a && word(0x254) == 0x5a5a5a5a);
    setenv("DM_SPRINT_MODE", "hold", 1); setenv("DM_SPRINT_BUTTON", "invalid", 1);
    assert(dm_sprint_choice() == -1); dm_fcount_tick();
    assert(word(0x250) == 0x5a5a5a5a && word(0x254) == 0x5a5a5a5a);
    // Existing frame tick behavior remains 30 steps per second.
    float step = 1.0f / 60; memcpy(state + 0x2c, &step, 4);
    unsigned ticks = 0; for (int i = 0; i < 60; i++) { dm_fcount_tick(); ticks += word(0x214); }
    assert(ticks == 30);
    dm_fps_state = NULL; dm_fcount_tick();
    puts("sprint preference ok");
}
"""


SETTINGS_HARNESS = r"""
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdatomic.h>
#include "overlay_layout.h"
enum { DM_RES_BALANCED = 1, DM_RES_MAX = 3, DM_RES_N = 4 };
static unsigned char state[0x4000];
static unsigned char *dm_fps_state = state;
static char log_line[8192];
#define LOG(...) ((void)snprintf(log_line, sizeof log_line, __VA_ARGS__))
static void dm_oot_drs_set(int v) { (void)v; }
static void dm_dk_res_set(int mode) { (void)mode; }
FCOUNT_BLOCK
SETTINGS_BLOCK
int dm_opmode(void) { return 0; }
static void check_saved(const char *expected) {
    char path[600], contents[8192] = {0};
    snprintf(path, sizeof path, "%s/settings.txt", g_root);
    FILE *file = fopen(path, "r"); assert(file);
    assert(fread(contents, 1, sizeof contents - 1, file) > 0); fclose(file);
    if (expected) assert(strstr(contents, expected));
    else assert(!strstr(contents, "sprint="));
}
static void rewrite(const char *contents) {
    char path[600]; snprintf(path, sizeof path, "%s/settings.txt", g_root);
    FILE *file = fopen(path, "w"); assert(file); fputs(contents, file); fclose(file);
    atomic_store(&g_set_sprint, -1); atomic_store(&g_sprint_choice, -1);
}
int main(int argc, char **argv) {
    assert(argc == 2); snprintf(g_root, sizeof g_root, "%s", argv[1]);
    unsetenv("DM_SPRINT_BUTTON"); setenv("DM_SPRINT_MODE", "hold", 1);
    settings_load(); assert(dm_sprint_choice() == 1);
    assert(atomic_load(&g_set_sprint) == -1);
    settings_save(); check_saved(NULL);  // another option cannot persist an implicit sprint default
    atomic_store(&g_set_sprint, 0); dm_sprint_set(0);
    settings_save(); check_saved("sprint=0\n");
    atomic_store(&g_set_sprint, -1); atomic_store(&g_sprint_choice, -1);
    settings_load(); assert(atomic_load(&g_set_sprint) == 0 && dm_sprint_choice() == 0);
    dm_fcount_tick(); assert(*(uint32_t *)(state + 0x250) == 0);
    rewrite("sprint=3\n"); settings_load(); assert(dm_sprint_choice() == 3);
    settings_save(); check_saved("sprint=3\n");
    for (int choice = -1; choice <= 5; choice += 6) {
        char line[40]; snprintf(line, sizeof line, "sprint=%d\n", choice); rewrite(line);
        settings_load(); assert(atomic_load(&g_set_sprint) == -1 && dm_sprint_choice() == 1);
    }
    unsetenv("DM_SPRINT_MODE"); rewrite("sprint=4\n"); settings_load();
    assert(dm_sprint_choice() == -1);
    memset(state + 0x250, 0xa5, 8); dm_fcount_tick();
    for (int i = 0x250; i < 0x258; i++) assert(state[i] == 0xa5);
    puts("sprint persistence ok");
}
"""


@unittest.skipUnless(host_cc.posix(), 'a POSIX host C compiler is required (MinGW has no setenv)')
class SprintPreference(unittest.TestCase):
    def test_profile_gate_choices_and_state_isolation(self):
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            self.skipTest("C compiler required")
        source = (HOST / "hle_fcount.c").read_text().replace('#include "hle.h"', '')
        dist = ROOT / "dist"
        dist.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sprint-test-", dir=dist) as tmp:
            code, binary = Path(tmp) / "check.c", Path(tmp) / "check"
            code.write_text(HARNESS.replace("BLOCK", source))
            subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(HOST), str(code), "-o", str(binary)], check=True)
            result = subprocess.run([str(binary)], capture_output=True, text=True, check=True)
            self.assertIn("sprint preference ok", result.stdout)

    def test_settings_roundtrip_preserves_original_choice_and_implicit_default(self):
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            self.skipTest("C compiler required")
        fcount = (HOST / "hle_fcount.c").read_text().replace('#include "hle.h"', "")
        front = (ROOT / "nxnative/dm/android/front_android.c").read_text()
        settings = front[front.index("static char g_root"):front.index("void dm_lan_android_start")]
        dist = ROOT / "dist"
        dist.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sprint-settings-test-", dir=dist) as tmp:
            root = Path(tmp)
            (root / "android_profile.h").write_text(android_profile.header(None))
            code, binary = root / "check.c", root / "check"
            code.write_text(SETTINGS_HARNESS.replace("FCOUNT_BLOCK", fcount).replace("SETTINGS_BLOCK", settings))
            subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-variable", "-Wno-missing-field-initializers",
                            "-I", str(root), "-I", str(HOST), "-I", str(ROOT / "nxnative/dm/android"),
                            str(code), "-o", str(binary)], check=True)
            result = subprocess.run([str(binary), str(root)], capture_output=True, text=True, check=True)
            self.assertIn("sprint persistence ok", result.stdout)

    def test_packaged_arceus_default_and_odyssey_isolation(self):
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            self.skipTest("C compiler required")
        source = (HOST / "hle_fcount.c").read_text().replace('#include "hle.h"', "")
        dist = ROOT / "dist"
        dist.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sprint-profiles-", dir=dist) as tmp:
            code, binary = Path(tmp) / "check.c", Path(tmp) / "check"
            code.write_text(HARNESS.replace("BLOCK", source))
            subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(HOST), str(code), "-o", str(binary)], check=True)
            for title, expected in (("01001F5010DFA000", 1), ("0100000000010000", -1)):
                with self.subTest(title=title):
                    env = {key: value for key, value in os.environ.items() if not key.startswith(("DM_SPRINT_", "DM_FCOUNT_"))}
                    profile = ROOT / "nxnative/dm/games" / title / "android.tsv"
                    for line in profile.read_text().splitlines():
                        if line.startswith("env\t"):
                            key, value = line.split("\t", 1)[1].split("=", 1)
                            env[key] = value
                    result = subprocess.run([str(binary), str(expected)], env=env, capture_output=True, text=True, check=True)
                    self.assertIn("packaged profile sprint bridge ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
