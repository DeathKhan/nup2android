# Arceus disposable save fixtures

This local test tool uses pinned PKHeX.Core 26.10.18 and .NET 10. It reads a
provided Legends: Arceus save, generates separate disposable fixtures, and checks
that the source SHA-256 is unchanged. It does not install a save or control a
device. No game saves or binaries belong in this directory.

From the outer checkout root:

```sh
dotnet restore nxnative/scripts/arceus_fixtures/ArceusFixtures.csproj --locked-mode
dotnet build nxnative/scripts/arceus_fixtures/ArceusFixtures.csproj -c Release --no-restore
dotnet dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll inspect /path/to/main
dotnet dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll /path/to/main /new/fixture/directory
dotnet dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll /path/to/main /new/quest-fixture/directory --quests
dotnet dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll /path/to/main /new/pasture-fixture/directory --pastures --english
```

Use the installed `dotnet` executable; on the Arch project host it is
`~/.dotnet/dotnet`. Build intermediates, restored project assets and compiled
outputs stay under the outer checkout's `dist/arceus-fixtures-tool/`.
The checked-in package lock pins the dependency graph. Put disposable save
fixtures in the task's dated `~/AgentOutput/` scratch directory. Output must be
new or empty; existing files and symbolic-link output directories are refused.

The normal set contains three Bagin cases (10,000 money/30 upgrades, 4,999/30,
and 10,000/39), an evolution fixture requiring Quilava in party slot 0, and a
fixture with both external-save flags false. The evolution fixture raises that
Quilava to level 36. All modes except the exact respawn continuation disable autosave. Fixtures preserve coordinates and
record their source/output hashes, changed block IDs, party checksums and key
values in `manifest.json`. The inspector reports those values without writing.
`dump-blocks <main> <new.json>` writes a complete local JSON diagnostic and
checks the source hash afterward; that diagnostic contains save data.

The quest set is synthetic. `earlygame-no-links` requires a source before
WPHA_STORY 100000. `postgame-predicate-no-links` changes only that story value,
the external-save flags and autosave; it is **not a coherent completed-story
save** and is intended to inspect condition predicates. `quest66-journal`
requires unopened Request 66 and changes only its authored phase to 20 plus
autosave; it is for journal rendering, with the original rank/story unchanged.
The original source used during development had story phase 27020; the tool
accepts other early phases and reports their actual value. These fixtures do not
prove all quest progression or save legality. Use isolated test sessions and
restore the preserved original afterward.


The pasture fixture authors only pastures 1 and 2 using cloned valid specimens
from the source. It requires at least six distinct Hisui species. Pasture 1
("QA Pasture") has 13 occupied slots, gaps, deliberately descending Pokédex
numbers, duplicate species with different nicknames for stable-order checks,
and a name order different from its Pokédex order. Pasture 2 ("Keep Order")
contains five sentinels. The remaining pastures and the entire party retain
their original bytes. Source story, quest flags and location are preserved.
The optional `--english` flag sets language 2 only in newly created fixtures;
omit it to preserve the source language. It also works with the other fixture modes except mythical replay and respawn continuation, which
preserve source language and reject the flag.

`inspect-pastures <main>` emits JSON for all 32 pastures and all six party
slots, including species, form, nickname, Hisui number, checksum, alpha/shiny
flags, encryption constant and SHA-256 fingerprints of each complete decrypted
and encrypted record. Pasture indices and slot indices are zero-based. The
output includes a raw encrypted hash for each pasture and for the entire party
block. Pasture creation also writes `pastures-before.json` automatically.

After testing one selected pasture and manually saving, compare the untouched
fixture with the captured test save:

```sh
dotnet dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll compare-pastures /fixture/pastures/main /captured/main 0 > /new/comparison.json
```

The comparator requires every pasture's complete encrypted and decrypted record
multiset to match, all unselected pastures to remain byte exact, the party to
remain byte exact, and every occupied record checksum to be valid. It returns
nonzero if a preservation check fails. It lists the selected pasture's final
slot order for comparison with the requested sort or compaction. A runtime
save can legitimately update unrelated clock/location blocks; those are not
part of this Pokémon preservation check. Search navigation should leave the
selected pasture byte exact too (`changedBoxes` must be empty).

Start each sort, compaction and search scenario from the original disposable
fixture so that a previous action cannot mask an incorrect order. For stable
ties, follow the QA nicknames of each duplicate species. After compaction,
the nonempty nickname sequence must be QA-01 through QA-13. Test search with
matches spanning pastures, wrapping past the last match, and no matches.

The route mode is `<source main> <new directory> --position MAP X HEIGHT Z`.
It writes `positioned/main`, changes only the authored map/coordinates and
autosave preference, and preserves Pokémon and quest flags. Map identifiers
must begin with `ha_area` followed by two digits (an authored suffix is
allowed). Use coordinates established from an actual game route or authored
scene; the tool does not validate collision or ground height.

The coherent mythical replay mode is:

~~~sh
dotnet dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll /completed-story/accepted-requests/main /new/replay-directory --mythical-replay
~~~

It requires story phase at least 100000, the existing postgame-completion flag,
and both Requests 92/93 already accepted (phase at least 10). It preserves story
completion. The output is mythical-replay/main. It restores the two request
phases to 10; clears the two external-save flags, Shaymin/Darkrai spawn flags,
Shaymin flower flag and Darkrai clothing-reward flag; and removes Gracidea
(item 466) from the key-item pouch so the original award path runs. Other
inventory entries retain their slots, counts and favorite flags. The normal
disposable-fixture autosave-off preference still applies.

Replay preserves source language, map, exact coordinates, all party and
pasture record bytes, and every other save block except the two caught-in-wild bytes described below. Creation verifies those
invariants after serializing and reopening the save and rejects unexpected
changes before writing output. Use an English source for English UI checks;
the English flag cannot change a replay source's language. Existing Shaymin
and Darkrai are retained and counted before/after. The tool clears only form-0
CaughtInWildFlags for species 491/492 in the Pokédex statistics block. It
preserves seen/obtained flags, research tasks, research totals, other forms and
all other Pokédex bytes. The original spawn placement rejects a species whose
caught-in-wild flags are nonzero; resetting quest phases alone is insufficient
for a completed-source replay. The no-respawn flags remain unchanged.

This mode tests a fresh encounter on an existing collection. A later legitimate
capture will set its caught-in-wild flag again; the existing specimens do not
need to be removed.

The inspect command now includes a mythical object with both quest phases,
postgame state, all six quest flags, both no-respawn flags, the two form-0 capture
gates with exact offsets, Gracidea count, Shaymin/Darkrai counts and hashes
of the entire party and pasture record blocks. The top-level inspector and per-fixture manifest also report the numeric save
language. The manifest records this before/after information and exact changed-block IDs. The generated
pastures-before.json contains per-record fingerprints for runtime comparisons.
For dialogue-only testing, compare-pastures must report all preservation
checks true and changedBoxes empty; inspect any intentional capture separately.

The corrected grounded English replay changed only blocks 02168706 (two
caught-in-wild bytes), 4CE4CDEF (Darkrai clothing), 59A4D0C3 (key items), and
7BD58B63 (Shaymin flowers). Both phases were already 10; the other flags were
false. Gracidea changed from 1 to 0, and one existing Shaymin and one existing
Darkrai remained. These are observed results for that source, not assumptions
made by the tool.

To continue a legitimately advanced replay without resetting its progress:

~~~sh
dotnet dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll /accepted-progress/main /new/continuation-directory --mythical-respawn
~~~

This writes mythical-respawn/main and changes only two bytes of Pokédex block
02168706: Darkrai form-0 CaughtInWildFlags at 16A0E and Shaymin form-0 at 16A26.
It preserves every other block and every other Pokédex byte, including the
quest phases, spawn/flower flags, key items, no-respawn flags, all Pokémon
records, research, language, exact location and autosave preference. It
requires completed story and both requests accepted. Reapplying it is
idempotent. The output is checked after serialization; the original is never
overwritten.

The six optional tests in dm/tools/tests/test_pla_mythical_fixtures.py use
LA_FIXTURE_SOURCE, LA_FIXTURE_TOOL and LA_DOTNET to verify real PKHeX
reserialization, exact byte preservation, full replay, idempotence and
rejection of overwrites/language changes. LA_ORIGINAL_MAIN plus Unicorn
executes the stock PLA 1.1.1 capture-gate evaluator for both species with zero,
one and all-bits-set capture flags. Generated test fixtures remain under the
worktree's dist/validation and are removed afterward.
