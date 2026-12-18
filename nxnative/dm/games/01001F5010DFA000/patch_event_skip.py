#!/usr/bin/env python3
"""Enable the authored event-skip path and preserve explicit dialogue choices.

Usage: python3 patch_event_skip.py <updated RomFS> <overlay>
Only game 1.1.1's verified event-list schema is accepted. Generated game data
belongs in a build/overlay directory, never in git. Story and request events
continue executing their scripts: the existing IsSkip branches omit waits,
warp scripted movement, and restore messages, fades, music and camera state.
"""
import argparse
import copy
import hashlib
import struct
from pathlib import Path

import lua53io as L

EVENT_LIST = Path("bin/event/event_progress/event_list.bin")
SCRIPTS = Path("bin/haxe/release/event")
EVENT_LIST_SHA256 = "8448d2f7fdd0f6ee2026c80bb38b7bd6519d06969459deb6e3390aaf046f4b34"
# Menus/shops/door transitions are intentionally outside this classification.
# The supplemental story/request IDs have concrete trigger-table references
# and verified exact-case GetScriptID returns, but no stock event metadata.
APPEND_SCENES = (
    "AdvResult", "AdvResultAfter", "AdvResultPos", "PictureVisitorFirstEvent",
    "RankUpEvent", "ReportMkrgEvent",
    'Ev_main_013010_battle_lose',
    'Ev_main_013060_respawn',
    'Ev_main_014007',
    'Ev_main_014800_talk_result',
    'Ev_main_031401',
    'Ev_main_060800_talk',
    'Ev_main_076620_leave',
    'Ev_main_087005',
    'Ev_main_087005ex',
    'Ev_sub011_0025',
    'Ev_sub014_0110',
    'Ev_sub020_0010',
    'Ev_sub025_0040',
    'Ev_sub029_0005',
    'Ev_sub029_0010',
    'Ev_sub032_0045',
    'Ev_sub033_0015',
    'Ev_sub110_0021',
    'Ev_sub114_cmn_talk',
    'Ev_sub116_failed',
    'Ev_sub117_failed',
    'Ev_sub122_0010',
    'Ev_sub203_0018',
    'Ev_sub204_0005',
    'Ev_sub206_0005',
    'Ev_sub207_0005',
    'Ev_sub256_0020',
)
EXTRA_SCENES = frozenset({
    "FirstGameStartEvent", "PictureFirstEvent", "FacilityInitEventPhoto",
    "NsRematchBefore", "NsRematchBeforeDPA", "NsRematchWinExtraAct",
    "TutorialNPC_area03_001", "GetMkrgEvent", "GameoverPre", "GimmickArea05S01",
})
# These authored IDs have no matching script resource in the verified 1.1.1
# RomFS. Keep their flags unchanged until their dispatch can be established.
UNSCRIPTED_EVENTS = frozenset({
    "Ev_main_017100", "Ev_main_025800", "Ev_main_026011", "Ev_main_027215",
    "Ev_main_045405", "Ev_main_055200", "Ev_main_060020", "Ev_sub012_0140",
    "Ev_sub012_0170", "Ev_sub_020_0010", "Ev_sub_020_0020", "Ev_sub032_0041",
    "Ev_sub038_0020", "Ev_sub040_0010", "Ev_sub040_0020", "Ev_sub060_0020",
    "Ev_sub100_0020",
})
ADD_SIGNATURE = "20e3569158098a1eac3f1d77b805d99fd5370500f62482ed822fde11818208e8"
START_SIGNATURE = "006b1f97e8887cc0ff5b752f0757d31fd56a632a5add3bb97bcc2e6515349a0f"
CHOICE_MARKER = b"__definitive_choice_pause_v1"
PROMPT_KEY = "__definitive_choice_prompt"
PROMPT_PENDING = "__definitive_choice_prompt_pending"
MESSAGE_SIGNATURE = "30866d6e1fc530bfccceea496894b0b64850c58fd513b8dd6af3ff8d9c1a4aa5"
YES_NO_SIGNATURE = "49de9fcf5c69bfc6561eb6689196be4fb31cf9195df130499881aa81371f2e7a"
RESOURCE_WAIT_SIGNATURE = "4f03f0c3a3a626f6efa3ce469bee2f3e54761e89e2bfea239fca2d19043e6c75"
FADE_IN_SIGNATURE = "d1dd080f29fb984c2cf61a3b8c2ae751a4d6daada51f5ae5d0c7b3ef7279e892"
FADE_OUT_SIGNATURE = "9b8b182200f4458e86424c6d226ee474e1096e83cc607980ac522bcce9005fbb"


def is_scene(name):
    return name not in UNSCRIPTED_EVENTS and (name.startswith(("Ev_main_", "Ev_sub")) or name in EXTRA_SCENES or name in APPEND_SCENES)


def read_event_list(data):
    """Read the verified 14-field event-list FlatBuffer without dependencies."""
    def u16(pos): return struct.unpack_from("<H", data, pos)[0]
    def u32(pos): return struct.unpack_from("<I", data, pos)[0]
    def i32(pos): return struct.unpack_from("<i", data, pos)[0]
    def fields(table):
        vt = table - i32(table)
        size = u16(vt)
        if size < 4 or size > 32 or size % 2:
            raise ValueError("Unexpected event-list vtable")
        return [u16(vt + n) for n in range(4, size, 2)]
    root = u32(0)
    root_fields = fields(root)
    if len(root_fields) != 1 or not root_fields[0]:
        raise ValueError("Unexpected event-list root")
    at = root + root_fields[0]
    vector = at + u32(at)
    count = u32(vector)
    if count > 2000:
        raise ValueError("Unexpected event count")
    records = []
    for n in range(count):
        slot = vector + 4 + n * 4
        table = slot + u32(slot)
        offsets = fields(table)
        offsets += [0] * (14 - len(offsets))
        values = []
        for index, offset in enumerate(offsets):
            if not offset:
                values.append(None)
                continue
            at = table + offset
            if index < 3:
                string = at + u32(at)
                length = u32(string)
                end = string + 4 + length
                if end >= len(data) or data[end] != 0:
                    raise ValueError("Invalid event string")
                values.append(data[string + 4:end].decode("utf-8"))
            elif index == 7:
                values.append(i32(at))
            else:
                value = data[at]
                if value not in (0, 1):
                    raise ValueError("Unexpected event-list boolean")
                values.append(value)
        records.append(values)
    return records


def write_event_list(records):
    """Serialize the same known schema, retaining absent/default fields."""
    data = bytearray(24 + len(records) * 4)
    struct.pack_into("<I", data, 0, 12)
    struct.pack_into("<HHH", data, 6, 6, 8, 4)
    struct.pack_into("<iI", data, 12, 6, 4)
    struct.pack_into("<I", data, 20, len(records))
    offsets = [4, 8, 12, 16, 17, 18, 19, 20, 24, 25, 26, 27, 28, 29]
    for index, values in enumerate(records):
        if len(values) != 14:
            raise ValueError("Unexpected event-list field count")
        data.extend(bytes((-len(data)) % 4))
        vtable = len(data)
        data.extend(struct.pack("<HH14H", 32, 32, *[
            offset if value is not None else 0
            for offset, value in zip(offsets, values)]))
        table = len(data)
        data.extend(bytes(32))
        struct.pack_into("<i", data, table, table - vtable)
        slot = 24 + index * 4
        struct.pack_into("<I", data, slot, table - slot)
        for field, value in enumerate(values):
            if value is None:
                continue
            at = table + offsets[field]
            if field < 3:
                data.extend(bytes((-len(data)) % 4))
                start = len(data)
                encoded = value.encode("utf-8")
                data.extend(struct.pack("<I", len(encoded)) + encoded + b"\0")
                struct.pack_into("<I", data, at, start - at)
            elif field == 7:
                struct.pack_into("<i", data, at, value)
            else:
                data[at] = value
    return bytes(data)


def patch_event_list(data):
    if hashlib.sha256(data).hexdigest() != EVENT_LIST_SHA256:
        raise ValueError("Event list is not the verified 1.1.1 resource")
    original = read_event_list(data)
    changed = copy.deepcopy(original)
    selected = []
    for record in changed:
        if is_scene(record[0]):
            record[6] = 1  # event metadata isSkip -> native EventData +0x62
            selected.append(record[0])
    # FindEventData first looks up the exact requested script hash; absent
    # records inherit Ev_Fallback. Preserve all fallback behavior except skip.
    fallback = next(row for row in original if row[0] == "Ev_Fallback")
    for name in APPEND_SCENES:
        if any(row[0] == name for row in original):
            raise ValueError("Unexpected existing supplemental scene")
        row = copy.deepcopy(fallback)
        row[0], row[6] = name, 1
        changed.append(row)
        selected.append(name)
    result = write_event_list(changed)
    if read_event_list(result) != changed:
        raise AssertionError("Event-list roundtrip changed fields")
    return result, selected


def signature(proto):
    return hashlib.sha256(repr((proto.code, proto.k, proto.np)).encode()).hexdigest()


def _abc(op, a, b=0, c=0):
    return op | (a << 6) | (c << 14) | (b << 23)


def _abx(op, a, bx):
    return op | (a << 6) | (bx << 14)


class _Code:
    def __init__(self):
        self.code, self.labels, self.jumps = [], {}, []
    def emit(self, op, a=0, b=0, c=0):
        self.code.append(_abc(op, a, b, c))
    def jump(self, label):
        self.jumps.append((len(self.code), label))
        self.code.append(0)
    def label(self, label): self.labels[label] = len(self.code)
    def finish(self):
        for pc, label in self.jumps:
            self.code[pc] = _abx(30, 0, self.labels[label] - pc - 1 + 131071)
        return self.code


def temporary_fade_call():
    """Preserve authored fade intent around one wrapper-only presentation call.

    Real RegisterFadeIn/Out mutate only these two booleans. Lua 5.3 pcall
    preserves yields, so native fade waits still finish before returning.
    """
    p = L.Proto()
    p.source, p.line, p.last, p.np, p.va, p.stack = None, 0, 0, 3, 0, 11
    keys = ("MessageCommand", "s_scriptObjectHandle", "GetScriptSkipController",
            "m_isFadeIn", "m_isFadeOut", "pcall", "m_ignoreSkip",
            "__definitive_choice_restore_ignore", CHOICE_MARKER, PROMPT_KEY,
            PROMPT_PENDING, "error")
    p.k = [(4, key.encode() if isinstance(key, str) else key) for key in keys]
    p.k.extend([(1, 0), (0x13, struct.pack("<q", 0))])
    p.upvalues = [(0, 0), (0, 1)]
    p.p, p.lineinfo, p.locvars, p.upnames = [], [], [], []
    rk = {key: 256 + index for index, key in enumerate(keys)}
    e = _Code()
    e.emit(6, 3, 0, rk["MessageCommand"])
    e.emit(7, 3, 3, rk["s_scriptObjectHandle"])
    e.emit(12, 4, 3, rk["GetScriptSkipController"])
    e.emit(36, 4, 2, 2)
    e.emit(7, 5, 4, rk["m_isFadeIn"])
    e.emit(7, 6, 4, rk["m_isFadeOut"])
    e.emit(6, 7, 1, rk["pcall"])
    for target, source in ((8, 0), (9, 1), (10, 2)):
        e.emit(0, target, source)
    e.emit(36, 7, 4, 3)
    e.emit(10, 4, rk["m_isFadeIn"], 5)
    e.emit(10, 4, rk["m_isFadeOut"], 6)
    e.emit(34, 7, 0, 1)
    e.jump("success")
    e.emit(7, 5, 3, rk["__definitive_choice_restore_ignore"])
    e.emit(10, 3, rk["m_ignoreSkip"], 5)
    for key in (CHOICE_MARKER, PROMPT_KEY, PROMPT_PENDING):
        e.emit(10, 3, rk[key], 256 + len(keys))
    e.emit(6, 7, 1, rk["error"])
    e.code.append(_abx(1, 9, len(keys) + 1))
    e.emit(36, 7, 3, 1)
    e.label("success")
    e.emit(38, 8, 2, 0)
    p.code = e.finish()
    return p


def choice_wrapper(original, finish, *, synthetic=False):
    """Wrap the original bytecode, suspending skip around actual choices.

    ContextMenuAdd starts suspension before adding options. ContextMenuStart
    ends it after the user selects, so the requested whole-scene skip resumes.
    Native skip remains latched. It never substitutes the stock skip answer 0.
    Only stale dialogue is closed for context choices: RecoverMessage would
    also close options already being constructed. Native apps recover both.
    BGM/fade recovery and an immediate fade-in make each decision visible.
    """
    expected = START_SIGNATURE if finish else ADD_SIGNATURE
    if (not synthetic and signature(original) != expected) or len(original.upvalues) != 2:
        raise ValueError("Unrecognized context-menu implementation")
    p = copy.deepcopy(original)
    child = copy.deepcopy(original)
    child.upvalues = [(0, i) for i in range(len(original.upvalues))]
    p.p = [child, temporary_fade_call()]
    p.lineinfo, p.locvars, p.upnames = [], [], []
    p.k = []
    def k(value):
        tag = 1 if isinstance(value, bool) else 0x13 if isinstance(value, int) else 4
        payload = int(value) if tag == 1 else struct.pack("<q", value) if tag == 0x13 else value.encode() if isinstance(value, str) else value
        item = (tag, payload)
        if item not in p.k: p.k.append(item)
        return p.k.index(item)
    def rk(value): return 256 + k(value)
    e = _Code()
    n = original.np
    h, active, temp = n, n + 1, n + 2
    def visible_choice_default(controller, scratch, label):
        # A required UI has been shown successfully. If the event never authored
        # either fade direction, use visible continuation when skip resumes.
        # Existing intent and any later authored fade remain authoritative.
        for field in ("m_isFadeIn", "m_isFadeOut"):
            e.emit(7, scratch, controller, rk(field))
            e.emit(34, scratch, 0, 1)
            e.jump(label)
        e.emit(10, controller, rk("m_isFadeIn"), rk(True))
        e.emit(10, controller, rk("m_isFadeOut"), rk(False))
        e.label(label)
    # The verified original functions both capture the command namespace as
    # upvalue 0 and the native Lua environment as upvalue 1.
    e.emit(6, h, 0, rk("MessageCommand"))
    e.emit(7, h, h, rk("s_scriptObjectHandle"))
    e.emit(12, active, h, rk("IsSkip"))
    e.emit(36, active, 2, 2)
    e.emit(34, active, 0, 0)
    e.jump("body")
    e.emit(7, active, h, rk("m_ignoreSkip"))
    e.emit(10, h, rk("__definitive_choice_restore_ignore"), active)
    e.emit(10, h, rk("m_ignoreSkip"), rk(True))
    e.emit(10, h, rk(CHOICE_MARKER), rk(True))
    e.emit(10, h, rk(PROMPT_PENDING), rk(not synthetic))
    e.emit(12, temp, h, rk("GetScriptSkipController"))
    e.emit(36, temp, 2, 2)
    # Keep the controller in 'active'; temporary method calls use temp.
    e.emit(0, active, temp)
    if not synthetic:
        # RecoverMessage's native message-only half preserves an existing
        # context menu when skip arrived between option construction and Start.
        e.emit(6, temp, 1, rk("Global"))
        e.emit(7, temp, temp, rk("GetFieldMessageWindowManager"))
        e.emit(36, temp, 1, 2)
        e.emit(12, temp + 1, temp, rk("IsClosedMessageWindow"))
        e.emit(36, temp + 1, 2, 2)
        e.emit(34, temp + 1, 0, 1)
        e.jump("message_closed")
        e.emit(12, temp + 1, temp, rk("CloseMessageWindow"))
        e.emit(36, temp + 1, 2, 1)
        e.label("message_closed")
    for method in (("RecoverMessage", "RecoverBgm", "RecoverFade") if synthetic else ("RecoverBgm", "RecoverFade")):
        if method == "RecoverFade":
            e.code.append(_abx(44, temp, 1))
            e.emit(12, temp + 1, active, rk(method))
            e.emit(4, temp + 3, 0, 0)
            e.emit(36, temp, 4, 1)
        else:
            e.emit(12, temp, active, rk(method))
            e.emit(36, temp, 2, 1)
    if synthetic:
        # Native apps may create a new message window immediately. Finish the
        # previous close animation first, so it cannot close the app's title.
        e.emit(6, temp, 0, rk("MessageCommand"))
        e.emit(7, temp, temp, rk("MsgClose"))
        e.emit(34, temp, 0, 0)
        e.jump("native_close_fallback")
        e.code.append(_abx(1, temp + 1, k(False)))
        e.emit(36, temp, 2, 1)
        e.jump("native_close_done")
        # Tree-shaken mission-only modules can omit MsgClose. RecoverMessage
        # already requested the native close; wait on that manager directly.
        # Retain stock MsgClose where present, including its lip-sync cleanup.
        e.label("native_close_fallback")
        e.emit(6, temp, 1, rk("Global"))
        e.emit(7, temp, temp, rk("GetFieldMessageWindowManager"))
        e.emit(36, temp, 1, 2)
        e.emit(12, temp + 1, temp, rk("IsClosedMessageWindow"))
        e.emit(36, temp + 1, 2, 2)
        e.emit(34, temp + 1, 0, 0)
        e.jump("native_close_wait")
        e.jump("native_close_done")
        e.label("native_close_wait")
        e.emit(6, temp, 1, rk("_G"))
        e.emit(7, temp, temp, rk("coroutine"))
        e.emit(7, temp, temp, rk("yield"))
        e.emit(36, temp, 1, 1)
        e.jump("native_close_fallback")
        e.label("native_close_done")
    e.code.append(_abx(44, temp, 1))
    e.emit(6, temp + 1, 0, rk("FadeCommand"))
    e.emit(7, temp + 1, temp + 1, rk("FadeIn"))
    e.code.append(_abx(1, temp + 2, k(0)))
    e.code.append(_abx(1, temp + 3, k(0)))
    e.emit(36, temp, 4, 1)
    e.code.append(_abx(44, temp, 1))
    e.emit(6, temp + 1, 0, rk("FadeCommand"))
    e.emit(7, temp + 1, temp + 1, rk("FadeWait"))
    e.emit(4, temp + 2, 1, 0)
    e.emit(36, temp, 4, 1)
    visible_choice_default(active, temp, "entry_intent_known")
    e.label("body")
    if finish:
        # A skip requested after the menu opened must not select its default.
        e.emit(7, active, h, rk(CHOICE_MARKER))
        e.emit(34, active, 0, 1)
        e.jump("invoke")
        e.emit(7, active, h, rk("m_ignoreSkip"))
        e.emit(10, h, rk("__definitive_choice_restore_ignore"), active)
        e.emit(10, h, rk("m_ignoreSkip"), rk(True))
        e.emit(10, h, rk(CHOICE_MARKER), rk(True))
    e.label("invoke")
    if finish and not synthetic:
        # Restore the last requested dialogue beside the explicit options.
        # Replay only the stock presentation function so multi-page text keeps
        # its normal input waits. Yield once more before enabling the options.
        e.emit(7, active, h, rk(PROMPT_PENDING))
        e.emit(34, active, 0, 0)
        e.jump("prompt_done")
        e.emit(6, temp, 0, rk("MessageCommand"))
        e.emit(7, temp, temp, rk("MsgClose"))
        e.code.append(_abx(1, temp + 1, k(False)))
        e.emit(36, temp, 2, 1)
        e.emit(7, active, h, rk(PROMPT_KEY))
        e.emit(34, active, 0, 0)
        e.jump("prompt_clear")
        e.emit(6, temp, 0, rk("MessageCommand"))
        e.emit(7, temp, temp, rk("MsgWin"))
        for i in range(12):
            e.emit(7, temp + 1 + i, active, rk(i + 1))
        e.emit(36, temp, 13, 1)
        e.emit(6, temp, 1, rk("_G"))
        e.emit(7, temp, temp, rk("coroutine"))
        e.emit(7, temp, temp, rk("yield"))
        e.emit(36, temp, 1, 1)
        e.label("prompt_clear")
        e.emit(10, h, rk(PROMPT_PENDING), rk(False))
        e.label("prompt_done")
    # pcall permits coroutine yields in Lua 5.3 and restores our ignore flag
    # if a menu implementation throws; the original exception still propagates.
    e.emit(6, temp, 1, rk("pcall"))
    e.code.append(_abx(44, temp + 1, 0))
    for arg in range(n): e.emit(0, temp + 2 + arg, arg)
    e.emit(36, temp, n + 2, 3)
    if not finish:
        e.emit(34, temp, 0, 1)
        e.jump("return")
    e.emit(7, active, h, rk(CHOICE_MARKER))
    e.emit(34, active, 0, 0)
    e.jump("return")
    e.emit(7, active, h, rk("__definitive_choice_restore_ignore"))
    e.emit(10, h, rk("m_ignoreSkip"), active)
    if finish:
        # The native skip begins with a black screen. RecoverFade deliberately
        # leaves that screen black when the scene's final request is FadeOut.
        # Restore this invariant after presenting a mandatory choice.
        e.emit(34, temp, 0, 0)
        e.jump("clear_marker")
        e.emit(12, temp + 2, h, rk("IsSkip"))
        e.emit(36, temp + 2, 2, 2)
        e.emit(34, temp + 2, 0, 0)
        e.jump("clear_marker")
        e.emit(10, h, rk("m_ignoreSkip"), rk(True))
        # Also cover Plus arriving after an already visible menu opened. The
        # answer has completed, so this is still scoped to mandatory UI.
        e.emit(12, temp + 2, h, rk("GetScriptSkipController"))
        e.emit(36, temp + 2, 2, 2)
        visible_choice_default(temp + 2, temp + 3, "exit_intent_known")
        if not synthetic:
            e.emit(6, temp + 2, 0, rk("MessageCommand"))
            e.emit(7, temp + 2, temp + 2, rk("MsgClose"))
            e.code.append(_abx(1, temp + 3, k(False)))
            e.emit(36, temp + 2, 2, 1)
        e.code.append(_abx(44, temp + 2, 1))
        e.emit(6, temp + 3, 0, rk("FadeCommand"))
        e.emit(7, temp + 3, temp + 3, rk("FadeOut"))
        e.code.append(_abx(1, temp + 4, k(0)))
        e.code.append(_abx(1, temp + 5, k(0)))
        e.emit(36, temp + 2, 4, 1)
        e.code.append(_abx(44, temp + 2, 1))
        e.emit(6, temp + 3, 0, rk("FadeCommand"))
        e.emit(7, temp + 3, temp + 3, rk("FadeWait"))
        e.emit(4, temp + 4, 1, 0)
        e.emit(36, temp + 2, 4, 1)
        e.emit(7, active, h, rk("__definitive_choice_restore_ignore"))
        e.emit(10, h, rk("m_ignoreSkip"), active)
    e.label("clear_marker")
    e.emit(10, h, rk(CHOICE_MARKER), rk(False))
    e.emit(10, h, rk(PROMPT_KEY), rk(False))
    e.emit(10, h, rk(PROMPT_PENDING), rk(False))
    e.label("return")
    e.emit(34, temp, 0, 1)
    e.jump("success")
    e.emit(6, temp, 1, rk("error"))
    e.code.append(_abx(1, temp + 2, k(0)))
    e.emit(36, temp, 3, 1)
    e.label("success")
    e.emit(38, temp + 1, 2, 0)
    p.code = e.finish()
    p.stack = max(original.stack, temp + n + 2, temp + 13)
    return p



def message_capture_wrapper(original):
    """Remember the latest display request without changing stock skip behavior."""
    if signature(original) != MESSAGE_SIGNATURE or len(original.upvalues) != 2:
        raise ValueError("Unrecognized message-window implementation")
    p = copy.deepcopy(original)
    child = copy.deepcopy(original)
    child.upvalues = [(0, 0), (0, 1)]
    p.p = [child]
    p.lineinfo, p.locvars, p.upnames = [], [], []
    p.k = [(4, b"MessageCommand"), (4, b"s_scriptObjectHandle"), (4, PROMPT_KEY.encode())]
    p.k += [(0x13, struct.pack("<q", i)) for i in range(1, 13)]
    n = original.np
    code = [_abc(6, n, 0, 256), _abc(7, n, n, 257), _abc(11, n + 1, 0, 0)]
    for i in range(12): code.append(_abc(10, n + 1, 259 + i, i))
    code.append(_abc(10, n, 258, n + 1))
    code.append(_abx(44, n, 0))
    for i in range(n): code.append(_abc(0, n + 1 + i, i))
    code.extend([_abc(37, n, n + 1, 0), _abc(38, n, 0, 0)])
    p.code, p.stack = code, max(original.stack, 2 * n + 1)
    return p


def patch_message_capture(root):
    matches = [proto for _, proto in L.walk(root) if signature(proto) == MESSAGE_SIGNATURE]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous message-window implementation")
    wrapped = message_capture_wrapper(matches[0])
    matches[0].__dict__.update(wrapped.__dict__)
    return 1


FIRST_GAME_SHA256 = "2847c416fe32720d5da0d2f811c63494f0d35832772c1627ea77d3cda703483b"
NATIVE_CHOICES = frozenset({b"EventLanSel", b"EventPSel", b"EventNameEdit", b"EventPSelConfirm"})


def native_choice_original(class_name):
    """The verified native CallEvent + mandatory coroutine yield, as a closure."""
    p = L.Proto()
    p.source, p.line, p.last, p.np, p.va, p.stack = None, 0, 0, 0, 0, 2
    p.k = [(4, v) for v in (class_name, b"CallEvent", b"_G", b"coroutine", b"yield")]
    p.upvalues = [(0, 0), (0, 1)]  # command namespace, native environment
    p.p, p.lineinfo, p.locvars, p.upnames = [], [], [], []
    p.code = [_abc(6, 0, 1, 256), _abc(7, 0, 0, 257), _abc(36, 0, 1, 1),
              _abc(6, 0, 1, 258), _abc(7, 0, 0, 259), _abc(7, 0, 0, 260),
              _abc(36, 0, 1, 1), _abc(38, 0, 1, 0)]
    return p


def patch_native_choices(root, original_data):
    matches = []
    for path, proto in list(L.walk(root)):
        for pc, word in enumerate(proto.code):
            if word & 63 != 6:
                continue
            reg, native_up, const = (word >> 6) & 255, (word >> 23) & 511, (word >> 14) & 511
            if const < 256 or const - 256 >= len(proto.k):
                continue
            tag, name = proto.k[const - 256]
            if tag not in (4, 20) or name not in NATIVE_CHOICES:
                continue
            # Exact seven-word CallEvent/yield pair, so replacing in place does
            # not alter any existing branch destinations or story instructions.
            block = proto.code[pc:pc + 7]
            def key(word, proto=proto):
                index = (word >> 14) & 511
                return proto.k[index - 256][1] if index >= 256 else None
            valid = len(block) == 7 and (block[1] & 63) == 7 and key(block[1]) == b"CallEvent"
            valid = valid and block[2] == _abc(36, reg, 1, 1)
            valid = valid and (block[3] & 63) == 6 and key(block[3]) == b"_G"
            valid = valid and (block[4] & 63) == 7 and key(block[4]) == b"coroutine"
            valid = valid and (block[5] & 63) == 7 and key(block[5]) == b"yield"
            valid = valid and block[6] == _abc(36, reg, 1, 1)
            if not valid:
                # GetResult references to the same classes are not entry calls.
                continue
            matches.append((proto, pc, reg, native_up, name))
    if not matches:
        return 0
    if hashlib.sha256(original_data).hexdigest() != FIRST_GAME_SHA256 or len(matches) != 4:
        raise ValueError("Unrecognized native identity-choice script")
    for proto, pc, reg, native_up, name in matches:
        # firstgamestartevent Body captures native environment at upvalue 0
        # and the Haxe command namespace at upvalue 1.
        if native_up != 0 or len(proto.upvalues) != 3:
            raise ValueError("Unexpected first-game script captures")
        wrapper = choice_wrapper(native_choice_original(name), True, synthetic=True)
        wrapper.upvalues = [(0, 1), (0, 0)]
        child_index = len(proto.p)
        proto.p.append(wrapper)
        proto.code[pc:pc + 7] = [_abx(44, reg, child_index), _abc(36, reg, 1, 1)] + [_abc(0, reg, reg)] * 5
    return len(matches)



NATIVE_APP_SIGNATURES = {
    b"EventMssnNotify": frozenset({
        "00834b86c5f2d260d84179e456e663467262ef54f7d69f8e7c9aecf14efbd689",
        "c4b94521bb2c2bc694b960940f06542518d742b3cc6971be00811548ce1f3b9d",
    }),
    b"EventURankUp": "a6827874a97e6f839e804148a1b1bddd0fd3e5a2c1745e514d22c8d6d3ebd77f",
    b"IsItemDescColosed": "9fe5efc30fccb707fce3721eced333c634bded527666adeca488bb7d05b30a02",
    b"EventAdvresult": "26f49da79a78cb0857422114dcdde81507d0cc1ff601d3d97f61744dea97d8fb",
    b"__haxe_export_StartMenuEvent": "957b439d8a0421ebb3c7324c4d896bcfee12913a8a6ec141546823359d8964ad",
    b"IsMenuEventExecuting": "d064eb1f90c8fbe7b7ca33c5a43038bf5acda834f73ed0372769fd00f4244a8a",
    b"EventShowTip": "f953b390ec4724b9fbda1a52e936b65f6dcb91da3cbbb9de62a9dd00aefa6a76",
    b"SelectModeBoxCall": "a969d9f45f25389825cec0fffffdc46aa526fd61a8f4de24fc47357aad7353a5",
    b"SerialInputCall": "c32fe8c9943f8ee14620554d394ce8418ff00028f1e49b636af92ae0074067e1",
    b"MapCall": "82fdb2f9bb324a22e641ef966e079969a8d7dc41385c5021f834f84d2689b92b",
}


def app_signatures(method):
    value = NATIVE_APP_SIGNATURES[method]
    return {value} if isinstance(value, str) else value


def native_app_wrapper(original, command_capture, *, finish=True):
    """Normalize a verified native app/yield helper to the wrapper's captures."""
    if len(original.upvalues) not in (1, 2) or original.p:
        raise ValueError("Unexpected native-app helper captures")
    if len(original.upvalues) == 2 and original.upvalues[1] != command_capture:
        raise ValueError("Unexpected native-app command namespace")
    normalized = copy.deepcopy(original)
    normalized.upvalues = [command_capture, original.upvalues[0]]
    for pc, word in enumerate(normalized.code):
        if word & 63 == 6:
            old_up = (word >> 23) & 511
            if old_up >= len(original.upvalues):
                raise ValueError("Unexpected native-app helper environment")
            normalized.code[pc] = (word & ~(511 << 23)) | ((1 - old_up) << 23)
        elif word & 63 in (5, 8, 9):
            raise ValueError("Unexpected direct native-app upvalue access")
    return choice_wrapper(normalized, finish, synthetic=True)


def patch_native_app_helpers(root):
    matches = []
    for _, proto in list(L.walk(root)):
        strings = {v for t, v in proto.k if t in (4, 20)}
        if len(proto.code) >= 30:
            continue
        methods = strings & NATIVE_APP_SIGNATURES.keys()
        if not methods:
            continue
        if len(methods) != 1 or signature(proto) not in app_signatures(next(iter(methods))):
            raise ValueError("Unrecognized native decision-app helper")
        matches.append((proto, next(iter(methods))))
    if not matches:
        return 0
    recover = [proto for _, proto in L.walk(root)
               if {b"m_isFadeOut", b"m_isFadeIn", b"FadeCommand", b"FadeWait", b"FadeIn"}
               == {v for t, v in proto.k if t in (4, 20)}]
    if len(recover) != 1 or len(recover[0].upvalues) != 1:
        raise ValueError("Cannot locate command namespace for native decision app")
    capture = recover[0].upvalues[0]
    for proto, method in matches:
        wrapped = native_app_wrapper(proto, capture, finish=method != b"__haxe_export_StartMenuEvent")
        proto.__dict__.update(wrapped.__dict__)
    return len(matches)


def protect_yes_no(original):
    """Remove only the stock skip=>true shortcut; retain resource loading/UI."""
    if signature(original) != YES_NO_SIGNATURE:
        raise ValueError("Unrecognized YesNoWin implementation")
    p = copy.deepcopy(original)
    expected = [_abc(34, 5, 0, 0), _abx(30, 0, 131073),
                _abc(3, 5, 1, 0), _abc(38, 5, 2, 0)]
    if p.code[10:14] != expected:
        raise ValueError("Unexpected YesNoWin early-return layout")
    p.code[10:14] = [_abc(0, 5, 5)] * 4
    return p


def patch_yes_no(root):
    count = 0
    for _, proto in list(L.walk(root)):
        strings = {v for t, v in proto.k if t in (4, 20)}
        if {b"msg_common_scr_yes", b"msg_common_scr_no", b"ContextMenuStart"} <= strings and b"IsSkip" in strings:
            wrapped = protect_yes_no(proto)
            proto.__dict__.update(wrapped.__dict__)
            count += 1
    return count



def patch_resource_readiness(root):
    """Keep async message loading ahead of use/unload during event skipping.

    ExtraMsgLoadWait's stock IsSkip exit can return in the same update as
    LoadMessageResource. ItemGetMessageEx then unloads ItemEvent, while its
    FsSubThread task still needs the owner. Medi's duplicate Gracidea reward
    reaches that sequence immediately. Preserve the real readiness predicate,
    coroutine yields and stock timeout; bypass only the skip-dependent exit.
    """
    count = 0
    for _, proto in L.walk(root):
        strings = {v for t, v in proto.k if t in (4, 20)}
        if not {b"IsLoadedMessageResource", b"IsSkip"} <= strings:
            continue
        if signature(proto) != RESOURCE_WAIT_SIGNATURE or proto.code[12] != _abx(30, 0, 131080):
            raise ValueError("Unrecognized asynchronous message-resource wait")
        # TEST must still be followed by JMP in the Lua5.3 VM. A zero-offset
        # JMP continues into the yield path whether IsSkip is true or false.
        proto.code[12] = _abx(30, 0, 131071)
        count += 1
    return count


def patch_fade_tracking(root):
    """Remember the latest authored fade even before the player presses Plus.

    Native skip blacks out independently of Lua. Stock FadeIn/FadeOut only
    register recovery intent while skipping, so a late skip after the last
    FadeIn can finish successfully but leave the native black fade active.
    Move the existing registration before IsSkip; keep both native request
    branches and the skip return unchanged. An authored outgoing FadeOut
    therefore still stays black for the following event/transition.
    """
    count = 0
    for _, proto in L.walk(root):
        strings = {v for t, v in proto.k if t in (4, 20)}
        fade_in = {b"GetScriptSkipController", b"RegisterFadeIn", b"RequestIn"} <= strings
        fade_out = {b"GetScriptSkipController", b"RegisterFadeOut", b"RequestOut"} <= strings
        if not fade_in and not fade_out:
            continue
        expected = FADE_IN_SIGNATURE if fade_in else FADE_OUT_SIGNATURE
        start = 0 if fade_in else 6
        if fade_in == fade_out or signature(proto) != expected:
            raise ValueError("Unrecognized authored fade recovery helper")
        before = proto.code
        proto.code = (before[:start] + before[start + 6:start + 12]
                      + before[start:start + 6] + before[start + 12:])
        # TEST's adjacent JMP now bypasses only the unchanged skip RETURN.
        proto.code[start + 11] = _abx(30, 0, 131072)
        count += 1
    return count


def patch_choices(data):
    header, root = L.read(data)
    count = 0
    for path, proto in list(L.walk(root)):
        strings = {v for t, v in proto.k if t in (4, 20)}
        if CHOICE_MARKER in strings:
            raise ValueError("Choice script is already patched")
        finish = b"GetContextMenuResult" in strings and b"ShowContextMenu" in strings and b"IsSkip" in strings
        add = b"SetContextMenuItem" in strings and b"CreateContextMenu" in strings
        if add or finish:
            patched = choice_wrapper(proto, finish)
            proto.__dict__.update(patched.__dict__)
            count += 1
    if count not in (0, 2):
        raise ValueError("Expected a paired context-menu implementation")
    if count:
        count += patch_message_capture(root)
    count += patch_yes_no(root)
    count += patch_native_choices(root, data)
    count += patch_native_app_helpers(root)
    count += patch_resource_readiness(root)
    count += patch_fade_tracking(root)
    return L.write(header, root), count


def build(romfs, overlay):
    data, scenes = patch_event_list((romfs / EVENT_LIST).read_bytes())
    outputs = {EVENT_LIST: data}
    patched_scripts = 0
    for name in scenes:
        relative = SCRIPTS / (name.lower() + ".blua")
        source = romfs / relative
        if not source.exists():
            raise ValueError("Missing event script: " + str(relative))
        patched, count = patch_choices(source.read_bytes())
        if count:
            outputs[relative] = patched
            patched_scripts += 1
    # Validate every input and destination before writing any output.
    if romfs.resolve() == overlay.resolve() or romfs.resolve() in overlay.resolve().parents:
        raise ValueError("Overlay must differ from source RomFS and remain outside it")
    for relative, data in outputs.items():
        target = overlay / relative
        if target.resolve() == (romfs / relative).resolve():
            raise ValueError("Overlay target aliases source RomFS: " + str(relative))
        if target.exists() and target.read_bytes() != data:
            raise ValueError("Conflicting existing overlay: " + str(relative))
    for relative, data in outputs.items():
        target = overlay / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return len(scenes), patched_scripts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("romfs", type=Path)
    parser.add_argument("overlay", type=Path)
    args = parser.parse_args()
    scenes, scripts = build(args.romfs, args.overlay)
    print(f"Enabled skip for {scenes} story/request scenes; protected choices in {scripts} scripts")


if __name__ == "__main__": main()
