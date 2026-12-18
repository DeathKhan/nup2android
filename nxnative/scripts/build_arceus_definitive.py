#!/usr/bin/env python3
"""Build Arceus Definitive Edition's native main and RomFS overlay from 1.1.1.

Run with the existing rewriter Python environment (Capstone 5 and lz4).
The input is an extracted v262144 directory containing ExeFS/main and the
complete merged RomFS. Output is a new directory below this checkout's dist/.
This builds local artifacts only; it does not install them or edit a save.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# --check and imports must not create __pycache__ beside source files.
sys.dont_write_bytecode = True
NX = Path(__file__).resolve().parents[1]
PROJECT = NX.parent
DIST = PROJECT / "dist"
TOOLS = NX / "dm/tools"
TITLE = "01001F5010DFA000"
PROFILE = NX / "dm/games" / TITLE
BUILD_ID = "aee8f150dda1b5a838806e1a5ea6827a"
MAIN_SHA256 = "89fa2d715e13a1c311a47ee02b3cc858ccf72a2086ab9704a08a2ddc1b90f7d9"
EVOLUTION = "bin/demo/sequence/sd9110_evolution.bseq"
EVOLUTION_SHA256 = "ed84f49eadc05431f2ca6e8ddbf02f1df436dd2a6127aaa34a9dd9da20afdb33"
PLAYER = "bin/haxe/release/field/field_player_script.blua"
PLAYER_SHA256 = "36c280aab15b5bf98db198b4e01957c4f5a4079d58dd524446f629485dd17e3f"
PLAYER_OUTPUT_SHA256 = "60bf1035a7645b331a96cc795fca76e2d658fb1bfed6a29f00fa7795e6e82b66"
CONTROLS_OUTPUT_SHA256 = "956a533f700ab38cf993736ab5ca28d480d4c428cb3756edf03d783a35bb16de"
HELPERS = (
    "patches.py", "cutscene_patches.py", "credits_patches.py",
    "evolution_result_patches.py", "favorites_patches.py",
    "patch_event_skip.py", "patch_definitive_scripts.py",
    "patch_player_script.py", "patch_ride_throw.py", "lua53io.py",
    "research_shortcut_patches.py", "research_shortcut_aarch64.S", "patch_research_shortcut.py",
    "pasture_patches.py", "pasture_native.c", "pasture_native.S", "pasture_code.py",
    "generate_pasture_code.py", "patch_pasture_text.py", "patch_battle_help.py", "patch_direct_travel.py",
    "direct_travel_patches.py", "direct_travel_aarch64.S",
    "direct_travel_code.py", "generate_direct_travel_code.py",
    "map_picker_patches.py", "map_picker_hooks.S", "map_picker_code.py",
    "generate_map_picker_code.py",
    "controls_patches.py", "controls_hooks.S", "patch_controls_script.py",
    "mount_qol_patches.py", "mount_qol_hooks.S", "mount_qol_code.py", "generate_mount_qol_code.py",
)
OPTIONS_FILE = "definitive_options.tsv"
TABLES = ("game.tsv", "android.tsv", "frame_counters.tsv", "timing_fixes.tsv", OPTIONS_FILE)
MIN_FREE = 20 * 1024**3

# The edition's opinionated changes, each a boolean: the profile's definitive_options.tsv ("name<TAB>1|0" lines, every
# option listed) is the default, --option name=0|1 overrides it for one build. Each option turns its native hooks (the
# DM_PLA_* switches the rewriter reads) and its RomFS overlays on or off together. Fixes are not options: 60 fps timing,
# the self-satchel, the moving Wyrdeer throw and the battle control help text are always built.
OPTIONS = {
    "cutscene_skip": ("DM_PLA_CUTSCENE_SKIP",),        # scene, evolution-result and credits skips + event-script skip overlays
    "favorites": ("DM_PLA_FAVORITES",),                # field throw items filtered to carried favorites when any exist
    "research_shortcut": ("DM_PLA_RESEARCH_SHORTCUT",),  # party/pasture View research + its menu labels
    "pastures": ("DM_PLA_PASTURES",),                  # selected-pasture sort, compaction, next search match + labels
    "direct_travel": ("DM_PLA_DIRECT_TRAVEL", "DM_PLA_MAP_PICKER_LAYOUT"),  # field-to-field travel + its map dialog
    "controls": ("DM_PLA_CONTROLS",),                  # sprint hold/toggle bindings, Dash hints, preferred ground mount
    "bag_price_cap": (),                               # Bagin's satchel prices capped at --bag-price-cap
    "mythical_requests": (),                           # the two mythical requests without other games' saves
    "sea_clue": (),                                    # the Sea's Legend clue in the English journal
}


def load_options(overrides: list[str]) -> dict[str, bool]:
    options = {}
    for number, line in enumerate((PROFILE / OPTIONS_FILE).read_text().splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, value = line.partition("\t")
        if name not in OPTIONS or value.strip() not in ("0", "1") or name in options:
            raise ValueError(f"{OPTIONS_FILE}:{number}: expected one 'name<TAB>0|1' line per option of {sorted(OPTIONS)}")
        options[name] = value.strip() == "1"
    if options.keys() != OPTIONS.keys():
        raise ValueError(f"{OPTIONS_FILE} must list every option; missing {sorted(OPTIONS.keys() - options.keys())}")
    for item in overrides:
        name, _, value = item.partition("=")
        if name not in OPTIONS or value not in ("0", "1"):
            raise ValueError(f"--option {item!r}: expected name=0|1 with name one of {sorted(OPTIONS)}")
        options[name] = value == "1"
    return options


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_output(output: Path) -> Path:
    # Reject aliases as well as paths outside the project's build directory.
    lexical = Path(os.path.abspath(output.expanduser()))
    if lexical == DIST or DIST not in lexical.parents:
        raise ValueError(f"Output must be a directory below {DIST}")
    for parent in (lexical, *lexical.parents):
        if parent.is_symlink():
            raise ValueError(f"Output path contains a symlink: {parent}")
        if parent == DIST:
            break
    if lexical.exists() and (not lexical.is_dir() or any(lexical.iterdir())):
        raise ValueError(f"Output is occupied; choose a new or empty directory: {lexical}")
    return lexical


def build_environment(jobs: int, options: dict[str, bool]) -> dict[str, str]:
    # Never inherit diagnostic rewrites, extra patches or alternate profiles.
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("DM_", "RT_", "PYTHON"))}
    env.update({
        "DM_GAME": str(PROFILE),
        "DM_TARGET": "android",
        "DM_REWRITE_J": str(jobs),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
    })
    for name, switches in OPTIONS.items():
        env.update({switch: "1" if options[name] else "0" for switch in switches})
    return env


def load_patchers():
    sys.path.insert(0, str(PROFILE))
    try:
        return (importlib.import_module("patch_event_skip"),
                importlib.import_module("patch_definitive_scripts"))
    finally:
        sys.path.pop(0)


def inventory_overlays(romfs: Path, research_on: bool = True, pasture_on: bool = True) -> dict[str, bytes]:
    """Compose research's reserved label before appending pasture-only actions (each only when its option is on)."""
    if not (research_on or pasture_on):
        return {}
    sys.path.insert(0, str(PROFILE))
    try:
        research = importlib.import_module("patch_research_shortcut")
        pasture = importlib.import_module("patch_pasture_text")
        if research.LANGUAGES != pasture.LANGUAGES:
            raise ValueError("Research and pasture inventory language coverage differs")
        outputs = {}
        for language in research.LANGUAGES:
            messages_path, labels_path = research.inventory_paths(language)
            original = (romfs / messages_path).read_bytes()
            labels = (romfs / labels_path).read_bytes()
            data = research.patch_inventory_labels(original, labels, language=language) if research_on else original
            if pasture_on:
                data, labels = pasture.patch_inventory_labels(data, labels, language=language)
            outputs.update({messages_path: data, labels_path: labels})
        return outputs
    finally:
        sys.path.pop(0)



def battle_help_overlays(romfs: Path) -> dict[str, bytes]:
    """Validate all four English sources; return the two changed DAT assets."""
    sys.path.insert(0, str(PROFILE))
    try:
        battle = importlib.import_module("patch_battle_help")
        outputs = {}
        for bank in battle.TEXT_REPLACEMENTS:
            prefix = battle.ROOT + bank
            outputs[prefix + ".dat"] = battle.patch_messages(
                bank, (romfs / (prefix + ".dat")).read_bytes(),
                (romfs / (prefix + ".tbl")).read_bytes())
        return outputs
    finally:
        sys.path.pop(0)


def travel_overlays(romfs: Path) -> dict[str, bytes]:
    sys.path.insert(0, str(PROFILE))
    try:
        travel = importlib.import_module("patch_direct_travel")
        events = importlib.import_module("patch_event_skip")
        outputs = travel.build_overlays(romfs)
        outputs[travel.SCRIPT], count = events.patch_choices(outputs[travel.SCRIPT])
        if not count:
            raise ValueError("Travel report is missing explicit-choice protection")
        return outputs
    finally:
        sys.path.pop(0)



def additional_overlays(romfs: Path, options: dict[str, bool]) -> dict[str, bytes]:
    outputs = {}
    banks = (inventory_overlays(romfs, options["research_shortcut"], options["pastures"]),
             battle_help_overlays(romfs), travel_overlays(romfs) if options["direct_travel"] else {})
    for bank in banks:
        conflicts = outputs.keys() & bank.keys()
        if conflicts:
            raise ValueError("Overlapping additional overlays: " + ", ".join(sorted(conflicts)))
        outputs.update(bank)
    return outputs


def write_additional_overlays(romfs: Path, overlay: Path, outputs: dict[str, bytes]) -> None:
    # Event-skip has already emitted the report. Replace only that exact known
    # intermediate with travel + the same choice protection, never a foreign edit.
    report = "bin/haxe/release/event/advresult.blua"
    events, _ = load_patchers()
    expected_report, _ = events.patch_choices((romfs / report).read_bytes())
    for relative in outputs:
        target = overlay / relative
        if target.exists() and (relative != report or target.read_bytes() != expected_report):
            raise ValueError("Unexpected existing text overlay: " + relative)
    for relative, data in outputs.items():
        target = overlay / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def source_snapshot() -> dict[Path, str]:
    # The native rewriter loads every registered patches.py. Snapshot them and
    # its tool modules before starting; only dependencies actually stamped by
    # the rewriter, plus these additional profile dependencies, enter manifest.
    paths = set(TOOLS.glob("*.py"))
    paths.update((NX / "dm/games").glob("*/patches.py"))
    paths.update(PROFILE / name for name in (*HELPERS, *TABLES))
    optional = PROFILE / "frame_counters_on.tsv"
    if optional.exists():
        paths.add(optional)
    paths.add(Path(__file__).resolve())
    return {path.resolve(): sha256(path) for path in sorted(paths)}


def preflight(args):
    output = check_output(args.output)
    options = args.options
    if options["bag_price_cap"] and not 100 <= args.bag_price_cap <= 1_000_000:
        raise ValueError("Bag price cap must be from 100 to 1000000")
    if not 1 <= args.jobs <= 256:
        raise ValueError("--jobs must be from 1 to 256")
    extract = args.extract.expanduser().resolve()
    main, romfs = extract / "ExeFS/main", extract / "RomFS"
    if sha256(main) != MAIN_SHA256:
        raise ValueError("ExeFS/main is not the verified unmodified Arceus 1.1.1 NSO")
    with main.open("rb") as stream:
        header = stream.read(0x60)
    if header[:4] != b"NSO0" or header[0x40:0x50].hex() != BUILD_ID:
        raise ValueError("Unsupported main NSO build ID")
    if sha256(romfs / PLAYER) != PLAYER_SHA256:
        raise ValueError("Player script is not the verified unmodified 1.1.1 asset")
    if sha256(romfs / EVOLUTION) != EVOLUTION_SHA256:
        raise ValueError("Evolution sequence is not the verified unmodified 1.1.1 asset")
    sys.path.insert(0, str(PROFILE))
    try:
        # Timing and throw changes leave these two guarded code blocks intact.
        controls = importlib.import_module("patch_controls_script")
        controls.patch((romfs / PLAYER).read_bytes())
    finally:
        sys.path.pop(0)
    events, qol = load_patchers()
    # Validate every overlay transform before launching the expensive rewrite.
    inputs = {main, romfs / PLAYER, romfs / EVOLUTION}
    if options["cutscene_skip"]:
        _, scenes = events.patch_event_list((romfs / events.EVENT_LIST).read_bytes())
        inputs.add(romfs / events.EVENT_LIST)
    else:
        scenes = []
    if options["bag_price_cap"]:
        inputs.add(romfs / qol.BAG)
    if options["mythical_requests"]:
        inputs.add(romfs / qol.QUESTS)
    if options["sea_clue"]:
        inputs.update((romfs / qol.MESSAGES, romfs / qol.LABELS))
    choices = 0
    for scene in scenes:
        source = romfs / events.SCRIPTS / (scene.lower() + ".blua")
        _, count = events.patch_choices(source.read_bytes())
        choices += bool(count)
        inputs.add(source)
    qol.build_overlays(romfs, bag_price_cap=args.bag_price_cap if options["bag_price_cap"] else 0,
                       mythical_requests=options["mythical_requests"],
                       sea_clue=options["sea_clue"])
    inventory = inventory_overlays(romfs, options["research_shortcut"], options["pastures"])
    inputs.update(romfs / name for name in inventory)
    travel = travel_overlays(romfs) if options["direct_travel"] else {}
    inputs.update(romfs / name for name in travel)
    battle_help = battle_help_overlays(romfs)
    inputs.update(romfs / name for name in battle_help)
    inputs.update((romfs / name).with_suffix(".tbl") for name in battle_help)
    env = build_environment(args.jobs, options)
    python = shutil.which(str(args.python))
    if python is None:
        raise ValueError(f"Python interpreter not found: {args.python}")
    # Preserve a venv's executable path; resolving its symlink loses that venv.
    python = os.path.abspath(python)
    probe = subprocess.run(
        [python, "-B", "-c",
         "import capstone,lz4.block,json,sys,importlib.metadata as m; "
         "assert capstone.cs_version()[0]==5, 'Capstone 5.x required'; "
         "print(json.dumps(dict(python=sys.version,capstone=capstone.__version__,"
         "lz4=m.version('lz4'))))"],
        cwd=NX, env=env, text=True, capture_output=True)
    if probe.returncode:
        raise ValueError("Rewriter Python requires Capstone 5 and lz4: " + probe.stderr.strip())
    existing = output.parent
    while not existing.exists():
        existing = existing.parent
    free = shutil.disk_usage(existing).free
    if free < MIN_FREE:
        raise ValueError(f"Only {free / 1024**3:.1f} GiB free; at least 20 GiB required")
    return {
        "extract": extract, "main": main, "romfs": romfs, "output": output,
        "inputs": {path: sha256(path) for path in sorted(inputs)},
        "code": source_snapshot(), "python": python, "env": env,
        "versions": json.loads(probe.stdout), "scenes": len(scenes),
        "event_scripts": choices, "free_bytes_before": free,
    }


def extend_build_sources(record: Path, before: dict[Path, str]) -> dict[Path, str]:
    dependencies = {}
    for line in record.read_text().splitlines():
        digest, separator, relative = line.partition("  ")
        if not separator:
            raise ValueError("Malformed native build_src.sha256")
        path = (TOOLS / relative).resolve()
        if before.get(path) != digest or sha256(path) != digest:
            raise ValueError(f"Native source changed during the build: {path}")
        dependencies[path] = digest
    extra = [PROFILE / name for name in (*HELPERS, *TABLES)]
    if PROFILE / "frame_counters_on.tsv" in before:
        extra.append(PROFILE / "frame_counters_on.tsv")
    extra.append(Path(__file__).resolve())
    for path in extra:
        path = path.resolve()
        if sha256(path) != before[path]:
            raise ValueError(f"Source changed during the build: {path}")
        dependencies[path] = before[path]
    # Profile helpers and timing tables lie under dm/, so porter.host's existing
    # stale_sources checker notices them. The builder is also recorded here and
    # in the manifest (the generic checker ignores paths outside dm/).
    record.write_text("".join(
        f"{digest}  {os.path.relpath(path, TOOLS)}\n"
        for path, digest in sorted(dependencies.items())))
    return dependencies


def build(args, plan):
    output = check_output(plan["output"])
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".arceus-definitive-", dir=output.parent))
    commands = []
    try:
        native, overlay, logs = stage / "main", stage / "overlay", stage / "logs"
        logs.mkdir()

        def run(label, script, *arguments):
            command = [plan["python"], "-B", str(script), *(str(a) for a in arguments)]
            commands.append([part.replace(str(stage), "<output>") for part in command])
            print(f"Building {label}...", flush=True)
            log = logs / (label + ".log")
            with log.open("w") as stream:
                result = subprocess.run(command, cwd=NX, env=plan["env"],
                                        stdout=stream, stderr=subprocess.STDOUT)
            if result.returncode:
                raise ValueError(f"{label} failed ({result.returncode}):\n" +
                                 log.read_text(errors="replace")[-8000:])

        # A direct invocation always rewrites, even when upstream caches would
        # miss an imported game helper changing.
        run("native", TOOLS / "patch_nso.py", plan["main"], native, "main")
        options = args.options
        if options["cutscene_skip"]:
            run("event-skip", PROFILE / "patch_event_skip.py", plan["romfs"], overlay)
        qol_args = ["--bag-price-cap", args.bag_price_cap if options["bag_price_cap"] else 0]
        if not options["mythical_requests"]:
            qol_args.append("--keep-mythical-save-gates")
        if not options["sea_clue"]:
            qol_args.append("--no-sea-clue")
        run("quality-of-life", PROFILE / "patch_definitive_scripts.py",
            plan["romfs"], overlay, *qol_args)
        text_outputs = additional_overlays(plan["romfs"], options)
        write_additional_overlays(plan["romfs"], overlay, text_outputs)
        intermediate = stage / "player-timing.blua"
        run("player-timing", PROFILE / "patch_player_script.py",
            plan["romfs"] / PLAYER, intermediate)
        player_target = overlay / PLAYER
        if player_target.exists():
            raise ValueError("Another overlay unexpectedly changed the player script")
        player_target.parent.mkdir(parents=True, exist_ok=True)
        run("wyrdeer-throw", PROFILE / "patch_ride_throw.py", intermediate, player_target)
        intermediate.unlink()
        if sha256(player_target) != PLAYER_OUTPUT_SHA256:
            raise ValueError("Player overlay differs from the verified Wyrdeer/timing baseline")
        if options["controls"]:
            run("player-controls", PROFILE / "patch_controls_script.py", player_target, intermediate)
            intermediate.replace(player_target)
            if sha256(player_target) != CONTROLS_OUTPUT_SHA256:
                raise ValueError("Player controls overlay differs from the verified composition")

        if not (native / "main.patched.bin").is_file():
            raise ValueError("Native rewrite did not produce main.patched.bin")
        dependencies = extend_build_sources(native / "build_src.sha256", plan["code"])
        for path, digest in plan["inputs"].items():
            if sha256(path) != digest:
                raise ValueError(f"Game input changed during the build: {path}")
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT, capture_output=True, text=True, check=True
        ).stdout.strip()
        manifest = {
            "format": "arceus-definitive-build-v1", "title_id": TITLE,
            "game_version": "1.1.1", "title_version": 262144, "build_id": BUILD_ID,
            "target": "android", "git_revision": revision,
            "options": options,
            "features": {
                "cutscene_skip": options["cutscene_skip"], "evolution_result_acknowledgement": options["cutscene_skip"],
                "credits_skip": options["cutscene_skip"], "favorites_only_when_available": options["favorites"],
                "bag_price_cap": args.bag_price_cap if options["bag_price_cap"] else 0,
                "mythical_requests_without_external_saves": options["mythical_requests"],
                "sea_legend_english_clue": options["sea_clue"],
                "player_timing": True, "wyrdeer_throw": True,
                "research_shortcut_party_and_pastures": options["research_shortcut"],
                "selected_pasture_sort_compact_search": options["pastures"],
                "inventory_action_labels_all_languages": options["research_shortcut"] or options["pastures"],
                "new_inventory_actions_use_english_fallback": options["research_shortcut"] or options["pastures"],
                "battle_control_help_english": True,
                "configurable_sprint_hold_toggle": options["controls"],
                "preferred_ground_mount": options["controls"],
                "direct_region_travel_after_reporting": options["direct_travel"],
                "map_travel_dialog_left": options["direct_travel"],
            },
            "event_scenes": plan["scenes"], "event_scripts": plan["event_scripts"],
            "source_root": str(plan["extract"]), "python_executable": plan["python"],
            "tool_versions": plan["versions"],
            "build_environment": {k: v for k, v in plan["env"].items()
                                  if k.startswith(("DM_", "RT_", "PYTHON"))},
            "environment_policy": "Inherited DM_*, RT_* and PYTHON* variables are cleared before explicit build settings.",
            "commands": commands,
            "source_assets": {str(p.relative_to(plan["extract"])): h
                              for p, h in sorted(plan["inputs"].items())},
            "build_sources": {str(p.relative_to(PROJECT)): h
                              for p, h in sorted(dependencies.items())},
            # The manifest itself is excluded to avoid a self-referential hash.
            "outputs": {str(p.relative_to(stage)): sha256(p)
                        for p in sorted(stage.rglob("*")) if p.is_file()},
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        check_output(output)  # Check again before publishing; never replace a mod.
        stage.rename(output)
        print(f"Built {output}\nManifest: {output / 'manifest.json'}")
        return manifest
    finally:
        # Only this invocation's private staging directory is ever removed.
        if stage.exists():
            shutil.rmtree(stage)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, required=True,
                        help="1.1.1 extraction containing ExeFS/main and merged RomFS")
    parser.add_argument("--output", type=Path, default=DIST / "arceus-definitive-bundle")
    parser.add_argument("--python", default=sys.executable, help="Rewriter Python with Capstone 5 and lz4")
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--bag-price-cap", type=int, default=5000)
    parser.add_argument("--option", action="append", default=[], metavar="NAME=0|1",
                        help=f"Override one of {OPTIONS_FILE}'s options for this build: " + ", ".join(OPTIONS))
    # Older spellings of three options
    parser.add_argument("--keep-mythical-save-gates", action="store_true", help="= --option mythical_requests=0")
    parser.add_argument("--no-sea-clue", action="store_true", help="= --option sea_clue=0")
    parser.add_argument("--keep-all-throw-items", action="store_true", help="= --option favorites=0")
    parser.add_argument("--check", action="store_true",
                        help="Validate all inputs and tools without creating any files")
    args = parser.parse_args(argv)
    try:
        args.options = load_options(args.option + [
            item for flag, item in ((args.keep_mythical_save_gates, "mythical_requests=0"),
                                    (args.no_sea_clue, "sea_clue=0"), (args.keep_all_throw_items, "favorites=0")) if flag])
        print("Options: " + ", ".join(f"{k}={int(v)}" for k, v in args.options.items()), flush=True)
        plan = preflight(args)
        print(f"Validated 1.1.1: {plan['scenes']} scenes, "
              f"{plan['event_scripts']} patched event scripts; "
              f"{plan['free_bytes_before'] / 1024**3:.1f} GiB free.", flush=True)
        if not args.check:
            build(args, plan)
    except (OSError, ValueError, AssertionError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
