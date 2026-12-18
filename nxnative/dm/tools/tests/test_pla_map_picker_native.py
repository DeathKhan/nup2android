"""Execute the map-only layout hooks, lifecycle guards and UI call ABI."""
import hashlib
import importlib
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
PROFILE = TOOLS.parent / "games/01001F5010DFA000"
sys.path[:0] = [str(TOOLS), str(PROFILE)]
mod = importlib.import_module("map_picker_patches")
generator = importlib.import_module("generate_map_picker_code")
generated = importlib.import_module("map_picker_code")
try:
    uc: Any = importlib.import_module("unicorn")
    arm: Any = importlib.import_module("unicorn.arm64_const")
except ImportError:
    uc = arm = None


class Context:
    state = 0x5100000
    def __init__(self):
        self.words, self.patches, self.sites = [], [], []
    def here(self):
        return 0x5000000 + 4 * len(self.words)
    def emit(self, word):
        self.words.append(word)
    def site(self, address, signature):
        self.sites.append((address, signature))
    def put(self, address, words, description):
        self.patches.append((address, words, description))


class Guards(unittest.TestCase):
    def test_setting_and_all_site_guards(self):
        ctx = Context()
        with patch.dict(os.environ, {mod.ENV: "0"}):
            mod.apply(ctx)
        self.assertFalse(ctx.words or ctx.sites or ctx.patches)
        for setting in ("", "yes", "2"):
            with patch.dict(os.environ, {mod.ENV: setting}), self.assertRaises(ValueError):
                mod.apply(ctx)
        with patch.dict(os.environ, {mod.ENV: "1"}):
            mod.apply(ctx)
        self.assertEqual(ctx.sites, [(a, s) for _, a, s in mod.SITES] + list(mod.EXTRA_GUARDS))
        self.assertEqual(len(ctx.patches), 11)
        self.assertEqual((mod.QUESTION_STATE_OFFSET, mod.QUESTION_STATE_SIZE), (0x468, 0x28))
        self.assertEqual((mod.STATE_OFFSET, mod.STATE_SIZE), (0x460, 8))
        for bad in [(a, s) for _, a, s in mod.SITES] + list(mod.EXTRA_GUARDS):
            failed = Context()
            def reject(address, signature, rejected=bad[0]):
                if address == rejected:
                    raise ValueError("signature")
            failed.site = reject
            with patch.dict(os.environ, {mod.ENV: "1"}), self.assertRaises(ValueError):
                mod.apply(failed)
            self.assertFalse(failed.words or failed.patches)

    def test_generated_words_match_assembly(self):
        generator.DIST.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=generator.DIST) as directory:
            content = generator.generated(*generator.compile_hooks(Path(directory)))
        assert generated.__file__ is not None
        self.assertEqual(content, Path(generated.__file__).read_text())


@unittest.skipUnless(os.environ.get("PLA_ROMFS"), "set PLA_ROMFS for original corner geometry")
class AuthoredCorner(unittest.TestCase):
    def test_question_parent_contains_all_visible_parts_and_is_not_animated(self):
        def sections(data):
            pos = struct.unpack_from("<H", data, 6)[0]
            while pos < len(data):
                size = struct.unpack_from("<I", data, pos+4)[0]
                self.assertGreaterEqual(size, 8)
                self.assertLessEqual(pos+size, len(data))
                yield data[pos:pos+4], data[pos:pos+size]
                pos += size

        for directory, stem, expected, window in (
            ("msg", "msg_00", "c53fa592525982641ce3a547c0ff1e765fa1e6fa200ee9b839cb98a9ef0a158c", "W_00"),
            ("msg_sys", "msg_sys_00", "fa7f853a4210b0fe9fbbdb9b69c77f143d0d38ef16b2fc52e299d8f0181e5682", "W_bg_00"),
        ):
            with self.subTest(asset=stem):
                archive = (Path(os.environ["PLA_ROMFS"]) /
                           f"bin/appli/{directory}/bin/{stem}.arc").read_bytes()
                self.assertEqual(hashlib.sha256(archive).hexdigest(), expected)
                self.assertEqual(archive[:4], b"SARC")
                count = struct.unpack_from("<H", archive, 0x1a)[0]
                base = struct.unpack_from("<I", archive, 0xc)[0]
                strings = 0x28+count*16
                members = {}
                for index in range(count):
                    _, attr, start, end = struct.unpack_from("<4I", archive, 0x20+16*index)
                    name_at = strings+4*(attr & 0xffffff)
                    name = archive[name_at:archive.index(0, name_at)].decode("ascii")
                    members[name] = archive[base+start:base+end]
                parents, ancestors, panes, last = [], {}, {}, ""
                for tag, raw in sections(members[f"blyt/{stem}.bflyt"]):
                    if tag == b"pas1":
                        parents.append(last)
                    elif tag == b"pae1":
                        parents.pop()
                    elif tag in (b"pan1", b"pic1", b"txt1", b"wnd1", b"prt1", b"bnd1"):
                        last = raw[12:36].split(b"\0")[0].decode("ascii")
                        ancestors[last], panes[last] = tuple(parents), raw
                for name in (window, "T_00", "T_01", "L_cursor_00"):
                    self.assertIn("all", ancestors[name])
                for name in ("RootPane", "all"):
                    self.assertEqual(struct.unpack_from("<2f", panes[name], 68), (1, 1))
                self.assertEqual(struct.unpack_from("<3f", panes["all"], 44), (0, 0, 0))
                # Native +Y points up: the nameplate is above the body,
                # and the first text row has a larger Y than the second.
                for name, expected_y in ((window, -363), ("W_base_name_00", -257),
                                         ("T_00", -329), ("T_01", -389)):
                    self.assertEqual(struct.unpack_from("<f", panes[name], 48)[0], expected_y)
                self.assertEqual(struct.unpack_from("<2f", panes["RootPane"], 76), (1920, 1080))
                for name, data in members.items():
                    # Bundled message_cursor animations target their own linked
                    # child root, also named all; only this layout's animations
                    # can overwrite the question parent.
                    if not name.startswith("anim/"+stem+"_") or not name.endswith(".bflan"):
                        continue
                    for tag, raw in sections(data):
                        if tag != b"pai1":
                            continue
                        count = struct.unpack_from("<H", raw, 0xe)[0]
                        offsets = struct.unpack_from("<I", raw, 0x10)[0]
                        for index in range(count):
                            entry = struct.unpack_from("<I", raw, offsets+4*index)[0]
                            self.assertNotEqual(raw[entry:entry+28].split(b"\0")[0], b"all")

    def test_frame_three_translation_mirror_and_window_origin(self):
        archive = (Path(os.environ["PLA_ROMFS"]) /
                   "bin/appli/uikit/context/bin/context_00.arc").read_bytes()
        self.assertEqual(hashlib.sha256(archive).hexdigest(),
                         "1e6a4aafa5f9e173ef58a687a51f1e62eab1bfa9bc7ac1b914e0883a3c80b31c")
        # These offsets belong only to the exact pinned 1.1.1 SARC above.
        layout = archive[0x1260:0x2ef0]
        self.assertEqual(layout[:4], b"FLYT")
        window = layout[0xa68:]
        self.assertEqual(window[12:36].split(b"\0")[0], b"W_window_00")
        self.assertEqual(window[9], 0x05)  # native142da4: X/Y value1 -> local0
        self.assertEqual(struct.unpack_from("<3f", window, 44), (0, 0, 0))
        # Root/all/scale/cursor-parent/window ancestors have no .75 transform.
        for offset in (0x6d4, 0x8a4, 0x954, 0x9b0, 0xa0c, 0xa68):
            self.assertEqual(struct.unpack_from("<2f", layout, offset+68), (1, 1))
        animation = archive[0x12230:0x12230+520]
        self.assertEqual(animation[:4], b"FLAN")
        pos = struct.unpack_from("<H", animation, 6)[0]
        while animation[pos:pos+4] != b"pai1":
            size = struct.unpack_from("<I", animation, pos+4)[0]
            self.assertGreaterEqual(size, 8)
            pos += size
            self.assertLess(pos, len(animation))
        section = animation[pos:]
        count = struct.unpack_from("<H", section, 0xe)[0]
        offsets = struct.unpack_from("<I", section, 0x10)[0]
        tracks = {}
        for index in range(count):
            content = struct.unpack_from("<I", section, offsets+4*index)[0]
            name = section[content:content+28].split(b"\0")[0].decode("ascii")
            for info_index in range(section[content+28]):
                info = content+struct.unpack_from("<I", section, content+32+4*info_index)[0]
                self.assertEqual(section[info:info+4], b"FLPA")
                for track_index in range(section[info+4]):
                    track = info+struct.unpack_from("<I", section, info+8+4*track_index)[0]
                    _, target, curve, _, key_count, _, keys = struct.unpack_from(
                        "<BBBBHHI", section, track)
                    self.assertEqual(curve, 2)
                    # Duplicate frame keys are ordered; last is the settled corner.
                    values = [struct.unpack_from("<fff", section, track+keys+12*k)
                              for k in range(key_count)]
                    self.assertLessEqual(values[-1][0], 3)
                    tracks[name, target] = values[-1][1]
        self.assertEqual([tracks["N_cursorParent", i] for i in (0, 1)], [45, -45])
        self.assertEqual([tracks["N_scale_01", i] for i in (6, 7)], [-1, -1])


@unittest.skipUnless(os.environ.get("PLA_MAIN") and uc is not None,
                     "set PLA_MAIN and install Unicorn")
class NativeLayout(unittest.TestCase):
    VIEW, HELPER, MENU, UI, VT = [0x600000 + i*0x1000 for i in range(5)]
    SP, CALLEE, SETTER = 0x60e000, 0x610000, 0x610100
    STATE = 0x5100460
    ACTOR, LAYOUT, PANE, ENGINE = [0x605000+i*0x1000 for i in range(4)]

    @classmethod
    def setUpClass(cls):
        cls.original = Path(os.environ["PLA_MAIN"]).read_bytes()
        cls.ctx = Context()
        with patch.dict(os.environ, {mod.ENV: "1"}):
            mod.apply(cls.ctx)
        for address, signature in [(a, s) for _, a, s in mod.SITES] + list(mod.EXTRA_GUARDS):
            assert cls.original[address:address+len(bytes.fromhex(signature))].hex() == signature

    def setUp(self):
        self.u = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_ARM)
        pages = {a & ~0xfff for _, a, _ in mod.SITES}
        pages |= {0x5100000, mod.PANE_LOOKUP & ~0xfff}
        pages |= set(range(0x5000000, 0x5000000+4*len(self.ctx.words), 0x1000))
        for page in pages:
            self.u.mem_map(page, 0x1000)
        self.u.mem_map(0x600000, 0x20000)
        self.u.mem_write(0x5000000, struct.pack("<%dI" % len(self.ctx.words), *self.ctx.words))
        for _, a, signature in mod.SITES:
            self.u.mem_write(a, self.original[a:a+len(bytes.fromhex(signature))])
        for a, words, _ in self.ctx.patches:
            self.u.mem_write(a, struct.pack("<%dI" % len(words), *words))
        self.u.mem_write(0x270b204, self.original[0x270b204:0x270b230])
        self.u.mem_write(0x270b338, self.original[0x270b338:0x270b33c])
        self.u.mem_write(self.CALLEE, struct.pack("<I", 0xd65f03c0))
        self.u.mem_write(self.SETTER, struct.pack("<I", 0xd65f03c0))
        self.u.mem_write(mod.PANE_LOOKUP, struct.pack("<I", 0xd65f03c0))
        self.put(self.VIEW+0x5b0, self.ACTOR)
        self.put(self.ACTOR+0xc8, self.LAYOUT)
        self.put(self.LAYOUT+0x88, self.ENGINE)
        self.put(self.ENGINE+0x18, self.ENGINE+0x100)
        self.u.mem_write(self.PANE+0x30, struct.pack("<3I", 0, 0xc3660000, 0x12345678))
        self.lookup_result = self.PANE
        self.lookups = []
        self.put(self.VIEW+0x5c0, self.HELPER)
        self.put(self.VIEW+0x5e0, 1, 1)
        self.put(self.HELPER+0x18, self.MENU)
        self.put(self.MENU+0xe8, self.UI)
        self.put(self.UI, self.VT)
        self.put(self.VT+0x28, self.SETTER)
        self.put(self.MENU+0xf0, 3, 4)
        self.u.mem_write(self.MENU+0x460, struct.pack("<4f", 630, -230, 0, 0))
        self.u.mem_write(self.SP+0x20, struct.pack("<4f", 264, 208, 0, 0))
        self.calls = []
        self.callee_calls = 0
        self.clobber = False
        self.u.hook_add(uc.UC_HOOK_CODE, self.observe)

    def put(self, address, value, size=8):
        self.u.mem_write(address, value.to_bytes(size, "little"))
    def get(self, address, size=8):
        return int.from_bytes(self.u.mem_read(address, size), "little")
    def reg(self, i):
        return getattr(arm, "UC_ARM64_REG_X%d" % i)
    def observe(self, u, address, size, _):
        if address == self.CALLEE:
            self.callee_calls += 1
        if address == mod.PANE_LOOKUP:
            self.lookups.append((u.reg_read(self.reg(0)),
                                 bytes(u.mem_read(u.reg_read(self.reg(1)), 4))))
            if self.clobber:
                for i in range(19):
                    u.reg_write(self.reg(i), 0xbeef000+i)
                for i in list(range(8))+list(range(16, 32)):
                    u.reg_write(getattr(arm, "UC_ARM64_REG_Q%d" % i), 0xbeef000+i)
                u.reg_write(arm.UC_ARM64_REG_NZCV, 0x60000000)
            u.reg_write(self.reg(0), self.lookup_result)
        if address == self.SETTER:
            self.calls.append((u.reg_read(self.reg(0)), u.reg_read(self.reg(1)),
                               bytes(u.mem_read(u.reg_read(self.reg(2)), 16))))
            if self.clobber:
                # Deliberately use every ABI-volatile integer/SIMD register plus
                # flags. The hook must restore the interrupted native sequence.
                for i in range(19):
                    u.reg_write(self.reg(i), 0xdead000+i)
                for i in list(range(8))+list(range(16, 32)):
                    u.reg_write(getattr(arm, "UC_ARM64_REG_Q%d" % i), 0xdead000+i)
                u.reg_write(arm.UC_ARM64_REG_NZCV, 0x60000000)
                u.reg_write(arm.UC_ARM64_REG_FPSR, 1)
                u.reg_write(arm.UC_ARM64_REG_FPCR, 0)

    def seed(self, changes):
        for i in range(31):
            self.u.reg_write(self.reg(i), 0xabc000+i)
        for i in range(32):
            self.u.reg_write(getattr(arm, "UC_ARM64_REG_Q%d" % i),
                             (0x123456789abcde << 64) | i)
        self.u.reg_write(arm.UC_ARM64_REG_SP, self.SP)
        self.u.reg_write(arm.UC_ARM64_REG_NZCV, 0xa0000000)
        self.u.reg_write(arm.UC_ARM64_REG_FPSR, 0x10)
        self.u.reg_write(arm.UC_ARM64_REG_FPCR, 0x1000000)
        for i, value in changes.items():
            self.u.reg_write(self.reg(i), value)

    def run_hook(self, name, changes=None):
        defaults = {"show": {19: self.VIEW, 0: self.VIEW, 8: self.CALLEE},
                    "center": {19: self.MENU}, "context_destroy": {0: self.MENU},
                    "setup": {0: self.MENU, 30: 0x270b22c},
                    "reset": {0: self.VIEW}, "finished": {27: self.VIEW},
                    "actor_release": {0: self.VIEW}, "view_destroy": {0: self.VIEW},
                    "small_view_destroy": {0: self.VIEW}, "map_view_destroy": {0: self.VIEW}}
        regs = defaults.get(name, {}).copy()
        regs.update(changes or {})
        self.seed(regs)
        before = [self.u.reg_read(self.reg(i)) for i in range(31)]
        simd = [self.u.reg_read(getattr(arm, "UC_ARM64_REG_Q%d" % i)) for i in range(32)]
        a = next(a for n, a, _ in mod.SITES if n == name)
        self.u.emu_start(a, a+4, count=1000)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_PC), a+4)
        expected = before.copy()
        if name == "show":
            expected[30] = a+4
        if name == "center":
            expected[21] = self.get(self.MENU+0xf0, 4)
        if name == "finished":
            expected[24] = before[25]
        self.assertEqual([self.u.reg_read(self.reg(i)) for i in range(31)], expected)
        self.assertEqual([self.u.reg_read(getattr(arm, "UC_ARM64_REG_Q%d" % i)) for i in range(32)], simd)
        frame = {"reset": 32, "map_destroy": 32, "context_destroy": 96, "setup": 32, "actor_release": 32, "view_destroy": 96,
                 "small_view_destroy": 32, "map_view_destroy": 32}.get(name, 0)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_SP), self.SP-frame)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_NZCV), 0xa0000000)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_FPSR), 0x10)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_FPCR), 0x1000000)

    def test_exact_map_call_marks_only_successful_nonempty_context(self):
        self.run_hook("show")
        self.assertEqual(self.callee_calls, 1)
        self.assertEqual(self.get(self.STATE), self.MENU)
        for address, size in ((self.VIEW+0x5e0, 1), (self.VIEW+0x5c0, 8), (self.HELPER+0x18, 8)):
            with self.subTest(address=address):
                previous = self.get(address, size)
                self.put(address, 0, size)
                self.put(self.STATE, self.MENU)
                self.run_hook("show")
                self.assertEqual(self.get(self.STATE), 0)
                self.put(address, previous, size)

    def test_unmarked_or_other_context_does_not_call_ui_or_change_cache(self):
        original = bytes(self.u.mem_read(self.MENU+0x460, 16))
        for token in (0, self.MENU+0x800, 0xfffffffffffffff0):
            self.put(self.STATE, token)
            self.run_hook("center")
            self.assertEqual(self.get(self.STATE), token)
            self.assertEqual(bytes(self.u.mem_read(self.MENU+0x460, 16)), original)
        self.assertFalse(self.calls)

    def test_native_width_variants_keep_alignment_inset_and_preserve_zw(self):
        # Preserve even noncanonical cache z/w bit patterns; the real layout uses0.
        other = struct.pack("<2I", 0x12345678, 0x87654321)
        for width in (210.0, 263.0, 352.0, 420.5, 800.0):
            with self.subTest(width=width):
                self.u.mem_write(self.MENU+0x460, struct.pack("<2f", 630, -230)+other)
                self.u.mem_write(self.SP+0x20, struct.pack("<4f", width, 208, 0, 0))
                self.run_hook("show")
                self.run_hook("center")
                vector = struct.pack("<2f", width/2-355, -166)+other
                self.assertEqual(self.calls[-1], (self.UI, self.MENU+0xa8, vector))
                self.assertEqual(bytes(self.u.mem_read(self.MENU+0x460, 16)), vector)
                self.assertEqual(self.get(self.STATE), 0)
                count = len(self.calls)
                self.run_hook("center")
                self.assertEqual(len(self.calls), count)  # no cumulative shift
                root_x = struct.unpack("<f", vector[:4])[0]
                # The settled corner pattern mirrors the window at X=+45.
                # Keep it centered for different text widths; .75 scaling fails.
                self.assertEqual(root_x+45-width/2, -310)
                self.assertNotEqual(root_x, width*.75/2)

    def test_question_and_choice_y_offsets_preserve_native_gap(self):
        for question_y, choice_y in ((0.0, -230.0), (-40.5, 10.5), (128.0, 384.0)):
            with self.subTest(question_y=question_y, choice_y=choice_y):
                self.run_hook("reset")
                self.u.mem_write(self.PANE+0x30, struct.pack("<3f", 0, question_y, 7))
                self.u.mem_write(self.MENU+0x460, struct.pack("<4f", 630, choice_y, 0, 0))
                self.run_hook("show")
                self.run_hook("center")
                question_after = struct.unpack("<f", bytes(self.u.mem_read(self.PANE+0x34, 4)))[0]
                choice_after = struct.unpack("<f", bytes(self.u.mem_read(self.MENU+0x464, 4)))[0]
                self.assertEqual(question_after, question_y+64)
                self.assertEqual(choice_after, choice_y+64)
                self.assertEqual(choice_after-question_after, choice_y-question_y)
                self.assertEqual(struct.unpack("<f", bytes(self.u.mem_read(self.PANE+0x38, 4)))[0], 7)

    def test_invalid_width_or_interface_consumes_without_mutating_layout(self):
        original = bytes(self.u.mem_read(self.MENU+0x460, 16))
        for width in (-1.0, 0.0, math.nan, math.inf, 1921.0):
            self.u.mem_write(self.SP+0x20, struct.pack("<4f", width, 208, 0, 0))
            self.run_hook("show")
            self.run_hook("center")
            self.assertEqual(self.get(self.STATE), 0)
            self.assertEqual(bytes(self.u.mem_read(self.MENU+0x460, 16)), original)
        for address in (self.MENU+0xe8, self.UI, self.VT+0x28):
            old = self.get(address)
            self.put(address, 0)
            self.run_hook("show")
            self.run_hook("center")
            self.assertEqual(self.get(self.STATE), 0)
            self.put(address, old)
        self.assertFalse(self.calls)

    def test_messageview_setup_reuse_cannot_inherit_a_pending_map_token(self):
        self.run_hook("show")
        self.run_hook("reset")  # same MessageView/underlying instance reused elsewhere
        self.run_hook("center")
        self.assertEqual(self.get(self.STATE), 0)
        self.assertFalse(self.calls)

    def test_cancel_map_destroy_and_matching_context_destroy_clear(self):
        for lifecycle in ("finished", "map_destroy", "context_destroy"):
            with self.subTest(lifecycle=lifecycle):
                self.run_hook("show")
                self.run_hook(lifecycle)
                self.assertEqual(self.get(self.STATE), 0)
                self.run_hook("center")
        self.assertFalse(self.calls)
        self.run_hook("show")
        self.run_hook("context_destroy", {0: self.MENU+0x800})
        self.assertEqual(self.get(self.STATE), self.MENU)


    def test_original_messageview_parent_frame_allows_intended_async_setup(self):
        self.run_hook("show")
        # Execute original 270b204 prologue through its real BL270b228. Its
        # saved incoming LR must be exactly the MessageView opener's c482d0.
        self.seed({0: self.MENU, 1: 3, 2: 0, 3: 4, 30: 0xc482d0})
        self.u.emu_start(0x270b204, 0x270a9e4, count=500)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_PC), 0x270a9e4)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_SP), self.SP-64)
        self.assertEqual(self.get(self.SP-8), 0xc482d0)
        self.assertEqual(self.get(self.STATE), self.MENU)
        self.run_hook("center")
        self.assertEqual(len(self.calls), 1)

    def test_all_other_shared_context_setup_routes_clear_reused_instance(self):
        # The original calls from named/custom-anchor, explicit-position and
        # inlined setup all converge at this guarded shared initialization.
        for return_address in (0x270a900, 0x270b13c, 0x24832b4, 0x270b22c):
            with self.subTest(return_address=return_address):
                self.run_hook("show")
                self.put(self.SP+24, 0x12345678)  # wrong parent, including BLb228
                self.run_hook("setup", {30: return_address})
                self.assertEqual(self.get(self.STATE), 0)
                self.run_hook("center")
        self.assertFalse(self.calls)
        self.run_hook("show")
        self.run_hook("setup", {0: self.MENU+0x800, 30: 0x270a900})
        self.assertEqual(self.get(self.STATE), self.MENU)

    def test_question_and_choices_share_left_and_up_offsets_without_accumulation(self):
        physical = bytes(self.u.mem_read(self.PANE+0x30, 12))
        for _ in range(3):
            self.run_hook("show")
            # Original async setup reanchors the context and refreshes +460
            # at270b338 before each center callback; it is not our old result.
            # Execute the original cache-refresh instruction with the
            # freshly reanchored native getter result in q0.
            self.seed({19: self.MENU})
            native_anchor = struct.pack("<4f", 630, -230, 0, 0)
            self.u.reg_write(arm.UC_ARM64_REG_Q0, int.from_bytes(native_anchor, "little"))
            self.u.emu_start(0x270b338, 0x270b33c, count=1)
            self.assertEqual(bytes(self.u.mem_read(self.MENU+0x460, 16)), native_anchor)
            self.run_hook("center")
            self.assertEqual(struct.unpack("<2f", bytes(self.u.mem_read(self.PANE+0x30, 8))), (-310, -166))
            self.assertEqual(bytes(self.u.mem_read(self.PANE+0x38, 4)), physical[8:])
            self.assertEqual(struct.unpack("<2f", bytes(self.u.mem_read(self.MENU+0x460, 8))), (-223, -166))
            count = len(self.calls)
            self.run_hook("center")
            self.assertEqual(len(self.calls), count)
            self.assertEqual(self.get(self.STATE+8), self.VIEW)
            self.assertEqual(self.get(self.PANE+0x58, 1) & 0x10, 0x10)
        self.assertTrue(all(row == (self.LAYOUT, b"all\0") for row in self.lookups))
        self.run_hook("finished")
        self.assertEqual(bytes(self.u.mem_read(self.PANE+0x30, 12)), physical)
        self.assertEqual(bytes(self.u.mem_read(self.STATE+8, 0x28)), bytes(0x28))

    def test_question_lifecycle_restores_original_bits_before_reuse_or_release(self):
        # Nonzero and negative-zero originals must be restored bit-for-bit.
        for original_x, original_y in ((0, 0), (0x80000000, 0x80000000),
                                       (0x42280000, 0xc3660000)):
            for hook in ("reset", "finished", "actor_release", "view_destroy",
                         "small_view_destroy", "map_view_destroy"):
                with self.subTest(original_x=original_x, original_y=original_y, hook=hook):
                    physical = struct.pack("<3I", original_x, original_y, 0x12345678)
                    self.u.mem_write(self.PANE+0x30, physical)
                    self.run_hook("show")
                    self.assertEqual(self.get(self.STATE+0x28, 4), original_x)
                    self.assertEqual(self.get(self.STATE+0x2c, 4), original_y)
                    self.run_hook(hook)
                    self.assertEqual(bytes(self.u.mem_read(self.PANE+0x30, 12)), physical)
                    self.assertEqual(bytes(self.u.mem_read(self.STATE+8, 0x28)), bytes(0x28))

    def test_concrete_deleting_destructors_restore_before_original_prologues(self):
        for hook in ("small_view_destroy", "map_view_destroy"):
            with self.subTest(hook=hook):
                self.run_hook("show")
                self.run_hook(hook)
                address = next(a for name, a, _ in mod.SITES if name == hook)
                self.u.emu_start(address+4, address+12, count=20)
                self.assertEqual(self.get(self.PANE+0x30, 4), 0)
                self.assertEqual(self.get(self.STATE+8), 0)
                self.assertEqual(self.get(self.SP-32), 0xabc000+19)
                self.assertEqual(self.u.reg_read(self.reg(29)), self.SP-16)
                self.assertEqual(self.u.reg_read(self.reg(0)), self.VIEW)

    def test_question_lookup_failure_keeps_question_and_choices_stock(self):
        original = bytes(self.u.mem_read(self.PANE+0x30, 12))
        for field in (self.VIEW+0x5b0, self.ACTOR+0xc8,
                      self.LAYOUT+0x88, self.ENGINE+0x18):
            old = self.get(field)
            self.put(field, 0)
            self.run_hook("show")
            self.run_hook("center")
            self.assertEqual(self.get(self.STATE), 0)
            self.assertEqual(self.get(self.STATE+8), 0)
            self.assertEqual(bytes(self.u.mem_read(self.PANE+0x30, 12)), original)
            self.put(field, old)
        self.lookup_result = 0
        self.run_hook("show")
        self.run_hook("center")
        self.assertEqual(self.get(self.STATE), 0)
        self.assertEqual(self.get(self.STATE+8), 0)
        self.assertFalse(self.calls)

    def test_nonfinite_question_xy_keeps_both_parts_stock(self):
        for coordinate in (0x30, 0x34):
            for invalid in (0x7f800000, 0xff800000, 0x7fc12345):
                with self.subTest(coordinate=coordinate, invalid=invalid):
                    self.u.mem_write(self.PANE+0x30, struct.pack("<3I", 0, 0xc3660000, 0x12345678))
                    self.put(self.PANE+coordinate, invalid, 4)
                    physical = bytes(self.u.mem_read(self.PANE+0x30, 12))
                    self.run_hook("show")
                    self.run_hook("center")
                    self.assertEqual(self.get(self.STATE), 0)
                    self.assertEqual(self.get(self.STATE+8), 0)
                    self.assertEqual(bytes(self.u.mem_read(self.PANE+0x30, 12)), physical)
        self.assertFalse(self.calls)

    def test_question_restore_rejects_changed_actor_layout_or_pane(self):
        for field in (self.VIEW+0x5b0, self.ACTOR+0xc8):
            original = self.get(field)
            self.put(self.PANE+0x30, 0, 4)
            self.run_hook("show")
            # Invalid saved pointers never get dereferenced: only the live
            # argument chain is read, then a mismatch consumes the record.
            self.put(field, 0)
            self.run_hook("reset")
            self.assertEqual(self.get(self.STATE+8), 0)
            self.assertEqual(struct.unpack("<f", bytes(self.u.mem_read(self.PANE+0x30, 4)))[0], -310)
            self.put(field, original)
        self.put(self.PANE+0x30, 0, 4)
        self.run_hook("show")
        self.lookup_result = self.PANE+0x100
        self.put(self.PANE+0x130, 0xdeadbeef, 4)
        self.run_hook("reset")
        self.assertEqual(self.get(self.PANE+0x130, 4), 0xdeadbeef)
        self.assertEqual(self.get(self.STATE+8), 0)

    def test_map_teardown_defers_question_restore_to_its_live_owner_release(self):
        self.run_hook("show")
        self.run_hook("map_destroy")
        self.assertEqual(self.get(self.STATE), 0)
        self.assertEqual(self.get(self.STATE+8), self.VIEW)
        self.run_hook("actor_release")
        self.assertEqual(self.get(self.STATE+8), 0)
        self.assertEqual(self.get(self.PANE+0x30, 4), 0)

    def test_unrelated_live_view_does_not_restore_another_questions_record(self):
        self.run_hook("show")
        self.run_hook("reset", {0: self.VIEW+0x900})
        self.assertEqual(self.get(self.STATE+8), self.VIEW)
        self.assertEqual(struct.unpack("<f", bytes(self.u.mem_read(self.PANE+0x30, 4)))[0], -310)
        self.run_hook("actor_release")
        self.assertEqual(self.get(self.STATE+8), 0)

    def test_abi_and_adjacent_travel_state_survive_volatile_ui_calls(self):
        before = bytes(range(32))
        self.u.mem_write(self.STATE-32, before)
        self.u.mem_write(self.STATE+0x30, b"UNTOUCHD")
        self.clobber = True
        self.run_hook("show")
        self.run_hook("center")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(bytes(self.u.mem_read(self.STATE-32, 32)), before)
        self.assertEqual(bytes(self.u.mem_read(self.STATE+0x30, 8)), b"UNTOUCHD")


if __name__ == "__main__":
    unittest.main()
