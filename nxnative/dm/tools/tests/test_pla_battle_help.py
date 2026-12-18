"""Guarded battle-help changes preserve every other message and record flag."""
import importlib
import os
from pathlib import Path
import re
import struct
import sys
import unittest

PROFILE=Path(__file__).resolve().parents[2]/'games/01001F5010DFA000'
sys.path.insert(0,str(PROFILE))
mod=importlib.import_module('patch_battle_help')
codec=importlib.import_module('patch_definitive_scripts')
ROMFS=Path(os.environ['PLA_ROMFS']) if os.environ.get('PLA_ROMFS') else None

class Wording(unittest.TestCase):
    def test_unproven_swap_label_is_not_rewritten(self):
        self.assertNotIn('btl_app', mod.TEXT_REPLACEMENTS)
        self.assertFalse(any('btl_app' in path for path in mod.SOURCE_SHA256))

    def test_tip_stays_within_original_nine_line_shape(self):
        plain=re.sub('\x10\x02\uff00.', '',mod.BATTLE_TIP)
        lines=plain.splitlines()
        self.assertEqual(len(lines),9)
        self.assertLessEqual(max(map(len,lines)),60)
        for required in ['ZL Button','highlighted target','Y Button','L and R Buttons','mastered move','before confirming']:
            self.assertIn(required,plain)
        self.assertEqual(mod.BATTLE_TIP.count(mod.HIGHLIGHT),2)
        self.assertEqual(mod.BATTLE_TIP.count(mod.NORMAL),2)

@unittest.skipUnless(ROMFS is not None and (ROMFS/(mod.ROOT+'option.dat')).is_file(),'set PLA_ROMFS for original asset validation')
class MessageAssets(unittest.TestCase):
    def test_exact_changes_and_all_unrelated_records_unchanged(self):
        assert ROMFS is not None
        for bank,replacements in mod.TEXT_REPLACEMENTS.items():
            data=(ROMFS/(mod.ROOT+bank+'.dat')).read_bytes()
            labels=(ROMFS/(mod.ROOT+bank+'.tbl')).read_bytes()
            names=codec._message_labels(labels)
            result=mod.patch_messages(bank,data,labels)
            count=struct.unpack_from('<H',data,2)[0]
            self.assertEqual(struct.unpack_from('<H',result,2)[0],count)
            self.assertEqual(struct.unpack_from('<I',result,4)[0],len(result)-16)
            for index in range(count):
                before,after=codec._read_message(data,index),codec._read_message(result,index)
                if names[index] in replacements:self.assertEqual(after,replacements[names[index]]+'\0')
                else:
                    self.assertEqual(after,before)
                    self.assertEqual(result[20+index*8:28+index*8],data[20+index*8:28+index*8])
                self.assertEqual(result[26+index*8:28+index*8],data[26+index*8:28+index*8])
            with self.assertRaises(ValueError):mod.patch_messages(bank,result,labels)
            for original,is_label in [(data,False),(labels,True)]:
                bad=bytearray(original);bad[-1]^=1
                with self.assertRaises(ValueError):mod.patch_messages(bank,data if is_label else bytes(bad),bytes(bad) if is_label else labels)

if __name__=='__main__':unittest.main()
