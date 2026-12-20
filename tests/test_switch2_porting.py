"""Verify Switch 2 (0400*) profiles, NDSR upscaler detection, and text_patch/cave+ encoding."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nxnative/dm/games"))
sys.path.insert(0, str(ROOT / "nxnative/dm/android/tools"))
import game as dm_game
import android_profile


class Switch2Porting(unittest.TestCase):
    def test_all_switch2_games_have_valid_android_profile(self):
        s2_dirs = sorted((ROOT / "nxnative/dm/games").glob("0400*"))
        self.assertGreaterEqual(len(s2_dirs), 12)
        for d in s2_dirs:
            self.assertTrue((d / "android.tsv").is_file(), f"{d.name} missing android.tsv")
            g = dm_game.Game(d)
            ap = android_profile.AndroidProfile(g)
            self.assertTrue(ap.package.startswith("org.nx2a."), d.name)

    def test_ndsr_upscaler_detection_across_switch2(self):
        expected_min = {
            "0400486024DEC000": 17,  # OoT
            "040074A01BF12000": 24,  # DK Bananza
            "0400C3F00006E000": 30,  # Mario Kart World
            "0400380020056000": 20,  # Splatoon Raiders
            "040077201BE50000": 20,  # Kirby Air Riders
            "0400E88025B1A000": 20,  # Star Fox
        }
        for tid, count in expected_min.items():
            g = dm_game.Game(ROOT / "nxnative/dm/games" / tid)
            keys = dm_game.upscaler_keys(g)
            self.assertGreaterEqual(len(keys), count, f"{tid} expected >= {count} NDSR keys, got {len(keys)}")

    def test_dk_unit_heap_lazy_text_patch_encodes(self):
        g = dm_game.Game(ROOT / "nxnative/dm/games/040074A01BF12000")
        tp = dm_game.text_patches(g)
        rows = [r for r in tp.split("|") if r]
        self.assertEqual(len(rows), 120)
        self.assertTrue(any(":cave:" in r for r in rows))
        self.assertTrue(any(r.startswith("unit_heap_lazy:main:") for r in rows))



    def test_v110_generalization_hooks_present(self):
        hle = (ROOT / "nxnative/dm/gfx/nvn/hle_nvn.c").read_text(encoding="utf-8")
        self.assertIn("DM_NVN_LOGICAL_QUEUES=auto", hle)
        self.assertIn("g_nq_init_count", hle)

        fs = (ROOT / "nxnative/dm/android/gfx_vk_fast_storage.inc").read_text(encoding="utf-8")
        self.assertIn("fd_table_reuse_reason() != TFR_OK", fs)
        self.assertNotIn("if (g_fd.tbl) return fd_storage_refuse(FS_SHADER);", fs)

        gx = (ROOT / "nxnative/dm/android/gfx_vk_exec.c").read_text(encoding="utf-8")
        self.assertIn("VK_FORMAT_B10G11R11_UFLOAT_PACK32 || out.im->fmt == VK_FORMAT_R16G16B16A16_SFLOAT", gx)

        pp = (ROOT / "porter/pipeline.py").read_text(encoding="utf-8")
        self.assertIn("DM_NVN_LOGICAL_QUEUES=auto", pp)
        self.assertIn("DM_VK_EVENT_GATE=1", pp)

if __name__ == "__main__":
    unittest.main()
