"""PLA 1.1.1: report to Laventon, then use the stock departure map.

Preserves all original report branches, story 26200's required village routing,
and native unlocked-area/destination selection. The extra result opens the
stock departure map without clearing or snapshotting anything. The matching
native hook sends a private event only on confirmed departure from a field;
its copied stock routes snapshot field persistence before the normal area reset
and warp. Cancel and all original Village departures retain stock behavior.
All ten message banks receive the new label in English until translations exist.
"""
from pathlib import Path
import hashlib
import struct

import lua53io as lua
from patch_definitive_scripts import _FlatBuffer, _crypt_message, _message_labels

SCRIPT = "bin/haxe/release/event/advresult.blua"
TRIGGERS = "bin/event/event_progress/trigger/trigger_global.bin"
LABEL = "msg_event_result_travel"
TEXT = "Travel to another area"
WORLD_DEPARTURE_EVENT = 0xab29e81b22e196f1
DIRECT_DEPARTURE_EVENT = 0x4e796551d9721223
FIELD_SNAPSHOT = 0x1d29bc9a7ba7d242
# Native availability hooks consume this exact literal only on our added route.
FIELD_TRAVEL_MARKER = "PLA_DE_FieldTravel"
LANGUAGES = ("English", "French", "German", "Italian", "JPN", "JPN_KANJI",
             "Korean", "Simp_Chinese", "Spanish", "Trad_Chinese")
SOURCE_SHA256 = {'bin/haxe/release/event/advresult.blua': '39b6bc55d85e40748f6ad64fbd6cbb87b1f144c84efd4d5fd3b3cbf713ba6ec1',
 'bin/event/event_progress/trigger/trigger_global.bin': '020b6f44c25ccb4228546560b330f99ac025c99289374bd95832802d3c9cbbef',
 'bin/message/English/script/event_result.dat': 'b95b97ea79e8336d71c902f56b032574a0b862363eae0019f9e64fd4a863c540',
 'bin/message/English/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/French/script/event_result.dat': '00a8375451832c94aacfb58793fe09a46b87bd7012fefe6fbd18df84083e336b',
 'bin/message/French/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/German/script/event_result.dat': 'a1cde2f48de6827c880fdbd1a61aeb65d2f3e842fa781db43114be127129c35f',
 'bin/message/German/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/Italian/script/event_result.dat': '8e79a119934b535a054813d034a9500c1f502971ddc4f81a1d0520f74fa58344',
 'bin/message/Italian/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/JPN/script/event_result.dat': 'af41c9696d08f3be1e68cfc3b7800822c8a019dbabf796c4815170d42c209956',
 'bin/message/JPN/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/JPN_KANJI/script/event_result.dat': 'edeb921d81eefb491145b5f3dfc268109d5a4ccf3259ca56cab92d7953bc73d9',
 'bin/message/JPN_KANJI/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/Korean/script/event_result.dat': '2fa44afb1c4e5febc06e752c900ccb478124b7236295d6e42a959af9adfdfb51',
 'bin/message/Korean/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/Simp_Chinese/script/event_result.dat': '609933db76decebf64f9e31f79af42262f8c792b1bd9d5d4886cddbceccd514a',
 'bin/message/Simp_Chinese/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/Spanish/script/event_result.dat': 'f014c8e7928ef8f6d9e099453581ec0c603160f8f1c43504f915f1aba7d70087',
 'bin/message/Spanish/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2',
 'bin/message/Trad_Chinese/script/event_result.dat': '257587bb78a859254ce4588e5b46795313deb4da7e510913856bfd4edbd48f4f',
 'bin/message/Trad_Chinese/script/event_result.tbl': '11f13349bb27c8d3d715f098d5a375d599f6b12103a47efec2f8edb1c961b1a2'}


def message_paths(language):
    if language not in LANGUAGES:
        raise ValueError(f"Unsupported language: {language}")
    bank = f"bin/message/{language}/script/event_result"
    return bank + ".dat", bank + ".tbl"


def verify(path, data):
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256[path]:
        raise ValueError(f"Unsupported PLA 1.1.1 direct-travel source: {path}")


def _abc(op, a, b, c):
    return op | a << 6 | c << 14 | b << 23


def _abx(op, a, bx):
    return op | a << 6 | bx << 14


def patch_report(data):
    verify(SCRIPT, data)
    header, root = lua.read(data)
    q = root.p[71]
    if len(q.code) != 166 or len(q.k) != 37 or q.lineinfo or q.locvars:
        raise ValueError("Unexpected AfterEvent bytecode structure")
    if q.k[19] != (4, b"MakeEventResult") or q.k[25] != (4, b"WSYS_U_RANK"):
        raise ValueError("Unexpected AfterEvent constant pool")
    # Retain all stock instructions. New menu entry is between village and exit.
    q.k.extend([(4, b"WPHA_STORY"), (0x13, struct.pack("<q", 14000)),
                (0x13, struct.pack("<q", 26200)), (0x13, struct.pack("<q", 4)),
                (4, LABEL.encode())])
    gate = q.code[84:92].copy()
    gate[6] = _abx(1, 4, 37)  # GetEventWork("WPHA_STORY")
    gate.extend([_abc(32, 1, 2, 256 + 38), _abx(30, 0, 131071 + 14),
                 _abc(31, 1, 2, 256 + 39), _abx(30, 0, 131071 + 12)])
    menu = q.code[28:40].copy()
    menu[2] = _abx(1, 2, 40)
    menu[8] = _abx(1, 5, 41)
    result = [_abc(31, 0, 1, 256 + 40), _abx(30, 0, 131071 + 4)]
    result.extend(q.code[80:84])
    result[3] = _abx(1, 4, 40)
    q.code = q.code[:40] + gate + menu + q.code[40:59] + result + q.code[59:]
    return lua.write(header, root)


def _hash(text):
    value = 0xcbf29ce484222645
    for byte in text.encode():
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def patch_messages(data, labels, language):
    dat_path, tbl_path = message_paths(language)
    verify(dat_path, data)
    verify(tbl_path, labels)
    names = _message_labels(labels)
    sections, count, total = struct.unpack_from("<HHI", data)
    if sections != 1 or len(names) != count + 1 or total != len(data) - 16:
        raise ValueError("Unexpected report message bank")
    if struct.unpack_from("<II", data, 12) != (16, total):
        raise ValueError("Unexpected report message section")
    # Insert a record; original encrypted payloads and per-record flags remain exact.
    new = bytearray(data[:20])
    struct.pack_into("<HHI", new, 0, 1, count + 1, total + 8)
    records = []
    body = bytearray()
    start = 4 + (count + 1) * 8
    for i in range(count):
        offset, words, flags = struct.unpack_from("<IHH", data, 20 + i * 8)
        if offset < 4 + count * 8 or 16 + offset + words * 2 > len(data):
            raise ValueError("Invalid report message record")
        records.append((start + len(body), words, flags))
        body.extend(data[16 + offset:16 + offset + words * 2])
        body.extend(bytes((-len(body)) % 4))
    raw = (TEXT + chr(0)).encode("utf-16-le")
    words = struct.unpack("<%dH" % (len(raw) // 2), raw)
    records.append((start + len(body), len(words), 0))
    body.extend(_crypt_message(words, count))
    body.extend(bytes((-len(body)) % 4))
    length = start + len(body)
    struct.pack_into("<I", new, 4, length)
    struct.pack_into("<I", new, 16, length)
    for record in records:
        new.extend(struct.pack("<IHH", *record))
    new.extend(body)
    out_labels = bytearray(labels[:8])
    struct.pack_into("<I", out_labels, 4, len(names) + 1)
    offset = 8
    for _ in range(count):
        size = struct.unpack_from("<H", labels, offset + 8)[0]
        out_labels.extend(labels[offset:offset + 10 + size])
        offset += 10 + size
    encoded = LABEL.encode() + bytes(1)
    out_labels.extend(struct.pack("<QH", _hash(LABEL), len(encoded)) + encoded)
    out_labels.extend(labels[offset:])
    return bytes(new), bytes(out_labels)


class _AppendFlatBuffer:
    """Append forward-pointing objects without changing existing object bytes."""
    def __init__(self, data):
        self.data = bytearray(data)

    def align(self, alignment):
        self.data.extend(bytes((-len(self.data)) % alignment))

    def table(self, offsets, size, alignment=4):
        self.align(2)
        vt = len(self.data)
        self.data.extend(struct.pack("<%dH" % (len(offsets) + 2),
                                     4 + len(offsets) * 2, size, *offsets))
        self.align(alignment)
        table = len(self.data)
        self.data.extend(bytes(size))
        struct.pack_into("<i", self.data, table, table - vt)
        return table

    def pointer(self, field, target):
        if target <= field:
            raise ValueError("FlatBuffer uoffset must point forward")
        struct.pack_into("<I", self.data, field, target - field)

    def string(self, text):
        self.align(4)
        start = len(self.data)
        encoded = text.encode()
        self.data.extend(struct.pack("<I", len(encoded)) + encoded + bytes(1))
        return start

    def vector(self, count):
        self.align(4)
        start = len(self.data)
        self.data.extend(struct.pack("<I", count) + bytes(4 * count))
        return start

    def strings(self, fields, values):
        for field, value in zip(fields, values, strict=True):
            self.pointer(field, self.string(value))


def _read_trigger_rows(data):
    f = _FlatBuffer(data)

    def field(table, index):
        try:
            return f.field(table, index)
        except ValueError:
            return None

    def number(table, index):
        offset = field(table, index)
        return struct.unpack_from("<Q", data, offset)[0] if offset else 0

    def string(table, index):
        offset = field(table, index)
        return f.string(f.target(offset)) if offset else ""

    def vector(table, index):
        offset = field(table, index)
        return [f.target(e) for e in f.vector(f.target(offset))] if offset else []

    rows = []
    for row in vector(f.u32(0), 0):
        trigger = f.target(f.field(row, 0))
        if field(trigger, 1) is not None:
            raise ValueError("Unexpected trigger predicate field")
        rows.append((
            (number(trigger, 0), [string(trigger, n) for n in (2, 3, 4)]),
            [(number(t, 0), number(t, 1), [string(t, n) for n in (2, 3, 4)])
             for t in vector(row, 1)],
            [(number(t, 0), [f.string(s) for s in vector(t, 1)])
             for t in vector(row, 2)],
        ))
    return rows


def _append_trigger_row(out, slot, trigger_value, conditions_value, actions_value):
    row = out.table([4, 8, 12], 16)
    out.pointer(slot, row)
    trigger = out.table([16, 0, 4, 8, 12], 24, 8)
    out.pointer(row + 4, trigger)
    struct.pack_into("<Q", out.data, trigger + 16, trigger_value[0])
    out.strings([trigger + 4, trigger + 8, trigger + 12], trigger_value[1])
    conditions = out.vector(len(conditions_value))
    out.pointer(row + 8, conditions)
    for index, (kind, comparison, args) in enumerate(conditions_value):
        condition = out.table([16, 24, 4, 8, 12], 32, 8)
        out.pointer(conditions + 4 + index * 4, condition)
        struct.pack_into("<QQ", out.data, condition + 16, kind, comparison)
        out.strings([condition + 4, condition + 8, condition + 12], args)
    actions = out.vector(len(actions_value))
    out.pointer(row + 12, actions)
    for index, (command, values) in enumerate(actions_value):
        action = out.table([8, 4], 16, 8)
        out.pointer(actions + 4 + index * 4, action)
        struct.pack_into("<Q", out.data, action + 8, command)
        args = out.vector(len(values))
        out.pointer(action + 4, args)
        out.strings([args + 4 + i * 4 for i in range(len(values))], values)


def patch_triggers(data):
    verify(TRIGGERS, data)
    f = _FlatBuffer(data)
    vector = f.target(f.field(f.u32(0), 0))
    entries = f.vector(vector)
    if vector != 0x18 or len(entries) != 159:
        raise ValueError("Unexpected global trigger root")
    original = _read_trigger_rows(data)
    destinations = [(index, row) for index, row in enumerate(original)
                    if row[0][0] == WORLD_DEPARTURE_EVENT]
    if [index for index, _row in destinations] != list(range(35, 52)) + [53]:
        raise ValueError("Unexpected stock confirmed-departure routes")
    if any(row[0][0] == DIRECT_DEPARTURE_EVENT for row in original):
        raise ValueError("Direct-departure event already exists")
    additions = [
        ((0x2e632ed350d2bc4d, ["AdvResult", "", ""]),
         [(0x43c4820f12b5385c, 0xb763cbe88b6f844f, ["[EvScriptResult]", "4", ""])],
         [(0xda71107bf9807c04, [FIELD_TRAVEL_MARKER])])
    ]
    for _index, (trigger, conditions, actions) in destinations:
        # All routing/story/outbreak predicates and stock destination actions stay
        # exact. Only confirmed departure from a field gets this separate event.
        # The Village and special retreat route already snapshot field state.
        prefix = [] if any(command == FIELD_SNAPSHOT for command, _ in actions) else [
            (FIELD_SNAPSHOT, [""])]
        additions.append(((DIRECT_DEPARTURE_EVENT, trigger[1]), conditions, prefix + actions))
    insertion = vector + 4 + len(entries) * 4
    if any(f.target(e) < insertion for e in entries):
        raise ValueError("Unexpected trigger data before vector end")
    # Extra slots plus padding keep all original u64 objects aligned and exact.
    shift = (len(additions) * 4 + 7) & ~7
    out = _AppendFlatBuffer(data[:insertion] + bytes(shift) + data[insertion:])
    struct.pack_into("<I", out.data, vector, len(entries) + len(additions))
    for entry in entries:
        struct.pack_into("<I", out.data, entry, f.u32(entry) + shift)
    for index, row in enumerate(additions):
        _append_trigger_row(out, insertion + index * 4, *row)
    out.align(8)
    return bytes(out.data)


def build_overlays(romfs):
    romfs = Path(romfs)
    outputs = {SCRIPT: patch_report((romfs / SCRIPT).read_bytes()),
               TRIGGERS: patch_triggers((romfs / TRIGGERS).read_bytes())}
    for language in LANGUAGES:
        dat, tbl = message_paths(language)
        outputs[dat], outputs[tbl] = patch_messages((romfs / dat).read_bytes(),
                                                   (romfs / tbl).read_bytes(), language)
    return outputs
