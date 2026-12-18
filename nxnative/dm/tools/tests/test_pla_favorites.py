"""Execute the emitted Arceus item-selector hook on synthetic guest memory.

Run with Unicorn installed; no game files are needed. The normal rewriter also
checks the original instructions against the user's 1.1.1 executable.
"""
import importlib
import importlib.util
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location(
    "pla_favorites", TOOLS.parent / "games/01001F5010DFA000/favorites_patches.py")
assert spec is not None and spec.loader is not None
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
try:
    unicorn = importlib.import_module("unicorn")
    arm64 = importlib.import_module("unicorn.arm64_const")
    Uc = unicorn.Uc
    UC_ARCH_ARM64, UC_MODE_ARM = unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM
except ImportError:
    Uc = None


class Context:
    def __init__(self):
        self.words = []
        self.patches = []
        self.sites = []

    def here(self):
        return 0x5000000 + len(self.words) * 4

    def emit(self, word):
        self.words.append(word)

    def site(self, address, signature):
        self.sites.append((address, signature))

    def put(self, address, words, description):
        self.patches.append((address, words, description))


class Settings(unittest.TestCase):
    def test_explicit_disabled_and_invalid(self):
        ctx = Context()
        with patch.dict(os.environ, {"DM_PLA_FAVORITES": "0"}):
            mod.apply(ctx)
        self.assertEqual(ctx.words, [])
        self.assertEqual(ctx.patches, [])
        with patch.dict(os.environ, {"DM_PLA_FAVORITES": "unexpected"}):
            with self.assertRaises(ValueError):
                mod.apply(Context())


@unittest.skipIf(Uc is None, "requires Unicorn to execute the ARM64 hook")
class Filter(unittest.TestCase):
    def run_filter(self, entries, favorites, missing=None):
        assert Uc is not None
        ctx = Context()
        with patch.dict(os.environ, {"DM_PLA_FAVORITES": "1"}):
            mod.apply(ctx)
        self.assertEqual(ctx.sites, [(mod.SITE, mod.SIGNATURE)])
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        for start, size in ((0x5000000, 0x1000), (mod.SITE & ~0xfff, 0x1000),
                            (0x4279000, 0x1000), (0x600000, 0x20000)):
            uc.mem_map(start, size)
        uc.mem_write(0x5000000, struct.pack('<%dI' % len(ctx.words), *ctx.words))
        uc.mem_write(mod.SITE, struct.pack('<I', ctx.patches[0][1][0]))
        def q(address, value):
            uc.mem_write(address, struct.pack('<Q', value))
        q(0x4279560, 0 if missing == 'static' else 0x600000)
        q(0x600000, 0 if missing == 'save' else 0x601000)
        q(0x601260, 0 if missing == 'favorites' else 0x602000)
        bits = bytearray(8192)
        for item in favorites:
            bits[item // 8] |= 1 << (item % 8)
        uc.mem_write(0x6021a8, bytes(bits))
        view, begin, stack = 0x610000, 0x612000, 0x618000
        q(view + 0x5c0, begin)
        q(view + 0x5c8, begin + len(entries) * 6)
        original = b''.join(struct.pack('<HHBB', *entry) for entry in entries)
        uc.mem_write(begin, original or b'\0')
        uc.mem_write(begin - 16, b'L' * 16)
        uc.mem_write(begin + len(original), b'R' * 16)
        q(stack + 0x10, 0x123456789abcdef0)
        uc.reg_write(arm64.UC_ARM64_REG_SP, stack)
        for reg in range(arm64.UC_ARM64_REG_X19, arm64.UC_ARM64_REG_X19 + 10):
            uc.reg_write(reg, 0xabc000 + reg)
        uc.reg_write(arm64.UC_ARM64_REG_X19, view)
        before = {reg: uc.reg_read(reg) for reg in range(arm64.UC_ARM64_REG_X19, arm64.UC_ARM64_REG_X19 + 10)}
        uc.emu_start(mod.SITE, mod.RETURN, count=10000)
        end = struct.unpack('<Q', uc.mem_read(view + 0x5c8, 8))[0]
        actual = bytes(uc.mem_read(begin, end - begin))
        expected_entries = [e for e in entries if e[0] in favorites] if missing is None else []
        if not expected_entries:
            expected_entries = entries
        expected = b''.join(struct.pack('<HHBB', *e) for e in expected_entries)
        self.assertEqual(actual, expected)
        self.assertEqual(bytes(uc.mem_read(0x6021a8, len(bits))), bytes(bits))
        self.assertEqual(bytes(uc.mem_read(begin - 16, 16)), b'L' * 16)
        self.assertEqual(bytes(uc.mem_read(begin + len(original), 16)), b'R' * 16)
        self.assertEqual(uc.reg_read(arm64.UC_ARM64_REG_X0), 0x123456789abcdef0)
        self.assertEqual(uc.reg_read(arm64.UC_ARM64_REG_SP), stack)
        self.assertEqual({reg: uc.reg_read(reg) for reg in before}, before)

    def test_empty_list(self):
        self.run_filter([], {4})

    def test_no_favorites_keeps_everything(self):
        self.run_filter([(4, 50, 0, 1), (349, 20, 1, 0)], set())

    def test_unavailable_favorite_keeps_everything(self):
        self.run_filter([(4, 50, 0, 1), (349, 20, 1, 0)], {1709})

    def test_mixed_preserves_order_counts_and_flags(self):
        self.run_filter([(349, 20, 1, 0), (4, 50, 0, 1), (1709, 1, 1, 1),
                         (5, 999, 0, 0), (31, 2, 1, 0), (32, 3, 0, 1)], {4, 1709, 32})

    def test_all_favorites_and_multiple_stacks(self):
        self.run_filter([(4, 999, 0, 1), (4, 3, 1, 0), (65535, 1, 1, 1)], {4, 65535})

    def test_missing_save_state_keeps_everything(self):
        for missing in ('static', 'save', 'favorites'):
            with self.subTest(missing=missing):
                self.run_filter([(4, 50, 0, 1), (349, 20, 1, 0)], {4}, missing)


if __name__ == '__main__':
    unittest.main()
