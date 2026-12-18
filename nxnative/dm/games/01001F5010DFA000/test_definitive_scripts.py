#!/usr/bin/env python3
"""Integration checks against locally extracted assets; game data is not in git.

PLA_ROMFS=/path/to/1.1.1/RomFS PLA_LUA53=/path/to/lua53 python3 -m unittest -v test_definitive_scripts
Test artifacts are created only below this worktree's dist/ and removed afterward.
"""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from typing import cast
import unittest

import lua53io as lua
import patch_definitive_scripts as patch


class AssetValidation(unittest.TestCase):
    def test_unknown_assets_fail_closed(self):
        for name in patch.SOURCE_SHA256:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unsupported"):
                patch.verify_source(name, b"not the supported game")


@unittest.skipUnless(os.environ.get("PLA_ROMFS"), "set PLA_ROMFS to extracted 1.1.1 assets")
class ExtractedAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.romfs = Path(os.environ["PLA_ROMFS"])
        cls.originals = {name: (cls.romfs / name).read_bytes() for name in patch.SOURCE_SHA256}
        cls.outputs = patch.build_overlays(cls.romfs)
        cls.dist = Path(__file__).resolve().parents[4] / "dist" / "arceus-definitive-qol-tests"
        cls.dist.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.dist.rmdir()

    def test_bagin_roundtrip_and_price_only_change(self):
        source = self.originals[patch.BAG]
        header, root = lua.read(source)
        self.assertEqual(lua.write(header, root), source)
        patched_header, patched_root = lua.read(self.outputs[patch.BAG])
        self.assertEqual(header, patched_header)
        expected = [min(price, 5000) for price in patch.PRICES]
        observed = [struct.unpack("<q", cast(bytes, patched_root.p[67].k[i][1]))[0] for i in range(2, 41)]
        self.assertEqual(observed, expected)
        # Restoring only the price constants must reproduce the entire source.
        patched_root.p[67].k[2:41] = root.p[67].k[2:41]
        self.assertEqual(lua.write(header, patched_root), source)

    def test_bagin_invalid_and_custom_caps(self):
        for cap in (0, 99, 1_000_001, 1.5):
            with self.subTest(cap=cap), self.assertRaises(ValueError):
                # Deliberately cross the typed API boundary to test rejection.
                patch.cap_bag_prices(self.originals[patch.BAG], cast(int, cap))
        for cap in (100, 1500, 5000, 1_000_000):
            _, root = lua.read(patch.cap_bag_prices(self.originals[patch.BAG], cap))
            self.assertEqual([struct.unpack("<q", cast(bytes, root.p[67].k[i][1]))[0] for i in range(2, 41)],
                             [min(price, cap) for price in patch.PRICES])

    @unittest.skipUnless(os.environ.get("PLA_LUA53"), "set PLA_LUA53 for actual Lua bytecode execution")
    def test_bagin_actual_lua_constructor_and_price_lookup(self):
        runtime = os.environ["PLA_LUA53"]
        with tempfile.TemporaryDirectory(dir=self.dist) as directory:
            stage = Path(directory)
            for cap in (100, 1500, 5000, 1_000_000):
                header, root = lua.read(patch.cap_bag_prices(self.originals[patch.BAG], cap))
                for name, proto in (("constructor", root.p[67]), ("price", root.p[68]), ("valid", root.p[69])):
                    (stage / (name + ".blua")).write_bytes(lua.write(header[:-1] + bytes([len(proto.upvalues)]), proto))
                expected = ",".join(str(min(price, cap)) for price in patch.PRICES)
                harness = f'''
local ctor=assert(loadfile(arg[1].."/constructor.blua", "b"))
debug.setupvalue(ctor,1,function(items,n) items.length=n; return items end)
debug.setupvalue(ctor,2,{{GeneralScript={{super=function() end}}}})
local price=assert(loadfile(arg[1].."/price.blua", "b"))
local valid=assert(loadfile(arg[1].."/valid.blua", "b"))
local object={{}}; ctor(object)
local expected={{{expected}}}
assert(object.LVUP_PRICE.length==39)
for i=0,38 do
  assert(price(object,i)==expected[i+1], "wrong price at "..i)
  assert(valid(object,i,39), "valid upgrade rejected")
end
assert(not valid(object,39,39), "maxed bag must not sell another upgrade")
print("39 prices and max-upgrade guard passed")
'''
                harness_path = stage / "check.lua"
                harness_path.write_text(harness)
                run = subprocess.run([runtime, str(harness_path), str(stage)], capture_output=True, text=True, check=True)
                self.assertIn("39 prices", run.stdout)

    def test_mythical_conditions_keep_existing_postgame_gate(self):
        before = self.originals[patch.QUESTS]
        after = self.outputs[patch.QUESTS]
        source = patch._FlatBuffer(before)
        patched = patch._FlatBuffer(after)
        rows = source.vector(source.target(source.field(source.u32(0), 0)))
        changed_bytes = set()
        seen = set()
        for entry in rows:
            row = source.target(entry)
            quest_id = source.u32(source.field(row, 2))
            if quest_id not in (92, 93):
                continue
            conditions = source.vector(source.target(source.field(row, 7)))
            old_external = source.condition_args(source.target(conditions[1]))
            self.assertIn("SAVEDATA_LINKAGE", old_external[0])
            for i in (0, 1):
                self.assertEqual(patched.condition_args(patched.target(conditions[i])),
                                 ["WPHA_STORY", "100000", ""])
            self.assertEqual(patched.target(conditions[0]), patched.target(conditions[1]))
            changed_bytes.update(range(conditions[1], conditions[1] + 4))
            seen.add(quest_id)
        self.assertEqual(seen, {92, 93})
        self.assertEqual(len(before), len(after))
        self.assertTrue(all(a == b or i in changed_bytes for i, (a, b) in enumerate(zip(before, after))))
        self.assertNotEqual(before, after)

    def test_mythical_phase_predicates_with_no_linked_saves(self):
        # Behavior model of the two verified native predicate handlers, not an
        # emulation of the full quest state machine. Type 8e77... is registered
        # at151eb34 and dispatches to150d294; greater_than_equal at150d440/444
        # uses CMP/CSET HS (unsigned >=). Type3ddd... ->15084a0; EQUAL at1508628
        # returns the saved Bool directly. The source phase arrays remain intact.
        work_type, flag_type = 0x8E77D62D1E38721E, 0x3DDD5FEB4A68A149
        at_least, equal = 0x34F605C97C571896, 0xB763CBE88B6F844F

        def phase_predicates(data, story, linked):
            fb = patch._FlatBuffer(data)
            result = {}
            for entry in fb.vector(fb.target(fb.field(fb.u32(0), 0))):
                row = fb.target(entry)
                quest = fb.u32(fb.field(row, 2))
                if quest not in (92, 93):
                    continue
                phases = [fb.u32(p) for p in fb.vector(fb.target(fb.field(row, 8)))]
                conditions = fb.vector(fb.target(fb.field(row, 7)))
                self.assertEqual(phases[:2], [1, 0])
                self.assertEqual(len(phases), len(conditions))
                values = {}
                for index in (0, 1):
                    condition = fb.target(conditions[index])
                    kind = struct.unpack_from("<Q", data, fb.field(condition, 0))[0]
                    operator = struct.unpack_from("<Q", data, fb.field(condition, 1))[0]
                    name, operand, unused = fb.condition_args(condition)
                    self.assertEqual(unused, "")
                    if kind == work_type:
                        self.assertEqual((name, operator), ("WPHA_STORY", at_least))
                        values[phases[index]] = (story & 0xFFFFFFFF) >= int(operand)
                    else:
                        self.assertEqual((kind, name, operator, operand),
                                         (flag_type, patch.MYTHICAL_FLAGS[quest], equal, ""))
                        values[phases[index]] = linked
                result[quest] = values
            self.assertEqual(set(result), {92, 93})
            return result

        # 27020 is the original save fixture; 100000 is the stock postgame gate.
        for story, linked in ((27020, False), (27020, True), (99999, False),
                              (100000, False), (100000, True), (100001, False)):
            with self.subTest(story=story, linked=linked):
                before = phase_predicates(self.originals[patch.QUESTS], story, linked)
                after = phase_predicates(self.outputs[patch.QUESTS], story, linked)
                for quest in (92, 93):
                    postgame = story >= 100000
                    self.assertEqual(before[quest], {1: postgame, 0: linked})
                    self.assertEqual(after[quest], {1: postgame, 0: postgame})

    def test_journal_only_replaces_two_clues(self):
        before = self.originals[patch.MESSAGES]
        after = self.outputs[patch.MESSAGES]
        names = patch._message_labels(self.originals[patch.LABELS])
        count = struct.unpack_from("<H", before, 2)[0]
        for i in range(count):
            actual = patch._read_message(after, i)
            if names[i] in patch.SEA_CLUES:
                self.assertEqual(actual, patch.SEA_CLUES[names[i]] + "\0")
                self.assertEqual(len(actual.splitlines()), 3)
            else:
                self.assertEqual(actual, patch._read_message(before, i), names[i])
            self.assertEqual(before[26 + i * 8:28 + i * 8], after[26 + i * 8:28 + i * 8])
        self.assertEqual(struct.unpack_from("<I", after, 4)[0], len(after) - 16)
        self.assertEqual(struct.unpack_from("<I", after, 16)[0], len(after) - 16)

    def test_overlay_preserves_unrelated_mods_and_rejects_conflicts_before_writing(self):
        with tempfile.TemporaryDirectory(dir=self.dist) as directory:
            stage = Path(directory)
            unrelated = stage / "wyrdeer.blua"
            unrelated.write_bytes(b"existing overlay")
            conflict = stage / patch.MESSAGES
            conflict.parent.mkdir(parents=True)
            conflict.write_bytes(b"another mod")
            with self.assertRaisesRegex(ValueError, "Existing overlay differs"):
                patch.write_overlays(self.romfs, stage, self.outputs)
            self.assertFalse((stage / patch.BAG).exists())
            conflict.unlink()
            patch.write_overlays(self.romfs, stage, self.outputs)
            patch.write_overlays(self.romfs, stage, self.outputs)
            self.assertEqual(unrelated.read_bytes(), b"existing overlay")
            for name, data in self.outputs.items():
                self.assertEqual((stage / name).read_bytes(), data)

    def test_source_directory_cannot_be_output(self):
        with self.assertRaisesRegex(ValueError, "differ from source"):
            patch.write_overlays(self.romfs, self.romfs, self.outputs)

    def test_options_omit_unrequested_assets(self):
        outputs = patch.build_overlays(self.romfs, mythical_requests=False, sea_clue=False)
        self.assertEqual(set(outputs), {patch.BAG})


if __name__ == "__main__":
    unittest.main()
