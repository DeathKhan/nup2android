using PKHeX.Core;

record MythicalCaptureGate(ushort Species, byte Form, int StatisticsIndex, string BlockKey,
    string CaughtByteOffset, byte SeenInWildFlags, byte ObtainFlags, byte CaughtInWildFlags);

// PLA 1.1.1 placement rows require NOT caught-in-wild for species 491/492, form 0.
// Native condition 7aab4d6febac4c0e -> 150db20 -> 10323d0 reads statistics byte+6;
// condition 88c99e99f1fc6c55 inverts it. PKHeX's statistics layout matches the game.
// Preserve research, ownership and actual Pokemon; this is a disposable replay only.
static class MythicalCaptureReplay
{
    public const uint DexKey = 0x02168706;
    static readonly ushort[] Species = [491, 492];

    static SCBlock Dex(SAV8LA save)
    {
        var block = save.Blocks.GetBlock(DexKey);
        if (block.Type != SCTypeCode.Object || block.Data.Length != PokedexSaveData.POKEDEX_SAVE_DATA_SIZE)
            throw new InvalidDataException("Unexpected PLA Pokedex block layout");
        return block;
    }

    static (int Index, int Offset) Location(ushort species)
    {
        var lookup = PokedexConstants8a.FormStorageIndexIds.BinarySearch(species);
        if (lookup < 0) throw new InvalidDataException("Mythical form-0 statistics entry is missing");
        var index = PokedexConstants8a.FormStorageIndexValues[lookup];
        var expected = species == 491 ? 260 : 261;
        if (index != expected || PokedexSaveStatisticsEntry.SIZE != 0x18)
            throw new InvalidDataException("Unexpected pinned PKHeX mythical statistics mapping");
        return (index, 0x151A8 + PokedexSaveStatisticsEntry.SIZE * index + 6);
    }

    public static MythicalCaptureGate[] Inspect(SAV8LA save)
    {
        var block = Dex(save);
        return Species.Select(species =>
        {
            var (index, offset) = Location(species);
            return new MythicalCaptureGate(species, 0, index, DexKey.ToString("X8"), offset.ToString("X"),
                block.Data[offset - 2], block.Data[offset - 1], block.Data[offset]);
        }).ToArray();
    }

    public static void Clear(SAV8LA save)
    {
        var block = Dex(save);
        var dex = new PokedexSaveData(block.Raw);
        foreach (var species in Species)
        {
            var (_, offset) = Location(species);
            if (!dex.TryGetStatisticsEntry(species, 0, out var entry)
                || entry.CaughtInWildFlags != block.Data[offset])
                throw new InvalidDataException("PKHeX statistics access disagrees with native offset");
            entry.CaughtInWildFlags = 0;
            if (block.Data[offset] != 0)
                throw new InvalidDataException("Caught-in-wild flag was not cleared");
        }
    }

    public static void ApplyContinuation(SAV8LA save)
    {
        var state = MythicalReplay.Inspect(save);
        if (state.StoryPhase < 100000 || !state.PostgameCleared
            || state.Quest92Phase < 10 || state.Quest93Phase < 10)
            throw new InvalidDataException("Mythical continuation requires completed story and accepted requests");
        Clear(save);
    }

    public static void VerifyDex(SAV8LA before, SAV8LA after)
    {
        var expected = Dex(before).Data.ToArray();
        foreach (var species in Species) expected[Location(species).Offset] = 0;
        if (!Dex(after).Data.SequenceEqual(expected))
            throw new InvalidDataException("Replay changed other Pokedex bytes or retained a catch gate");
    }

    public static void VerifyContinuation(SAV8LA before, SAV8LA after)
    {
        VerifyDex(before, after);
        if (before.AllBlocks.Count != after.AllBlocks.Count
            || before.AllBlocks.Zip(after.AllBlocks).Any(pair => pair.First.Key != pair.Second.Key
                || pair.First.Type != pair.Second.Type
                || !Equals(pair.First.HasValue() ? pair.First.GetValue() : null,
                           pair.Second.HasValue() ? pair.Second.GetValue() : null)
                || (pair.First.Key != DexKey && !pair.First.Data.SequenceEqual(pair.Second.Data))))
            throw new InvalidDataException("Respawn continuation changed an unrelated save block");
    }
}
