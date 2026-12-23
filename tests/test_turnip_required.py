"""Exercise the Android game's actual driver checks without a device or Vulkan loader."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

DM = Path(__file__).resolve().parents[1] / "nxnative/dm"


class RequiredTurnip(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "host C compiler required")
    def test_game_driver(self):
        source = (DM / "android/gfx_vk_core.c").read_text(encoding="utf-8")
        init = source[source.index("void vk_init(void) {"):source.index("// the device names itself")]
        self.assertNotIn('dlopen("libvulkan.so"', init)
        selection = init[init.index("    const char *drv ="):init.index('    if (access("/dev/kgsl-3d0"')]
        check = init[init.index("    { VkPhysicalDeviceDriverProperties dp"):init.index("    // Check the actual game instance")]
        hook = init[init.index("        unsigned (*slots)"):init.index("        { const char *xe")]
        code = r"""
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan_core.h>
#define die(...) exit(42)
#define VKLOG(...) ((void)0)
static unsigned custom_slots(void) { return 1536; }
static unsigned (*dm_loaded_symbol(const char *drv, const char *sym))(void) {
    if (strcmp(drv, "libvulkan_freedreno.so") || strcmp(sym, "tu_x_dyn_slots")) exit(1);
    return getenv("NO_HOOK") ? NULL : custom_slots;
}
static void get_props(VkPhysicalDevice pd, VkPhysicalDeviceProperties2 *p) {
    VkPhysicalDeviceDriverProperties *dp = p->pNext;
    dp->driverID = getenv("STOCK") ? VK_DRIVER_ID_QUALCOMM_PROPRIETARY : VK_DRIVER_ID_MESA_TURNIP;
}
#define vkGetPhysicalDeviceProperties2 get_props
int main(void) {
    struct { VkPhysicalDevice pd; VkPhysicalDeviceProperties props; int turnip; unsigned tu_dyn_slot; } V = {0};
    V.props.apiVersion = getenv("OLD") ? VK_API_VERSION_1_2 : VK_API_VERSION_1_3;
""" + selection + check + hook + """
    return V.tu_dyn_slot == 1536 ? 0 : 1;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "driver.c"
            src.write_text(code, encoding="utf-8")
            exe = Path(tmp) / "driver"
            subprocess.run(["cc", "-std=c11", "-I", DM / "third_party/vulkan-headers/include",
                            src, "-o", exe], check=True)
            env = {k: v for k, v in os.environ.items() if k not in ("DM_VK_DRIVER", "STOCK", "NO_HOOK", "OLD")}
            for overrides, status in [({}, 0), ({"DM_VK_DRIVER": ""}, 0),
                                      ({"DM_VK_DRIVER": "libvulkan_freedreno.so"}, 0),
                                      ({"DM_VK_DRIVER": "libvulkan.so"}, 42),
                                      ({"STOCK": "1"}, 42), ({"NO_HOOK": "1"}, 42), ({"OLD": "1"}, 42)]:
                with self.subTest(overrides=overrides):
                    self.assertEqual(subprocess.run([exe], env={**env, **overrides}).returncode, status)
