"""excl_lse.py (patch_nso.py's exclusive retry loops with a store inside) on the loops found in the installed ports' modules, without game files."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import excl_lse

RET = struct.pack('<I', 0xD65F03C0)
def image(at, code, size=0x2000):
    """code at offset at, every other word a ret (so every exit of a loop ends in a return)"""
    b = bytearray(RET * (size // 4)); b[at:at + len(code)] = code
    return b
def words(hexs): return bytes.fromhex(hexs)

# Pokemon Legends: Arceus 1.1.1 main+0x1e916b8: ldaxr x9,[x8]; str x9,[sp,#0xa0]; stlxr w9,xzr,[x8]; cbnz w9,back
ARCEUS = '09fd5fc8e95300f91ffd09c8a9ffff35'
# Tomodachi Life v0 main+0x2a0aa8: ldaxr w11,[x8]; add w10,w26,w11; str x10,[sp,#0x10]; stlxr w9,w10,[x8]; cbnz w9,back
TOMODACHI = '0bfd5f884a030b0bea0b00f90afd098889ffff35'
# Tears of the Kingdom 1.4.2 main+0xd26cd4 (head ldr x10,[sp,#8]) through main+0xd26d04: a compare-and-swap with the base reloaded, then both exits
TOTK = 'ea0740f94afd5f885f01096bea0300f9c1000054ea0740f948fd0b882bffff352900805203000014e9031f2a5f3f03d589fdff34'

class ExclusiveLse(unittest.TestCase):
    def one(self, code, at=0x1000):
        img = image(at, words(code))
        return excl_lse.sites(img, [(0, len(img))])

    def test_exchange(self):
        cuts, kept = self.one(ARCEUS)
        self.assertEqual(kept, [])
        self.assertEqual([(c[0], c[2]) for c in cuts], [(0x1000, '0981fff8e95300f9e9031f2a1f2003d5')])   # swpal xzr,x9,[x8]; str; mov w9,wzr; nop

    def test_fetch_add(self):
        cuts, kept = self.one(TOMODACHI)
        self.assertEqual([(c[0], c[2]) for c in cuts], [(0x1000, '0b01fab84a030b0bea0b00f9e9031f2a1f2003d5')])   # ldaddal w26,w11,[x8]; add; str; mov w9,wzr; nop

    def test_compare_and_swap_with_a_stand_in(self):
        cuts, kept = self.one(TOTK)
        self.assertEqual(len(cuts), 1); off, old, new, why = cuts[0]
        self.assertEqual(off, 0x1000)
        got = [f'{i.mnemonic} {i.op_str}' for i in excl_lse.MD.disasm(bytes.fromhex(new), off)]
        self.assertEqual(got, ['ldr x10, [sp, #8]', 'mov w11, w9', 'casal w11, w8, [x10]', 'mov w10, w11', 'cmp w10, w9', 'str x10, [sp]',
                               'b.ne #0x1028', 'ldr x10, [sp, #8]'])   # the compare's exit stays at the original's (main+0xd26cfc)

    def test_compare_and_swap_stand_in_live(self):
        code = bytearray(words(TOTK)); code[0x20:0x24] = struct.pack('<I', 0x2A0B03E9)   # the success exit reads w11 (mov w9, w11)
        cuts, kept = self.one(code.hex())
        self.assertEqual(cuts, []); self.assertEqual(kept, [(0x1004, 'compare-and-swap: w11 live at an exit')])

    def test_heap_store_kept(self):
        code = bytearray(words(ARCEUS)); code[4:8] = struct.pack('<I', 0xF9000289)   # str x9,[x20]
        cuts, kept = self.one(code.hex())
        self.assertEqual(cuts, []); self.assertEqual(kept, [(0x1000, 'str x9, [x20]: not a stack store')])

    def test_loop_without_store_untouched(self):
        cuts, kept = self.one('09fd5fc81ffd09c8c9ffff35')   # ldaxr x9,[x8]; stlxr w9,xzr,[x8]; cbnz w9,back
        self.assertEqual((cuts, kept), ([], []))

if __name__ == '__main__':
    unittest.main()
