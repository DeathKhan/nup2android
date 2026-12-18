using PKHeX.Core;
using System.Security.Cryptography;
using System.Text.Json;

static string Fingerprint(ReadOnlySpan<byte> bytes) => Convert.ToHexString(SHA256.HashData(bytes));
static PokemonFingerprint InspectPokemon(PA8 p, ReadOnlySpan<byte> encrypted, int slot, int length) => new(
    slot, p.Species, p.Form, p.Nickname, p.PersonalInfo.DexIndexHisui, p.ChecksumValid, p.Checksum,
    p.IsAlpha, p.IsShiny, p.EncryptionConstant, Fingerprint(p.Data[..length]), Fingerprint(encrypted));
static PastureInspection InspectPastures(string inputPath)
{
    var path = Path.GetFullPath(inputPath); var data = File.ReadAllBytes(path); var hash = Fingerprint(data);
    var s = new SAV8LA(data.ToArray());
    var boxes = Enumerable.Range(0, s.BoxCount).Select(box =>
    {
        var records = Enumerable.Range(0, s.BoxSlotCount).Select(slot => InspectPokemon((PA8)s.GetBoxSlotAtIndex(box, slot), s.BoxInfo.Data.Slice(s.GetBoxSlotOffset(box, slot), s.SIZE_BOXSLOT), slot, s.SIZE_STORED)).ToArray();
        return new PastureFingerprint(box, s.GetBoxName(box), Fingerprint(s.BoxInfo.Data.Slice(s.GetBoxOffset(box), s.SIZE_BOXSLOT * s.BoxSlotCount)), records);
    }).ToArray();
    var party = Enumerable.Range(0, 6).Select(slot => InspectPokemon((PA8)s.GetPartySlotAtIndex(slot), s.PartyInfo.Data.Slice(s.GetPartyOffset(slot), s.SIZE_PARTY), slot, s.SIZE_PARTY)).ToArray();
    if (Fingerprint(File.ReadAllBytes(path)) != hash) throw new InvalidDataException("Inspected source changed");
    return new(path, hash, s.Language, s.SIZE_BOXSLOT, boxes, s.PartyCount, Fingerprint(s.PartyInfo.Data), party);
}
if (args.Length == 2 && args[0] == "inspect-pastures")
{
    Console.WriteLine(JsonSerializer.Serialize(InspectPastures(args[1]), new JsonSerializerOptions { WriteIndented = true }));
    return;
}
if (args.Length == 4 && args[0] == "compare-pastures")
{
    var before = InspectPastures(args[1]); var after = InspectPastures(args[2]);
    var selected = int.Parse(args[3], System.Globalization.CultureInfo.InvariantCulture);
    if (selected < 0 || selected >= before.Boxes.Length || before.Boxes.Length != after.Boxes.Length) throw new ArgumentException("Invalid selected pasture index");
    bool Multiset(PokemonFingerprint[] a, PokemonFingerprint[] b, bool decrypted) => a.Select(p => decrypted ? p.DecryptedSha256 : p.EncryptedSha256).Order().SequenceEqual(b.Select(p => decrypted ? p.DecryptedSha256 : p.EncryptedSha256).Order());
    var allBoxMultisetsPreserved = before.Boxes.Zip(after.Boxes).All(pair => Multiset(pair.First.Slots, pair.Second.Slots, true) && Multiset(pair.First.Slots, pair.Second.Slots, false));
    var otherBoxesByteExact = before.Boxes.Zip(after.Boxes).Where(pair => pair.First.Box != selected).All(pair => pair.First.EncryptedSha256 == pair.Second.EncryptedSha256);
    var partyByteExact = before.PartyRawSha256 == after.PartyRawSha256 && before.PartyCount == after.PartyCount;
    var checksumsValid = after.Boxes.SelectMany(b => b.Slots).Concat(after.PartySlots.Take(after.PartyCount)).Where(p => p.Species != 0).All(p => p.ChecksumValid);
    var changedBoxes = before.Boxes.Zip(after.Boxes).Where(pair => pair.First.EncryptedSha256 != pair.Second.EncryptedSha256).Select(pair => pair.First.Box).ToArray();
    var result = new { before = before.Path, after = after.Path, selectedBox = selected, allBoxMultisetsPreserved, otherBoxesByteExact, partyByteExact, checksumsValid, changedBoxes, selectedOrder = after.Boxes[selected].Slots.Select(p => new { p.Slot, p.Species, p.Nickname, p.HisuiDex, p.DecryptedSha256 }).ToArray() };
    Console.WriteLine(JsonSerializer.Serialize(result, new JsonSerializerOptions { WriteIndented = true }));
    Environment.ExitCode = allBoxMultisetsPreserved && otherBoxesByteExact && partyByteExact && checksumsValid ? 0 : 1;
    return;
}
var englishMode = args.Contains("--english");
if (englishMode) args = args.Where(a => a != "--english").ToArray();

if (args.Length == 1 && args[0] is "--help" or "-h")
{
    Console.WriteLine("Usage: <source main> <new fixture directory> [--quests | --pastures | --mythical-replay | --mythical-respawn | --position MAP X HEIGHT Z] [--english] | inspect <main> | inspect-pastures <main> | compare-pastures <before main> <after main> <selected box index> | dump-blocks <main> <new json>");
    return;
}
if (args.Length == 3 && args[0] == "dump-blocks")
{
    var data = File.ReadAllBytes(args[1]); var hash = Convert.ToHexString(SHA256.HashData(data)); var sav = new SAV8LA(data.ToArray());
    if (File.Exists(args[2])) throw new IOException("Refusing overwrite");
    using (var output = new StreamWriter(new FileStream(args[2], FileMode.CreateNew, FileAccess.Write)))
        output.Write(JsonSerializer.Serialize(sav.AllBlocks.Select(b => new { key = b.Key, type = b.Type.ToString(), value = b.HasValue() ? b.GetValue() : null, data = Convert.ToBase64String(b.Data) })));
    if (Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(args[1]))) != hash) throw new InvalidDataException("Inspected source changed");
    return;
}
if (args.Length == 2 && args[0] == "inspect")
{
    var inspected = Path.GetFullPath(args[1]);
    var bytes = File.ReadAllBytes(inspected);
    var hash = Convert.ToHexString(SHA256.HashData(bytes));
    var sav = new SAV8LA(bytes.ToArray());
    var names = new[] { "WPHA_STORY", "WEVE_SUB066_CLEAR_NPC_TALK", "FSYS_SAVEDATA_LINKAGE_DEL_01", "FSYS_SAVEDATA_LINKAGE_ORI_01", "FSYS_SCENARIO_CLEARED_URA" };
    var named = names.Select(name =>
    {
        try { var b = sav.Blocks.GetBlock(name); return new { name, key = b.Key.ToString("X8"), type = b.Type.ToString(), value = b.HasValue() ? b.GetValue() : null, data = Convert.ToHexString(b.Data) }; }
        catch { return new { name, key = "missing", type = "", value = (object?)null, data = "" }; }
    }).ToArray();
    Console.WriteLine(JsonSerializer.Serialize(new { path = inspected, sha256 = hash, language = sav.Language, money = sav.Money, satchelUpgrades = sav.GetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades), quest66Phase = sav.Blocks.GetBlock(0x567F14E3).Data[0], map = sav.Coordinates.M, x = sav.Coordinates.X, z = sav.Coordinates.Z, y = sav.Coordinates.Y, party = Enumerable.Range(0, sav.PartyCount).Select(i => new { slot = i, species = sav.GetPartySlotAtIndex(i).Species, form = sav.GetPartySlotAtIndex(i).Form, level = sav.GetPartySlotAtIndex(i).CurrentLevel, checksumValid = sav.GetPartySlotAtIndex(i).ChecksumValid, checksum = ((PA8)sav.GetPartySlotAtIndex(i)).Checksum }).ToArray(), namedBlocks = named, mythical = MythicalReplay.Inspect(sav) }, new JsonSerializerOptions { WriteIndented = true }));
    if (Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(inspected))) != hash) throw new InvalidDataException("Inspected source changed");
    return;
}
var positionMode = args.Length == 7 && args[2] == "--position";
if ((!positionMode && (args.Length is < 2 or > 3 || (args.Length == 3 && args[2] is not ("--quests" or "--pastures" or "--mythical-replay" or "--mythical-respawn")))) || args[0] is "inspect" or "dump-blocks")
    throw new ArgumentException("Usage: <source main> <new fixture directory> [--quests | --pastures | --mythical-replay | --mythical-respawn | --position MAP X HEIGHT Z] [--english] | inspect <main> | inspect-pastures <main> | compare-pastures <before main> <after main> <selected box index> | dump-blocks <main> <new json>");
var input = Path.GetFullPath(args[0]);
var destination = Path.GetFullPath(args[1]);
var original = File.ReadAllBytes(input);
var originalHash = Convert.ToHexString(SHA256.HashData(original));
var mythicalReplayMode = args.Length >= 3 && args[2] == "--mythical-replay";
var mythicalRespawnMode = args.Length >= 3 && args[2] == "--mythical-respawn";
if (englishMode && (mythicalReplayMode || mythicalRespawnMode))
    throw new ArgumentException("Mythical fixtures preserve source language; --english is not allowed");
var source = new SAV8LA(original.ToArray());
for (var directory = new DirectoryInfo(destination); directory != null; directory = directory.Parent)
    if (directory.LinkTarget != null) throw new IOException("Fixture output path contains a symbolic link");
if (Directory.Exists(destination) && Directory.EnumerateFileSystemEntries(destination).Any())
    throw new IOException("Fixture output directory must be new or empty");
Directory.CreateDirectory(destination);
var report = new List<object>();
void Make(string name, Action<SAV8LA> edit)
{
    var path = Path.Combine(destination, name, "main");
    if (Path.GetFullPath(path) == input || File.Exists(path)) throw new InvalidOperationException("Refusing to overwrite " + path);
    var sav = new SAV8LA(original.ToArray());
    if (!mythicalRespawnMode) sav.SetValue<uint>(0xB027F396, 1); // Respawn continuation preserves every other setting.
    if (englishMode) sav.Language = 2; // Only a new disposable fixture changes language.
    edit(sav);
    var data = sav.Write().ToArray();
    var check = new SAV8LA(data.ToArray());
    if (check.Money != sav.Money || check.GetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades) != sav.GetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades)) throw new InvalidDataException("Fixture roundtrip failed");
    if (mythicalReplayMode) MythicalReplay.Verify(source, check);
    if (mythicalRespawnMode) MythicalCaptureReplay.VerifyContinuation(source, check);
    Directory.CreateDirectory(Path.GetDirectoryName(path)!);
    using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write))
        output.Write(data);
    var changed = source.AllBlocks.Zip(check.AllBlocks).Where(pair => pair.First.Key != pair.Second.Key || pair.First.Type != pair.Second.Type || !Equals(pair.First.HasValue() ? pair.First.GetValue() : null, pair.Second.HasValue() ? pair.Second.GetValue() : null) || !pair.First.Data.SequenceEqual(pair.Second.Data)).Select(pair => pair.First.Key.ToString("X8")).ToArray();
    report.Add(new { name, path, sha256 = Convert.ToHexString(SHA256.HashData(data)), language = check.Language, money = check.Money, satchelUpgrades = check.GetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades), storyPhase = check.GetValue<uint>(0x23AA6AE3), quest66Phase = check.Blocks.GetBlock(0x567F14E3).Data[0], linkedSWSH = check.Blocks.GetBlock(0x530EF0B9).Type.ToString(), linkedBDSP = check.Blocks.GetBlock(0x52CE2052).Type.ToString(), map = check.Coordinates.M, x = check.Coordinates.X, z = check.Coordinates.Z, y = check.Coordinates.Y, changedBlocks = changed, mythical = mythicalReplayMode || mythicalRespawnMode ? MythicalReplay.Inspect(check) : null, party = Enumerable.Range(0, check.PartyCount).Select(i => new { slot = i, species = check.GetPartySlotAtIndex(i).Species, form = check.GetPartySlotAtIndex(i).Form, level = check.GetPartySlotAtIndex(i).CurrentLevel, checksumValid = check.GetPartySlotAtIndex(i).ChecksumValid, checksum = ((PA8)check.GetPartySlotAtIndex(i)).Checksum }).ToArray() });
    Console.WriteLine($"Created {name}: money {check.Money}, upgrades {check.GetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades)}");
}
var questMode = args.Length >= 3 && args[2] == "--quests";
var pastureMode = args.Length >= 3 && args[2] == "--pastures";
if (positionMode)
{
    var map = args[3];
    if (!System.Text.RegularExpressions.Regex.IsMatch(map, @"^ha_area[0-9]{2}(?:_[a-z0-9_]+)?$"))
        throw new ArgumentException("Expected an authored ha_area map identifier");
    var xyz = args[4..7].Select(v => float.Parse(v, System.Globalization.CultureInfo.InvariantCulture)).ToArray();
    if (xyz.Any(v => !float.IsFinite(v) || Math.Abs(v) > 100000)) throw new ArgumentException("Invalid fixture coordinates");
    Make("positioned", s => { s.Coordinates.M = map; s.Coordinates.X = xyz[0]; s.Coordinates.Z = xyz[1]; s.Coordinates.Y = xyz[2]; });
}
else if (mythicalRespawnMode)
{
    Make("mythical-respawn", MythicalCaptureReplay.ApplyContinuation);
}
else if (mythicalReplayMode)
{
    Make("mythical-replay", MythicalReplay.Apply);
    using var baseline = new StreamWriter(new FileStream(Path.Combine(destination, "pastures-before.json"), FileMode.CreateNew, FileAccess.Write));
    baseline.Write(JsonSerializer.Serialize(InspectPastures(Path.Combine(destination, "mythical-replay", "main")), new JsonSerializerOptions { WriteIndented = true }));
}
else if (pastureMode)
{
    Make("pastures", s =>
    {
        var donors = s.BoxData.Concat(s.PartyData).OfType<PA8>().Where(p => p.Species != 0 && p.ChecksumValid && p.PersonalInfo.DexIndexHisui != 0).GroupBy(p => p.Species).Select(g => g.First().Clone()).OrderByDescending(p => p.PersonalInfo.DexIndexHisui).Take(10).ToArray();
        if (donors.Length < 6) throw new InvalidDataException("Pasture fixture requires at least 6 distinct valid Hisui species");
        // Only disposable pastures 1 and 2 are authored; preserve original party.
        for (var box = 0; box < 2; box++)
            for (var slot = 0; slot < 30; slot++) s.SetBoxSlotAtIndex(new PA8(), box, slot, EntityImportSettings.None);
        int[] occupied = [0, 2, 3, 6, 8, 9, 12, 13, 17, 20, 21, 25, 28];
        for (var i = 0; i < occupied.Length; i++)
        {
            var p = donors[i % donors.Length].Clone();
            p.Nickname = $"QA-{i + 1:00}"; p.IsNicknamed = true; p.RefreshChecksum();
            s.SetBoxSlotAtIndex(p, 0, occupied[i], EntityImportSettings.None);
        }
        for (var i = 0; i < 5; i++)
        {
            var p = donors[(i + 2) % donors.Length].Clone();
            p.Nickname = $"KEEP-{i + 1:00}"; p.IsNicknamed = true; p.RefreshChecksum();
            s.SetBoxSlotAtIndex(p, 1, i * 5, EntityImportSettings.None);
        }
        s.SetBoxName(0, "QA Pasture"); s.SetBoxName(1, "Keep Order");
    });
    var fixturePath = Path.Combine(destination, "pastures", "main");
    using var baseline = new StreamWriter(new FileStream(Path.Combine(destination, "pastures-before.json"), FileMode.CreateNew, FileAccess.Write));
    baseline.Write(JsonSerializer.Serialize(InspectPastures(fixturePath), new JsonSerializerOptions { WriteIndented = true }));
}
else if (questMode)
{
    void ClearLinks(SAV8LA s)
    {
        s.Blocks.GetBlock(0x52CE2052).ChangeBooleanType(SCTypeCode.Bool1);
        s.Blocks.GetBlock(0x530EF0B9).ChangeBooleanType(SCTypeCode.Bool1);
    }
    Make("earlygame-no-links", s => { ClearLinks(s); if (s.GetValue<uint>(0x23AA6AE3) >= 100000) throw new InvalidDataException("Expected early-game source"); });
    Make("postgame-predicate-no-links", s => { ClearLinks(s); s.SetValue<uint>(0x23AA6AE3, 100000); });
    Make("quest66-journal", s =>
    {
        var b = s.Blocks.GetBlock(0x567F14E3);
        if (b.Type != SCTypeCode.Object || b.Data.Length != 1 || b.Data[0] != 0) throw new InvalidDataException("Expected unopened Request 66");
        b.Data[0] = 20;
    });
}
else
{
    Make("bagin-price", s => { s.Money = 10000; s.SetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades, 30); });
    Make("bagin-low-money", s => { s.Money = 4999; s.SetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades, 30); });
    Make("bagin-max", s => { s.Money = 10000; s.SetValue<uint>(SaveBlockAccessor8LA.KSatchelUpgrades, 39); });
    Make("evolution-ready", s => { var p = s.GetPartySlotAtIndex(0); if (p.Species != 156) throw new InvalidDataException("Expected original Quilava in party slot 0"); p.CurrentLevel = 36; p.ResetPartyStats(); s.SetPartySlotAtIndex(p, 0); });
    Make("mythical-no-links", s => { s.Blocks.GetBlock(0x52CE2052).ChangeBooleanType(SCTypeCode.Bool1); s.Blocks.GetBlock(0x530EF0B9).ChangeBooleanType(SCTypeCode.Bool1); });
}
if (Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(input))) != originalHash) throw new InvalidDataException("Source changed");
using (var manifest = new StreamWriter(new FileStream(Path.Combine(destination, "manifest.json"), FileMode.CreateNew, FileAccess.Write)))
    manifest.Write(JsonSerializer.Serialize(new { source = input, sourceSha256 = originalHash, tool = "PKHeX.Core 26.10.18", mythicalSource = mythicalReplayMode || mythicalRespawnMode ? MythicalReplay.Inspect(source) : null, language = englishMode ? "English in disposable output only" : "source language preserved", note = mythicalRespawnMode ? "Disposable continuation: only the form-0 Shaymin/Darkrai Pokédex caught-in-wild bytes are cleared. Quest progress, spawn flags, no-respawn flags, seen/obtain flags, research, inventory, location, language, autosave and every Pokemon record remain byte exact." : mythicalReplayMode ? "Disposable coherent replay from an accepted, completed-story source. Story, location, language and every Pokemon record are preserved. Only requests92/93 phases, six related boolean flags, Gracidea removal, two form-0 caught-in-wild bytes and the existing autosave-off preference may change. Existing Shaymin/Darkrai specimens are retained and counted before/after." : pastureMode ? "Disposable pasture fixture: pastures 1 and 2 authored with valid source specimens, distinct nicknames, stable ties and gaps; all other boxes and party preserved. Run inspect-pastures and compare-pastures for full-record preservation. Source location, quests and story retained." : positionMode ? "Disposable route fixture: only authored map/position and autosave preference changed; quest flags and every Pokémon record preserved. Coordinates are X, height, Z." : questMode ? "Disposable synthetic tests. Quest66 changes only its authored journal phase to20; story/rank/prerequisites stay original, so use only to inspect journal. Postgame-predicate changes only WPHA_STORY to100000 and disables linked-save flags; this is not a coherent completed-story save. Earlygame preserves the original story phase. All locations preserved; autosave disabled." : "Disposable fixtures. Story progression and location preserved; mythical fixture does not fake postgame completion.", fixtures = report }, new JsonSerializerOptions { WriteIndented = true }));
Console.WriteLine("Original source hash unchanged; every fixture decrypts again successfully.");

record PokemonFingerprint(int Slot, ushort Species, byte Form, string Nickname, ushort HisuiDex, bool ChecksumValid, ushort Checksum, bool Alpha, bool Shiny, uint EncryptionConstant, string DecryptedSha256, string EncryptedSha256);
record PastureFingerprint(int Box, string Name, string EncryptedSha256, PokemonFingerprint[] Slots);
record PastureInspection(string Path, string Sha256, int Language, int StoredRecordLength, PastureFingerprint[] Boxes, int PartyCount, string PartyRawSha256, PokemonFingerprint[] PartySlots);


record MythicalFlag(string Name, string Key, bool Value);
record MythicalPokemonCount(ushort Species, string Name, int Party, int Pastures, int Total);
record MythicalInspection(uint StoryPhase, bool PostgameCleared, byte Quest92Phase, byte Quest93Phase, MythicalFlag[] Flags, int GracideaCount, MythicalPokemonCount[] PokemonCounts, string BoxRecordsSha256, string PartyRecordsSha256, MythicalCaptureGate[] CaptureGates, MythicalFlag[] NoRespawnFlags);

static class MythicalReplay
{
    const uint Quest92 = 0x567F1696, Quest93 = 0x567F1849, Story = 0x23AA6AE3, Autosave = 0xB027F396;
    static readonly string[] ClearedFlags = [
        "FSYS_SAVEDATA_LINKAGE_DEL_01", "FSYS_SAVEDATA_LINKAGE_ORI_01",
        "FSYS_SPAWN_START_SHAYMIN", "FSYS_SPAWN_START_DARKRAI",
        "FEVE_VISIBLE_AREA01_CHANGEFLOWER", "FSYS_CLOTH_LINEUP_QUEST_DAAKURAI",
    ];
    static SCBlock Phase(SAV8LA s, uint key)
    {
        var block = s.Blocks.GetBlock(key);
        if (block.Type != SCTypeCode.Object || block.Data.Length != 1)
            throw new InvalidDataException($"Unexpected quest phase block {key:X8}");
        return block;
    }
    static bool Boolean(SCBlock block)
    {
        if (block.Type is not (SCTypeCode.Bool1 or SCTypeCode.Bool2))
            throw new InvalidDataException($"Expected boolean block {block.Key:X8}");
        return block.Type == SCTypeCode.Bool2;
    }
    static bool SameBlock(SCBlock a, SCBlock b) => a.Key == b.Key && a.Type == b.Type
        && Equals(a.HasValue() ? a.GetValue() : null, b.HasValue() ? b.GetValue() : null)
        && a.Data.SequenceEqual(b.Data);
    static string Hash(ReadOnlySpan<byte> bytes) => Convert.ToHexString(SHA256.HashData(bytes));

    public static MythicalInspection Inspect(SAV8LA s)
    {
        var party = s.PartyData.Take(s.PartyCount).ToArray();
        var pastures = s.BoxData;
        var counts = new (ushort Species, string Name)[] { (492, "Shaymin"), (491, "Darkrai") }
            .Select(mon => new MythicalPokemonCount(mon.Species, mon.Name,
                party.Count(p => p.Species == mon.Species), pastures.Count(p => p.Species == mon.Species),
                party.Count(p => p.Species == mon.Species) + pastures.Count(p => p.Species == mon.Species))).ToArray();
        var flags = ClearedFlags.Select(name => { var b = s.Blocks.GetBlock(name); return new MythicalFlag(name, b.Key.ToString("X8"), Boolean(b)); }).ToArray();
        return new(s.GetValue<uint>(Story), Boolean(s.Blocks.GetBlock("FSYS_SCENARIO_CLEARED_URA")),
            Phase(s, Quest92).Data[0], Phase(s, Quest93).Data[0], flags,
            s.Inventory.Pouches.SelectMany(p => p.Items).Where(i => i.Index == 466).Sum(i => i.Count),
            counts, Hash(s.BoxInfo.Data), Hash(s.PartyInfo.Data), MythicalCaptureReplay.Inspect(s),
            new[] { "FMAP_CANNOT_RESPAWN_SHAYMIN", "FMAP_CANNOT_RESPAWN_DARKRAI" }.Select(name => { var b = s.Blocks.GetBlock(name); return new MythicalFlag(name, b.Key.ToString("X8"), Boolean(b)); }).ToArray());
    }
    public static void Apply(SAV8LA s)
    {
        var before = Inspect(s);
        if (before.StoryPhase < 100000 || !before.PostgameCleared)
            throw new InvalidDataException("Mythical replay requires a genuinely completed-story source; it never edits story completion");
        if (before.Quest92Phase < 10 || before.Quest93Phase < 10)
            throw new InvalidDataException("Mythical replay requires both requests already accepted in the source");
        Phase(s, Quest92).Data[0] = 10;
        Phase(s, Quest93).Data[0] = 10;
        foreach (var name in ClearedFlags)
        {
            var b = s.Blocks.GetBlock(name); Boolean(b); b.ChangeBooleanType(SCTypeCode.Bool1);
        }
        var bag = s.Inventory;
        foreach (var pouch in bag.Pouches)
            foreach (var item in pouch.Items.Where(i => i.Index == 466))
            {
                if (pouch.Type != InventoryType.KeyItems)
                    throw new InvalidDataException("Unexpected Gracidea outside the key-item pouch");
                item.Clear();
            }
        bag.CopyTo(s);
        MythicalCaptureReplay.Clear(s);
    }
    public static void Verify(SAV8LA before, SAV8LA after)
    {
        var a = Inspect(before); var b = Inspect(after);
        if (a.StoryPhase != b.StoryPhase || a.PostgameCleared != b.PostgameCleared
            || before.Language != after.Language || before.Coordinates.M != after.Coordinates.M
            || before.Coordinates.X != after.Coordinates.X || before.Coordinates.Y != after.Coordinates.Y
            || before.Coordinates.Z != after.Coordinates.Z)
            throw new InvalidDataException("Replay changed story, language, or location");
        if (!before.BoxInfo.Data.SequenceEqual(after.BoxInfo.Data)
            || !before.PartyInfo.Data.SequenceEqual(after.PartyInfo.Data) || before.PartyCount != after.PartyCount
            || !a.PokemonCounts.SequenceEqual(b.PokemonCounts))
            throw new InvalidDataException("Replay changed Pokemon records or counts");
        if (b.Quest92Phase != 10 || b.Quest93Phase != 10 || b.Flags.Any(f => f.Value) || b.GracideaCount != 0)
            throw new InvalidDataException("Replay quest reset failed");
        var oldPouches = before.Inventory.Pouches; var newPouches = after.Inventory.Pouches;
        if (oldPouches.Length != newPouches.Length) throw new InvalidDataException("Inventory layout changed");
        for (var p = 0; p < oldPouches.Length; p++)
        {
            if (oldPouches[p].Type != newPouches[p].Type || oldPouches[p].Items.Length != newPouches[p].Items.Length)
                throw new InvalidDataException("Inventory pouch changed");
            for (var i = 0; i < oldPouches[p].Items.Length; i++)
            {
                var oldItem = oldPouches[p].Items[i]; var newItem = newPouches[p].Items[i];
                if (oldItem.Index == 466)
                {
                    if (newItem.Index != 0 || newItem.Count != 0 || newItem.IsFavorite)
                        throw new InvalidDataException("Gracidea slot not cleared");
                }
                else if (oldItem != newItem) throw new InvalidDataException("Replay changed another inventory item");
            }
        }
        MythicalCaptureReplay.VerifyDex(before, after);
        var allowed = new HashSet<uint>(ClearedFlags.Select(name => before.Blocks.GetBlock(name).Key))
            { Quest92, Quest93, Autosave, SaveBlockAccessor8LA.KItemKey, MythicalCaptureReplay.DexKey };
        if (before.AllBlocks.Count != after.AllBlocks.Count
            || before.AllBlocks.Zip(after.AllBlocks).Any(pair => pair.First.Key != pair.Second.Key
                || (!SameBlock(pair.First, pair.Second) && !allowed.Contains(pair.First.Key))))
            throw new InvalidDataException("Replay changed an unexpected save block");
    }
}
