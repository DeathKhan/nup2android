"""Builder safety checks; optional PLA_ROMFS enables real text integration."""
import importlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

NX = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(NX.parent))
host = importlib.import_module("porter.host")

SPEC = importlib.util.spec_from_file_location(
    "arceus_definitive_builder", NX / "scripts/build_arceus_definitive.py")
assert SPEC is not None and SPEC.loader is not None
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)
BUILDER_PATH = NX / "scripts/build_arceus_definitive.py"
ROMFS = Path(os.environ["PLA_ROMFS"]) if os.environ.get("PLA_ROMFS") else None


class BuildSafety(unittest.TestCase):
    def setUp(self):
        builder.DIST.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="test-definitive-build-", dir=builder.DIST)
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def test_output_refuses_occupied_and_symlink_without_changes(self):
        existing = self.root / "existing"
        existing.mkdir()
        mod = existing / "other-mod.bin"
        mod.write_bytes(b"untouched")
        with self.assertRaisesRegex(ValueError, "occupied"):
            builder.check_output(existing)
        alias = self.root / "alias"
        alias.symlink_to(existing, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            builder.check_output(alias / "nested")
        self.assertEqual(mod.read_bytes(), b"untouched")
        self.assertEqual(sorted(p.name for p in existing.iterdir()), ["other-mod.bin"])
        with self.assertRaisesRegex(ValueError, "below"):
            builder.check_output(builder.PROJECT / "not-dist")

    def test_environment_discards_probe_and_extra_patch_settings(self):
        with patch.dict(os.environ, {
                "DM_PATCHES_EXTRA": "unwanted.py", "DM_PLA_COUNTERS": "inventory",
                "DM_PLA_FAVORITES": "0", "DM_PLA_DIRECT_TRAVEL": "0",
                "DM_PLA_MAP_PICKER_LAYOUT": "0", "RT_PROBE": "method", "PYTHONPATH": "elsewhere"}):
            env = builder.build_environment(3, dict.fromkeys(builder.OPTIONS, True))
        self.assertEqual(env["DM_PLA_FAVORITES"], "1")
        self.assertEqual(env["DM_PLA_DIRECT_TRAVEL"], "1")
        self.assertEqual(env["DM_PLA_MAP_PICKER_LAYOUT"], "1")
        self.assertEqual(env["DM_REWRITE_J"], "3")
        self.assertEqual(env["DM_TARGET"], "android")
        for name in ("DM_PATCHES_EXTRA", "DM_PLA_COUNTERS", "RT_PROBE", "PYTHONPATH"):
            self.assertNotIn(name, env)

    def test_invalid_source_cli_creates_no_output(self):
        extract = self.root / "extract"
        (extract / "ExeFS").mkdir(parents=True)
        (extract / "ExeFS/main").write_bytes(b"unsupported")
        output = self.root / "output"
        before = sorted(self.root.rglob("*"))
        result = subprocess.run(
            [sys.executable, "-B", str(BUILDER_PATH), "--extract", str(extract),
             "--output", str(output)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not the verified", result.stderr)
        self.assertEqual(sorted(self.root.rglob("*")), before)

    def test_failed_rewrite_removes_only_its_private_staging(self):
        output = self.root / "output"
        existing = self.root / "unrelated.bin"
        existing.write_bytes(b"keep")
        plan = {"output": output, "python": sys.executable,
                "main": self.root / "input", "env": {}}
        failed = subprocess.CompletedProcess([], 1)
        with patch.object(builder.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(ValueError, "native failed"):
                builder.build(None, plan)
        self.assertEqual(list(self.root.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"keep")

    def test_imported_helpers_and_tables_trigger_existing_stale_checker(self):
        dm = self.root / "dm"
        tools, profile = dm / "tools", dm / "games" / builder.TITLE
        tools.mkdir(parents=True)
        profile.mkdir(parents=True)
        native_source = tools / "patch_nso.py"
        native_source.write_text("native source")
        paths = [native_source, BUILDER_PATH]
        for name in (*builder.HELPERS, *builder.TABLES):
            source = profile / name
            source.write_text("profile source")
            paths.append(source)
        before = {path: builder.sha256(path) for path in paths}
        record = self.root / "build_src.sha256"
        record.write_text(before[native_source] + "  patch_nso.py\n")
        with patch.object(builder, "TOOLS", tools), patch.object(builder, "PROFILE", profile):
            dependencies = builder.extend_build_sources(record, before)
        for name in (*builder.HELPERS, *builder.TABLES):
            self.assertIn(profile / name, dependencies)
        with patch.object(host, "DM", dm):
            self.assertEqual(host.stale_sources(record.read_text(), builder.TITLE, tools), [])
            helper = profile / "cutscene_patches.py"
            helper.write_text("updated helper")
            self.assertEqual(
                host.stale_sources(record.read_text(), builder.TITLE, tools),
                ["../games/" + builder.TITLE + "/cutscene_patches.py"])


    @unittest.skipUnless(ROMFS is not None and ROMFS.is_dir(), "set PLA_ROMFS for actual text integration")
    def test_text_overlays_cover_all_banks_and_preserve_existing_research(self):
        assert ROMFS is not None
        inventory = builder.inventory_overlays(ROMFS)
        battle = builder.battle_help_overlays(ROMFS)
        sys.path.insert(0, str(builder.PROFILE))
        try:
            research = importlib.import_module("patch_research_shortcut")
            pasture = importlib.import_module("patch_pasture_text")
            messages = importlib.import_module("patch_definitive_scripts")
        finally:
            sys.path.pop(0)
        self.assertEqual(len(inventory), 20)
        self.assertEqual(set(inventory), {
            path for language in research.LANGUAGES for path in research.inventory_paths(language)})
        for language in research.LANGUAGES:
            dat, tbl = research.inventory_paths(language)
            labels = messages._message_labels(inventory[tbl])
            self.assertEqual(messages._read_message(inventory[dat], 11).rstrip("\0"), "View research")
            for name, text in pasture.TEXT_ADDITIONS.items():
                self.assertEqual(messages._read_message(inventory[dat], labels.index(name)).rstrip("\0"), text)
        self.assertEqual(set(battle), {
            f"bin/message/English/common/{bank}.dat" for bank in ("option", "tips")})
        self.assertFalse(set(inventory) & set(battle))
        self.assertIn("patch_battle_help.py", builder.HELPERS)
        self.assertIn((builder.PROFILE / "patch_battle_help.py").resolve(), builder.source_snapshot())

    @unittest.skipUnless(ROMFS is not None and ROMFS.is_dir(), "set PLA_ROMFS for source guard integration")
    def test_foreign_language_and_battle_label_corruption_are_rejected(self):
        assert ROMFS is not None
        # Copy only source assets under this test's dist directory. A single
        # damaged Spanish DAT must fail even when the English input is valid.
        originals = builder.inventory_overlays(ROMFS)
        battle = builder.battle_help_overlays(ROMFS)
        paths = set(originals) | set(battle) | {
            str(Path(path).with_suffix(".tbl")) for path in battle}
        for relative in paths:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROMFS / relative).read_bytes())
        damaged = self.root / "bin/message/Spanish/common/inventory.dat"
        damaged.write_bytes(damaged.read_bytes() + b"\0")
        before = {p: builder.sha256(p) for p in self.root.rglob("*") if p.is_file()}
        with self.assertRaisesRegex(ValueError, "Spanish"):
            builder.inventory_overlays(self.root)
        self.assertEqual(before, {p: builder.sha256(p) for p in self.root.rglob("*") if p.is_file()})
        damaged = self.root / "bin/message/English/common/tips.tbl"
        damaged.write_bytes(damaged.read_bytes() + b"\0")
        with self.assertRaisesRegex(ValueError, "tips.tbl"):
            builder.battle_help_overlays(self.root)


    def test_additional_output_collision_is_rejected(self):
        with patch.object(builder, "inventory_overlays", return_value={"same": b"inventory"}), \
             patch.object(builder, "battle_help_overlays", return_value={}), \
             patch.object(builder, "travel_overlays", return_value={"same": b"travel"}):
            with self.assertRaisesRegex(ValueError, "Overlapping"):
                builder.additional_overlays(self.root, dict.fromkeys(builder.OPTIONS, True))

    def test_options_off_turn_their_switches_off(self):
        options = dict.fromkeys(builder.OPTIONS, True)
        options.update(direct_travel=False, favorites=False)
        env = builder.build_environment(2, options)
        for name in ("DM_PLA_DIRECT_TRAVEL", "DM_PLA_MAP_PICKER_LAYOUT", "DM_PLA_FAVORITES"):
            self.assertEqual(env[name], "0")
        for name in ("DM_PLA_CUTSCENE_SKIP", "DM_PLA_RESEARCH_SHORTCUT", "DM_PLA_PASTURES", "DM_PLA_CONTROLS"):
            self.assertEqual(env[name], "1")

    def test_options_file_lists_every_option_on(self):
        self.assertEqual(builder.load_options([]), dict.fromkeys(builder.OPTIONS, True))
        self.assertFalse(builder.load_options(["controls=0"])["controls"])
        for bad in ("controls=2", "nope=1", "controls"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "--option"):
                builder.load_options([bad])

    def test_disabled_overlays_are_not_built(self):
        with patch.object(builder, "inventory_overlays", return_value={}) as inventory, \
             patch.object(builder, "battle_help_overlays", return_value={"help": b"x"}), \
             patch.object(builder, "travel_overlays", return_value={"travel": b"x"}) as travel:
            options = dict.fromkeys(builder.OPTIONS, True)
            options.update(direct_travel=False, research_shortcut=False)
            self.assertEqual(builder.additional_overlays(self.root, options), {"help": b"x"})
        travel.assert_not_called()
        inventory.assert_called_once_with(self.root, False, True)

    def test_travel_and_controller_sources_enter_snapshot(self):
        snapshot = builder.source_snapshot()
        for name in ("patch_direct_travel.py", "direct_travel_patches.py",
                     "direct_travel_aarch64.S", "direct_travel_code.py",
                     "generate_direct_travel_code.py", "controls_patches.py", "controls_hooks.S",
                     "patch_controls_script.py", "mount_qol_patches.py", "mount_qol_hooks.S",
                     "mount_qol_code.py", "generate_mount_qol_code.py"):
            with self.subTest(name=name):
                self.assertIn(name, builder.HELPERS)
                self.assertEqual(snapshot[(builder.PROFILE/name).resolve()], builder.sha256(builder.PROFILE/name))

    @unittest.skipUnless(ROMFS is not None and ROMFS.is_dir(), "set PLA_ROMFS for travel integration")
    def test_travel_composes_choice_protection_and_only_known_intermediate(self):
        assert ROMFS is not None
        sys.path.insert(0, str(builder.PROFILE))
        try:
            travel = importlib.import_module("patch_direct_travel")
            events = importlib.import_module("patch_event_skip")
        finally:
            sys.path.pop(0)
        outputs = builder.additional_overlays(ROMFS, dict.fromkeys(builder.OPTIONS, True))
        self.assertEqual(len(outputs), 44)
        expected = travel.build_overlays(ROMFS)
        expected[travel.SCRIPT], count = events.patch_choices(expected[travel.SCRIPT])
        self.assertGreater(count, 0)
        self.assertEqual(builder.travel_overlays(ROMFS), expected)
        overlay = self.root / "overlay"
        report = overlay / travel.SCRIPT
        report.parent.mkdir(parents=True)
        intermediate, _ = events.patch_choices((ROMFS / travel.SCRIPT).read_bytes())
        report.write_bytes(intermediate)
        builder.write_additional_overlays(ROMFS, overlay, outputs)
        for relative, data in outputs.items():
            self.assertEqual((overlay/relative).read_bytes(), data)
        # Reject an unrelated report or any second writer before writing other assets.
        report.write_bytes(b"foreign report")
        snapshot = {p: p.read_bytes() for p in overlay.rglob("*") if p.is_file()}
        with self.assertRaisesRegex(ValueError, "Unexpected existing"):
            builder.write_additional_overlays(ROMFS, overlay, outputs)
        self.assertEqual(snapshot, {p: p.read_bytes() for p in overlay.rglob("*") if p.is_file()})
        for relative in travel.SOURCE_SHA256:
            target = self.root / "source" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROMFS/relative).read_bytes())
        damaged = self.root / "source/bin/message/Spanish/script/event_result.dat"
        damaged.write_bytes(damaged.read_bytes()+b"bad")
        with self.assertRaisesRegex(ValueError, "Spanish"):
            builder.travel_overlays(self.root/"source")

    @unittest.skipUnless(ROMFS is not None and ROMFS.is_dir(), "set PLA_ROMFS for controller composition")
    def test_controller_composition_matches_builder_final_hash(self):
        assert ROMFS is not None
        current = ROMFS / builder.PLAYER
        env = builder.build_environment(1, dict.fromkeys(builder.OPTIONS, True))
        for index, script in enumerate(("patch_player_script.py", "patch_ride_throw.py", "patch_controls_script.py")):
            output = self.root / f"player-{index}.blua"
            subprocess.run([sys.executable, "-B", str(builder.PROFILE/script), str(current), str(output)],
                           check=True, capture_output=True, text=True, env=env)
            current = output
            if index == 1:
                self.assertEqual(builder.sha256(output), builder.PLAYER_OUTPUT_SHA256)
        self.assertEqual(builder.sha256(current), builder.CONTROLS_OUTPUT_SHA256)

    @unittest.skipUnless(ROMFS is not None and ROMFS.is_dir() and os.environ.get("PLA_LUA53"),
                         "set PLA_ROMFS and PLA_LUA53 for protected travel execution")
    def test_actual_lua_travel_menu_waits_during_scene_skip(self):
        assert ROMFS is not None
        sys.path.insert(0, str(builder.PROFILE))
        try:
            travel = importlib.import_module("patch_direct_travel")
            events = importlib.import_module("patch_event_skip")
            fixtures = importlib.import_module("test_event_skip")
        finally:
            sys.path.pop(0)
        data = builder.travel_overlays(ROMFS)[travel.SCRIPT]
        header, root = travel.lua.read(data)
        selected = {"after": root.p[71]}
        for name, signature in (("add", events.ADD_SIGNATURE), ("start", events.START_SIGNATURE),
                                ("message", events.MESSAGE_SIGNATURE)):
            selected[name] = next(q for _, q in travel.lua.walk(root)
                                  if q.p and events.signature(q.p[0]) == signature)
        selected["native"] = events.choice_wrapper(events.native_choice_original(b"EventPSel"), True, synthetic=True)
        for name, proto in selected.items():
            (self.root/(name+".luac")).write_bytes(travel.lua.write(header[:-1]+bytes([len(proto.upvalues)]), proto))
        prefix = fixtures.CHOICE_HARNESS.split("local tests=0")[0]
        harness = self.root / "protected-travel.lua"
        harness.write_text(prefix + PROTECTED_TRAVEL_HARNESS)
        run = subprocess.run([os.environ["PLA_LUA53"], str(harness), str(self.root)],
                             check=True, capture_output=True, text=True)
        self.assertIn("protected travel passed", run.stdout)


PROTECTED_TRAVEL_HARNESS = r'''
for _, native in ipairs({false,true}) do
  local s,h=fixture(native)
  s.env.Global.GetSaveSystem=function()
    return {EventWork=function()return {GetEventWork=function(_,key)
      if key=="WPHA_STORY" then return 100000 end
      return 5
    end}end}
  end
  s.mod.MessageCommand.ChrMsg=function()end
  s.mod.MessageCommand.MsgClose=function()s.message=false end
  local after=s.load("after")
  debug.setupvalue(after,3,{PlannerCommandUtility={plc_GetZukanProgressValue=function()return 100 end}})
  local object={m_targetID="professor",MakeEventResult=function(_,n)return n end,
                FinishEventStay=function()return 999 end}
  local result
  local co=coroutine.create(function()result=after(object)end)
  local ok,err=coroutine.resume(co);check(ok,err)
  check(coroutine.status(co)=="suspended" and s.shown,"travel auto-selected during skip")
  local count=0
  for _ in pairs(s.menu.items) do count=count+1 end
  check(count==4,"missing travel option")
  s.menu.result=4;s.menu.ended=true
  ok,err=coroutine.resume(co);check(ok,err)
  check(coroutine.status(co)=="dead" and result==4,"travel selection lost")
  check(h:IsSkip()==native,"scene skip did not resume")
end
print("protected travel passed")
'''


if __name__ == "__main__":
    unittest.main()
