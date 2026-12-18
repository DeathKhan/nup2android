"""Execution tests for guarded mount selection and sprint control hints."""
import os
import importlib
from typing import Any
from pathlib import Path
import struct
import tempfile
import unittest

from test_controls import Context, DIST
import generate_mount_qol_code as generator
import mount_qol_code as code
import mount_qol_patches as native
import controls_patches as controls
Uc: Any = None
arm: Any = None
uni: Any = None
try:
    uni = importlib.import_module("unicorn")
    arm = importlib.import_module("unicorn.arm64_const")
    Uc = uni.Uc
except ImportError:
    pass


class AssemblySource(unittest.TestCase):
    def test_checked_in_words_match_assembly_source(self):
        DIST.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=DIST) as directory:
            binary,syms=generator.compile_hooks(Path(directory))
            self.assertEqual(generator.generated(binary,syms),Path(code.__file__).read_text())

@unittest.skipUnless(os.environ.get('PLA_MAIN_IMAGE') and Uc,'set PLA_MAIN_IMAGE and install Unicorn')
class MountHooks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(os.environ['PLA_MAIN_IMAGE']).read_bytes()
        cls.ctx=Context(cls.source)
        native.apply(cls.ctx)

    def setUp(self):
        assert Uc is not None
        self.uc=Uc(uni.UC_ARCH_ARM64,uni.UC_MODE_ARM)
        for page in {a&~0xfff for a in self.ctx.writes}|{0x6000000,0x7000000,0x7100000,0x7200000,0x25b8000,0x135e000,0x135c000}:
            self.uc.mem_map(page,0x1000)
        for address,data in self.ctx.writes.items():self.uc.mem_write(address,data)
        self.uc.mem_write(0x25b8a84,struct.pack('<I',0xd65f03c0)) # native checker mocked at its call boundary
        self.uc.hook_add(uni.UC_HOOK_CODE,self.check_open,begin=0x25b8a84,end=0x25b8a84)
        self.guide_calls=[]
        for address in (0x135e5d0,0x135c9cc):
            self.uc.mem_write(address,struct.pack('<I',0xd65f03c0))
            self.uc.hook_add(uni.UC_HOOK_CODE,self.guide_call,begin=address,end=address)
        self.unlocked=True
        self.open_calls=[]
        self.sp=0x7000800
        self.manager=0x7100000
        self.hud=0x7200000
        self.reset_registers()

    def reset_registers(self):
        for index in range(29):self.uc.reg_write(arm.UC_ARM64_REG_X0+index,0x1000+index)
        for index in range(32):self.uc.reg_write(arm.UC_ARM64_REG_Q0+index,0x2000+index)
        self.uc.reg_write(arm.UC_ARM64_REG_X30,0xdeadbeef)
        self.uc.reg_write(arm.UC_ARM64_REG_SP,self.sp)

    def check_open(self,uc,address,size,data):
        self.open_calls.append((uc.reg_read(arm.UC_ARM64_REG_X0),uc.reg_read(arm.UC_ARM64_REG_X1)))
        # Exercise preservation across ordinary ABI-clobbering game calls.
        for index in range(19):uc.reg_write(arm.UC_ARM64_REG_X0+index,0x9000+index)
        for index in range(32):uc.reg_write(arm.UC_ARM64_REG_Q0+index,0xa000+index)
        uc.reg_write(arm.UC_ARM64_REG_X0,int(self.unlocked))

    def guide_call(self,uc,address,size,data):
        self.guide_calls.append((address,uc.reg_read(arm.UC_ARM64_REG_X0),uc.reg_read(arm.UC_ARM64_REG_X1)))
        # Both original update and refresh are ordinary void methods.
        for index in range(19):uc.reg_write(arm.UC_ARM64_REG_X0+index,0xb000+index)

    def setup_guide(self,mode=1,button=0,current=0,glyph=1):
        self.reset_registers()
        self.guide_calls=[]
        self.uc.mem_write(self.hud,bytes(0x300))
        self.put(self.ctx.state+0x250,mode)
        self.put(self.ctx.state+0x254,button)
        for glyph_offset,hash_offset,label in ((0x89,0x98,0x5f3e59a42f8f0de9),
                (0x149,0x158,0xfabe609f23a65593),(0x189,0x198,0x58e0ef8766da89d2)):
            self.put(self.hud+glyph_offset,glyph,1)
            self.put(self.hud+hash_offset,label,8)
        self.put(self.hud+0x248,current)
        # Adjacent Jump / Dive and both Sneasler modes stay recognizable.
        for offset in (0x88,0xc8,0x108,0x148,0x188,0x1c8):self.put(self.hud+offset,3,1)
        self.uc.reg_write(arm.UC_ARM64_REG_X0,self.hud)

    def tick_guide(self):
        self.uc.reg_write(arm.UC_ARM64_REG_X0,self.hud)
        before=[self.uc.reg_read(arm.UC_ARM64_REG_X0+i) for i in range(19,29)]
        self.execute(0x1363ed4)
        self.assertEqual([self.uc.reg_read(arm.UC_ARM64_REG_X0+i) for i in range(19,29)],before)
        self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_X30),0x1363ed8)

    def test_mounted_glyph_changes_only_dash_and_refreshes_current_ride_once(self):
        for current in range(7):
            self.setup_guide(current=current)
            before=bytearray(self.uc.mem_read(self.hud,0x300))
            self.tick_guide()
            for offset in (0x89,0x149,0x189):before[offset]=10
            self.assertEqual(bytes(self.uc.mem_read(self.hud,0x300)),bytes(before))
            expected=[0x135e5d0]+([0x135c9cc] if current in (0,3,4) else [])
            self.assertEqual([x[0] for x in self.guide_calls],expected)
            if current in (0,3,4):self.assertEqual(self.guide_calls[-1][1:],(self.hud,current))
            self.guide_calls=[]
            self.tick_guide()
            self.assertEqual([x[0] for x in self.guide_calls],[0x135e5d0])

    def test_mounted_glyph_follows_all_settings_and_restores_original(self):
        for mode,button,wanted in ((0,0,1),(1,0,10),(2,0,10),(1,1,1),(2,1,1),(3,0,1)):
            self.setup_guide(mode,button,glyph=10 if wanted==1 else 1)
            self.tick_guide()
            for offset in (0x89,0x149,0x189):self.assertEqual(self.get(self.hud+offset,1),wanted)
            self.assertEqual([x[0] for x in self.guide_calls],[0x135e5d0,0x135c9cc])

    def test_temporary_guide_defers_refresh_and_unknown_labels_stay_unchanged(self):
        for blocked in (0x242,0x243):
            self.setup_guide()
            self.put(self.hud+blocked,1,1)
            self.tick_guide()
            self.assertEqual(self.get(self.hud+0x89,1),1)
            self.assertEqual([x[0] for x in self.guide_calls],[0x135e5d0])
            self.put(self.hud+blocked,0,1)
            self.tick_guide()
            self.assertEqual(self.get(self.hud+0x89,1),10)
            self.assertEqual(self.guide_calls[-1],(0x135c9cc,self.hud,0))
        self.setup_guide()
        self.put(self.hud+0x98,0x67681d9019260776,8) # Let Go, never repurpose B
        self.tick_guide()
        self.assertEqual(self.get(self.hud+0x89,1),1)
        self.assertEqual([x[0] for x in self.guide_calls],[0x135e5d0])

    def test_onfoot_glyph_uses_exact_label_and_preserves_range_check(self):
        dash=0x3a7c7801c0700221
        for mode,button,label,wanted in ((0,0,dash,7.0),(1,0,dash,10.0),
                (2,0,dash,10.0),(1,1,dash,1.0),(2,1,dash,1.0),
                (3,0,dash,7.0),(1,0,0x67681d9019260776,7.0)):
            for row,nzcv in ((3,0x80000000),(4,0x60000000),(5,0x20000000)):
                self.reset_registers()
                self.put(self.ctx.state+0x250,mode)
                self.put(self.ctx.state+0x254,button)
                self.put(self.hud,label,8)
                self.uc.reg_write(arm.UC_ARM64_REG_X2,self.hud)
                self.uc.reg_write(arm.UC_ARM64_REG_X1,row)
                self.uc.reg_write(arm.UC_ARM64_REG_S0,struct.unpack('<I',struct.pack('<f',7.0))[0])
                before=[self.uc.reg_read(arm.UC_ARM64_REG_X0+i) for i in range(29)]
                self.execute(0x135dca4)
                actual=struct.unpack('<f',struct.pack('<I',self.uc.reg_read(arm.UC_ARM64_REG_S0)))[0]
                self.assertEqual(actual,wanted)
                self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_NZCV),nzcv)
                self.assertEqual([self.uc.reg_read(arm.UC_ARM64_REG_X0+i) for i in range(29)],before)
                self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_S1),0x2001)

    def put(self,address,value,size=4):
        self.uc.mem_write(address,value.to_bytes(size,'little'))
    def get(self,address,size=4):
        return int.from_bytes(self.uc.mem_read(address,size),'little')
    def execute(self,site,stop=None):
        self.uc.emu_start(site,stop or site+4,count=2000)
        self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_PC),stop or site+4)
        self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_SP),self.sp)

    def remember(self,ride):
        self.uc.reg_write(arm.UC_ARM64_REG_X21,self.manager)
        self.uc.reg_write(arm.UC_ARM64_REG_X8,ride)
        self.execute(0x25bdc80)
        self.assertEqual(self.get(self.manager+0x84),ride)

    def dismount(self,ride):
        self.reset_registers()
        self.put(self.manager+0x84,ride)
        self.put(self.manager+0x80,1,1)
        self.uc.reg_write(arm.UC_ARM64_REG_X20,self.manager)
        before=[self.uc.reg_read(arm.UC_ARM64_REG_X0+i) for i in range(29)]
        self.execute(0x25bfa2c)
        self.assertEqual(self.get(self.manager+0x80,1),0)
        self.assertEqual([self.uc.reg_read(arm.UC_ARM64_REG_X0+i) for i in range(29)],before)
        self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_X30),0xdeadbeef)
        for index in range(32):self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_Q0+index),0x2000+index)

    def restore(self,selected=3):
        self.put(self.hud+0x18,selected)
        self.put(self.hud+0x1c,2)
        self.put(self.hud+0x20,0x12345678)
        self.uc.reg_write(arm.UC_ARM64_REG_X8,self.hud)
        self.uc.reg_write(arm.UC_ARM64_REG_X9,0xabcdef00)
        self.execute(0x25bfae8)
        self.assertEqual(self.get(self.hud+0x28,8),0xabcdef00)
        self.assertEqual(self.get(self.hud+0x1c),2)
        self.assertEqual(self.get(self.hud+0x20),0x12345678)
        self.assertEqual(self.get(self.ctx.state+0x270),0)
        return self.get(self.hud+0x18)

    def test_ride_manager_enum_matches_original_named_mount_dispatch(self):
        # 25bde5c indexes this jump table, whose arms name the mounted behavior.
        # Crucially Braviary/Ursaluna are reversed in InputHandler context IDs.
        base = 0x25bde80
        arms = {0x25bde80: 0x385178b, 0x25bde8c: 0x389ead8,
                0x25bde98: 0x37a89dd, 0x25bdea4: 0x385b118,
                0x25bdeb0: 0x379e5a0}
        expected = ('ride_run', 'ride_crime', 'ride_swim', 'ride_fly', 'ride_dig')
        for ride, name in enumerate(expected):
            arm_address = base + self.source[0x397dcfe + ride] * 4
            string_address = arms[arm_address]
            end = self.source.index(0, string_address)
            self.assertEqual(self.source[string_address:end].decode(), name)

    def test_ground_preference_survives_climb_and_flight(self):
        for ground,special in ((0,1),(4,3),(0,3),(4,1)):
            self.remember(ground)
            self.remember(special)
            self.assertEqual(self.get(self.ctx.state+0x26c),ground+1)
            self.dismount(special)
            self.assertEqual(self.open_calls[-1],(self.manager,ground))
            self.assertEqual(self.restore(special),ground)

    def test_no_preference_invalid_or_locked_never_changes_selection(self):
        for preference in (0,2,3,4,0xffffffff):
            self.put(self.ctx.state+0x26c,preference)
            self.dismount(3)
            self.assertEqual(self.restore(),3)
        self.assertEqual(self.open_calls,[])
        self.remember(4)
        self.unlocked=False
        self.dismount(1)
        self.assertEqual(self.restore(1),1)
        self.assertEqual(self.open_calls,[(self.manager,4)])

    def test_water_and_ground_dismount_leave_selection_and_clear_pending(self):
        self.remember(4)
        for ride in (0,2,4,5):
            self.put(self.ctx.state+0x270,1)
            self.dismount(ride)
            self.assertEqual(self.restore(ride),ride)
        self.assertEqual(self.open_calls,[])
        self.remember(2)
        self.assertEqual(self.get(self.ctx.state+0x26c),5)

    def test_stock_climb_arbitration_is_unchanged_by_all_controls(self):
        # Live overlap tests established stock pickup priority, with no visit to
        # the retired deferred guard. Keep this entire observer's decisions stock.
        ctx=Context(self.source)
        controls.apply(ctx)
        start,end=0x2537000,0x2541800
        actual=bytearray(self.source[start:end])
        for address,data in ctx.writes.items():
            lo,hi=max(start,address),min(end,address+len(data))
            if lo<hi:actual[lo-start:hi-start]=data[lo-address:hi-address]
        self.assertEqual(bytes(actual),self.source[start:end])
        self.assertEqual(self.source[0x253ad60:0x253ad64],bytes.fromhex("68f243b9"))

    def test_all_guards_validate_before_writing(self):
        for site,_ in native.SITES:
            damaged=bytearray(self.source);damaged[site]^=1
            ctx=Context(damaged)
            with self.assertRaises(ValueError):native.apply(ctx)
            self.assertEqual(ctx.writes,{})

if __name__=='__main__':unittest.main()
