#!/usr/bin/env python3
"""Build conservative Arceus 1.1.1 QoL RomFS overlays from the user's game.

No save editing: cap Bagin's existing price table, retain postgame/story gates
for the two mythical requests, and put the Sea's Legend clue in the journal.
Only hash-verified source assets are accepted. Unrelated overlay files remain.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import struct

import lua53io as lua

BAG = "bin/haxe/release/event/bagexpansionevent.blua"
QUESTS = "bin/event/event_progress/quest_list_sub.bin"
MESSAGES = "bin/message/English/common/questlist_sub.dat"
LABELS = "bin/message/English/common/questlist_sub.tbl"
SOURCE_SHA256 = {
    BAG: "f70c0a5ad2d62f65d39d7575d590c792c1c9342e86992da5cc8acf4c69483f6e",
    QUESTS: "e1be675b2f4aff3158eaaa4ab4b3be3e300862965a6eb26c343ad5638114483d",
    MESSAGES: "6e851436fcf1840469b1567ea097d3672cbe1aac5e62e2c8bea42c19da548e46",
    LABELS: "3280d265bcadc27aa15d573253b7dd52d0a56dfe05e94fe64c4f3d99f7bee1ec",
}
PRICES = (
    100, 200, 300, 400, 500, 1000, 1500, 2000, 2500, 3000, 4000,
    5000, 6000, 7000, 8000, 9000, 10000, 12000, 14000, 16000,
    18000, 20000, 23000, 26000, 30000, 40000, 50000, 60000,
    80000, 100000, 150000, 200000, 250000, 300000, 400000,
    500000, 600000, 800000, 1000000,
)
MYTHICAL_FLAGS = {
    92: "FSYS_SAVEDATA_LINKAGE_ORI_01",  # Shaymin, Sword/Shield
    93: "FSYS_SAVEDATA_LINKAGE_DEL_01",  # Darkrai, BD/SP
}
SEA_CLUES = {
    "msg_questlist_sub_outline_115_10":
        "The old tale names Buizel, Mantyke, and a Qwilfish with\n"
        "huge quills. Together, they sail through the sea gate\n"
        "by Sand’s Reach at evening.",
    "msg_questlist_sub_purpose_115_20_1":
        "At evening, bring Buizel, Mantyke, and a\n"
        "Qwilfish with huge quills through the\n"
        "sea gate by Sand’s Reach.",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def verify_source(path: str, data: bytes) -> None:
    require(hashlib.sha256(data).hexdigest() == SOURCE_SHA256[path],
            f"Unsupported or modified {path}; expected the extracted 1.1.1 asset")


def cap_bag_prices(data: bytes, cap: int = 5000) -> bytes:
    verify_source(BAG, data)
    require(isinstance(cap, int) and 100 <= cap <= 1_000_000,
            "Bag price cap must be an integer from 100 to 1000000")
    header, root = lua.read(data)
    constructor = root.p[67]
    require(constructor.k[0] == (4, b"LVUP_PRICE"), "Bagin constructor changed")
    for index, price in enumerate(PRICES, 2):
        require(constructor.k[index] == (0x13, struct.pack("<q", price)),
                f"Bagin price {index - 2} changed")
        constructor.k[index] = (0x13, struct.pack("<q", min(price, cap)))
    return lua.write(header, root)


class _FlatBuffer:
    """Read only the table/vector/string forms used by the quest records."""
    def __init__(self, data: bytes):
        self.data = data

    def u32(self, offset: int) -> int:
        return struct.unpack_from("<I", self.data, offset)[0]

    def target(self, offset: int) -> int:
        return offset + self.u32(offset)

    def field(self, table: int, index: int) -> int:
        vtable = table - struct.unpack_from("<i", self.data, table)[0]
        size = struct.unpack_from("<H", self.data, vtable)[0]
        require(index * 2 + 4 < size, "Missing quest table field")
        relative = struct.unpack_from("<H", self.data, vtable + 4 + index * 2)[0]
        require(relative != 0, "Absent quest table field")
        return table + relative

    def vector(self, offset: int) -> list[int]:
        return [offset + 4 + index * 4 for index in range(self.u32(offset))]

    def string(self, offset: int) -> str:
        return self.data[offset + 4:offset + 4 + self.u32(offset)].decode("utf-8")

    def condition_args(self, table: int) -> list[str]:
        return [self.string(self.target(self.field(table, i))) for i in (2, 3, 4)]


def unlock_mythical_requests(data: bytes) -> bytes:
    verify_source(QUESTS, data)
    fb = _FlatBuffer(data)
    root = fb.u32(0)
    rows = fb.vector(fb.target(fb.field(root, 0)))
    result = bytearray(data)
    seen = set()
    for entry in rows:
        row = fb.target(entry)
        quest_id = fb.u32(fb.field(row, 2))
        if quest_id not in MYTHICAL_FLAGS:
            continue
        conditions = fb.vector(fb.target(fb.field(row, 7)))
        story, external = (fb.target(conditions[i]) for i in (0, 1))
        require(fb.condition_args(story) == ["WPHA_STORY", "100000", ""],
                f"Request {quest_id}: postgame condition changed")
        require(fb.condition_args(external) == [MYTHICAL_FLAGS[quest_id], "", ""],
                f"Request {quest_id}: external-save condition changed")
        # Keep every other phase condition and all quest stages intact.
        # The external-save phase now uses the existing postgame prerequisite. FlatBuffer
        # tables may be shared; only this vector entry is redirected, never the
        # original condition object (which might have other references).
        require(story > conditions[1], "Invalid forward FlatBuffer reference")
        struct.pack_into("<I", result, conditions[1], story - conditions[1])
        seen.add(quest_id)
    require(seen == set(MYTHICAL_FLAGS), "Missing mythical request rows")
    return bytes(result)


def _message_labels(data: bytes) -> list[str]:
    require(data[:4] == b"AHTB", "Unexpected message label table")
    labels = []
    offset = 8
    for _ in range(struct.unpack_from("<I", data, 4)[0]):
        size = struct.unpack_from("<H", data, offset + 8)[0]
        offset += 10
        labels.append(data[offset:offset + size].rstrip(b"\0").decode("ascii"))
        offset += size
    require(offset == len(data), "Trailing message label bytes")
    return labels


def _crypt_message(words: list[int] | tuple[int, ...], index: int) -> bytes:
    key = (0x7C89 + index * 0x2983) & 0xFFFF
    result = []
    for word in words:
        result.append(word ^ key)
        key = ((key << 3) | (key >> 13)) & 0xFFFF
    return struct.pack(f"<{len(result)}H", *result)


def _read_message(data: bytes, index: int) -> str:
    section = struct.unpack_from("<I", data, 12)[0]
    offset, count = struct.unpack_from("<IH", data, section + 4 + index * 8)
    words = struct.unpack_from(f"<{count}H", data, section + offset)
    return _crypt_message(words, index).decode("utf-16-le")


def add_sea_legend_clue(data: bytes, labels: bytes) -> bytes:
    verify_source(MESSAGES, data)
    verify_source(LABELS, labels)
    names = _message_labels(labels)
    sections, count, total = struct.unpack_from("<HHI", data)
    require(sections == 1 and struct.unpack_from("<I", data, 12)[0] == 16,
            "Unexpected message sections")
    require(total == len(data) - 16 and struct.unpack_from("<I", data, 16)[0] == total,
            "Unexpected message section size")
    require(len(names) == count + 1, "Unexpected message label count")
    result = bytearray(data)
    for name, text in SEA_CLUES.items():
        index = names.index(name)
        require(index < count and "Sea’s Legend" in _read_message(data, index),
                f"Unexpected original Sea's Legend entry {name}")
        # Append new encrypted strings; existing strings, message indices, control
        # flags and hash labels are preserved byte-for-byte. The replaced journal
        # entries contain plain text, line breaks and a final NUL only.
        result.extend(b"\0" * (-len(result) % 4))
        position = len(result)
        plain = (text + "\0").encode("utf-16-le")
        words = struct.unpack(f"<{len(plain) // 2}H", plain)
        result.extend(_crypt_message(words, index))
        struct.pack_into("<IH", result, 20 + index * 8,
                         position - 16, len(words))
    result.extend(b"\0" * (-len(result) % 4))
    struct.pack_into("<I", result, 4, len(result) - 16)
    struct.pack_into("<I", result, 16, len(result) - 16)
    return bytes(result)


def build_overlays(romfs: Path, *, bag_price_cap: int = 5000,
                   mythical_requests: bool = True, sea_clue: bool = True) -> dict[str, bytes]:
    # A cap of 0 leaves Bagin's prices as they are (no overlay for his script).
    outputs = {BAG: cap_bag_prices((romfs / BAG).read_bytes(), bag_price_cap)} if bag_price_cap else {}
    if mythical_requests:
        outputs[QUESTS] = unlock_mythical_requests((romfs / QUESTS).read_bytes())
    if sea_clue:
        outputs[MESSAGES] = add_sea_legend_clue((romfs / MESSAGES).read_bytes(),
                                              (romfs / LABELS).read_bytes())
    return outputs


def write_overlays(romfs: Path, overlay: Path, outputs: dict[str, bytes]) -> None:
    require(romfs.resolve() != overlay.resolve(), "Overlay must differ from source RomFS")
    # Validate all destinations before writing any. Refuse to overwrite another
    # mod's version of these files; unrelated overlays (e.g. Wyrdeer) are untouched.
    for relative, data in outputs.items():
        target = overlay / relative
        require(target.resolve() != (romfs / relative).resolve(),
                f"Overlay points to source asset: {relative}")
        if target.exists():
            existing = target.read_bytes()
            require(existing == data or hashlib.sha256(existing).hexdigest() == SOURCE_SHA256[relative],
                    f"Existing overlay differs: {target}; use a new staging overlay")
    for relative, data in outputs.items():
        target = overlay / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f"{relative}: {len(data)} bytes sha256={hashlib.sha256(data).hexdigest()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("romfs", type=Path, help="Extracted merged 1.1.1 RomFS")
    parser.add_argument("overlay", type=Path, help="Output RomFS overlay directory")
    parser.add_argument("--bag-price-cap", type=int, default=5000)
    parser.add_argument("--keep-mythical-save-gates", action="store_true")
    parser.add_argument("--no-sea-clue", action="store_true",
                        help="Do not write the English journal clue")
    args = parser.parse_args()
    try:
        outputs = build_overlays(args.romfs, bag_price_cap=args.bag_price_cap,
                                 mythical_requests=not args.keep_mythical_save_gates,
                                 sea_clue=not args.no_sea_clue)
        write_overlays(args.romfs, args.overlay, outputs)
    except (OSError, ValueError, struct.error) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
