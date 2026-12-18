"""Run patched game bytecode against resource/return mocks (no game assets committed)."""
import importlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

NX = Path(__file__).resolve().parents[3]
PROFILE = NX / "dm/games/01001F5010DFA000"
sys.path.insert(0, str(PROFILE))
L = importlib.import_module("lua53io")

ROMFS = os.environ.get("PLA_ROMFS")
LUA = os.environ.get("PLA_LUA53")


@unittest.skipUnless(ROMFS and LUA, "set PLA_ROMFS and PLA_LUA53 for actual-bytecode regression")
class CollectionTiming(unittest.TestCase):
    def test_collection_hit_pickup_and_return_at_different_steps(self):
        assert ROMFS is not None and LUA is not None
        dist = NX.parent / "dist"
        dist.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="collection-test-", dir=dist) as directory:
            output = Path(directory)
            source = Path(ROMFS) / "bin/haxe/release/field/field_player_script.blua"
            patched = output / "player.blua"
            result = subprocess.run(
                [sys.executable, "-B", str(PROFILE / "patch_player_script.py"),
                 str(source), str(patched)], capture_output=True, text=True, check=True)
            self.assertIn("34 counters, 18 functions", result.stdout)
            header, root = L.read(patched.read_bytes())
            proto = root.p[151]
            sentinel = struct.pack("<Q", 0x3ff0000000000001)
            index = next(i for i, (tag, value) in enumerate(proto.k)
                         if tag == 3 and value == sentinel)
            for name, step in [("sentinel", 1.0000000000000002), ("exact1", 1.0),
                               ("exacthalf", 0.5), ("threequarter", 0.75), ("four", 4.0)]:
                proto.k[index] = (3, struct.pack("<d", step))
                (output / (name + ".luac")).write_bytes(
                    L.write(header[:-1] + bytes([len(proto.upvalues)]), proto))
            run = subprocess.run(
                [LUA, str(Path(__file__).with_name("arceus_collection_harness.lua")),
                 str(output)], capture_output=True, text=True, check=True)
            self.assertEqual(len(run.stdout.splitlines()), 8)
            self.assertIn("mixed", run.stdout)

if __name__ == "__main__":
    unittest.main()
