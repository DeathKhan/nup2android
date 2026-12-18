"""Execute guarded controls hooks on real 1.1.1 assets and actual Lua 5.3.

PLA_MAIN_IMAGE=... PLA_PLAYER_SCRIPT=... PLA_LUA53=... PYTHONPATH=dist/validation/python:dm/tools
python3 -m unittest -v test_controls
"""
import copy
import os
import importlib
from typing import Any
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch as mock_patch

import lua53io as lua
import patch_controls_script as script
import controls_patches as native

Uc: Any = None
arm: Any = None
uni: Any = None
try:
    uni = importlib.import_module("unicorn")
    arm = importlib.import_module("unicorn.arm64_const")
    Uc = uni.Uc
except ImportError:
    pass


DIST = Path(__file__).resolve().parents[4] / 'dist' / 'controls-tests'


class Context:
    state = 0x6000000
    def __init__(self, source):
        self.source = source
        self.cursor = 0x5000000
        self.writes = {}
    def site(self, off, sig):
        if self.source[off:off+len(bytes.fromhex(sig))] != bytes.fromhex(sig):
            raise ValueError('signature mismatch')
    def here(self):
        return self.cursor
    def emit(self, word):
        self.writes[self.cursor] = struct.pack('<I', word)
        self.cursor += 4
    def put(self, off, words, note):
        self.writes[off] = struct.pack('<'+'I'*len(words), *words)


@unittest.skipUnless(os.environ.get('PLA_MAIN_IMAGE') and Uc, 'set PLA_MAIN_IMAGE and install Unicorn')
class NativeControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(os.environ['PLA_MAIN_IMAGE']).read_bytes()
        cls.ctx = Context(cls.source)
        native.apply(cls.ctx)

    def setUp(self):
        assert Uc is not None
        self.uc = Uc(uni.UC_ARCH_ARM64, uni.UC_MODE_ARM)
        for off in {address & ~0xfff for address in self.ctx.writes} | {0x6000000,0x7000000,0x7100000,0x7200000,0x7300000}:
            self.uc.mem_map(off, 0x1000)
        for off, data in self.ctx.writes.items():
            self.uc.mem_write(off, data)
        self.sp=0x7000800
        self.handler=0x7100000
        self.input=0x7200000
        self.uc.reg_write(arm.UC_ARM64_REG_SP,self.sp)
        self.uc.reg_write(arm.UC_ARM64_REG_X19,self.handler)
        self.uc.reg_write(arm.UC_ARM64_REG_X21,self.input)

    def word(self, off, value):
        self.uc.mem_write(self.ctx.state+off,struct.pack('<I',value))

    def tick(self, mode=1, button=0, held=False, moving=True, context=5, pressed=None):
        self.word(0x250,mode);self.word(0x254,button)
        self.uc.mem_write(self.handler+0x70,struct.pack('<I',context))
        self.uc.mem_write(self.input+0x110,struct.pack('<Q',((1<<(4 if button==0 else 1)) if held else 0) if pressed is None else pressed))
        info=bytearray(range(0x34))
        struct.pack_into('<ff',info,0x24,0.7 if moving else 0,0)
        self.uc.mem_write(self.sp+0x48,bytes(info))
        self.uc.emu_start(native.CONTEXT_SITE,native.CONTEXT_SITE+4,count=1000)
        for i in range(10):self.uc.reg_write(arm.UC_ARM64_REG_X8+i,0x100+i)
        site={5:0x25090b8,0:0x2508b80,2:0x250935c,4:0x25089b0}[context]
        self.uc.emu_start(site,site+4,count=1000)
        self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_PC),site+4)
        self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_SP),self.sp)
        for i in range(10):
            expected=0x4279000 if context==5 and i==0 else 0x100+i
            self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_X8+i),expected)
        result=bytes(self.uc.mem_read(self.sp+0x48,0x34))
        for i,(a,b) in enumerate(zip(info,result)):
            if i not in (0x01,0x11,0x12):self.assertEqual(a,b,f'input byte {i} changed')
        return result

    def test_original_preserves_entire_input_for_every_context(self):
        for context in (0,2,4,5):
            result=self.tick(mode=0,context=context)
            self.assertEqual(result[0x11:0x13],bytes([0x11,0x12]))
            self.assertEqual(result[0x01],0x01)

    def test_hold_both_bindings_and_all_sprinting_contexts(self):
        for context in (0,2,4,5):
            for button in (0,1):
                for held in (False,True):
                    result=self.tick(button=button,held=held,context=context)
                    self.assertEqual(result[0x11:0x13],bytes([held,held]))
                    self.assertEqual(result[0x01],0 if context==5 and button==1 else 0x01)

    def test_crouch_field_comes_from_original_native_binding(self):
        # Execute the original sol registration, not a second copy of our layout.
        # It stores the actual name pointer and member offset at registry+0x70.
        start,end=0x227bd5c,0x227bd70
        self.uc.mem_map(start & ~0xfff,0x1000)
        self.uc.mem_write(start,self.source[start:end])
        registry=0x7300200
        self.uc.reg_write(arm.UC_ARM64_REG_X0,registry)
        self.uc.emu_start(start,end,count=100)
        name,offset=struct.unpack('<QQ',self.uc.mem_read(registry+0x70,16))
        self.assertEqual(self.source[name:self.source.index(b'\0',name)],b'crouchButtonTrigger')
        self.assertEqual(offset,1)
        moving=self.tick(button=1,held=True,moving=True)
        self.assertEqual(moving[offset],0)
        # +0x1c is buddyTalkActionMainTrigger and must remain untouched.
        self.assertEqual(moving[0x1c],0x1c)
        self.assertEqual(self.tick(button=1,held=True,moving=False)[offset],1)
        self.assertEqual(self.tick(mode=0,button=1,held=True)[offset],1)

    def test_binding_uses_raw_button_and_ignores_other_semantic_actions(self):
        for context in (0,2,4,5):
            for button in (0,1):
                unrelated=(1<<(1 if button==0 else 4)) | (1<<49) | (1<<51)
                self.assertEqual(self.tick(context=context,button=button,pressed=unrelated)[0x12],0)
                selected=unrelated | (1<<(4 if button==0 else 1))
                self.assertEqual(self.tick(context=context,button=button,pressed=selected)[0x12],1)

    def test_compile_time_opt_out_and_invalid_setting(self):
        with mock_patch.dict(os.environ,{"DM_PLA_CONTROLS":"0"}):
            ctx=Context(self.source)
            native.apply(ctx)
            self.assertEqual(ctx.writes,{})
        with mock_patch.dict(os.environ,{"DM_PLA_CONTROLS":"invalid"}):
            ctx=Context(self.source)
            with self.assertRaises(ValueError):native.apply(ctx)
            self.assertEqual(ctx.writes,{})

    def test_toggle_edges_neutral_and_context(self):
        for held,expected in ((False,0),(True,1),(True,1),(False,1),(True,0),(False,0),(True,1)):
            self.assertEqual(self.tick(mode=2,held=held)[0x12],expected)
        self.assertEqual(self.tick(mode=2,moving=False)[0x12],0)
        self.assertEqual(self.tick(mode=2,held=True)[0x12],1)
        self.assertEqual(self.tick(mode=2,context=0,held=False)[0x12],0)

    def test_b_crouches_when_stationary_and_bird_toggle_survives_neutral(self):
        result=self.tick(button=1,held=True,moving=False)
        self.assertEqual(result[0x12],0);self.assertEqual(result[0x01],0x01)
        self.assertEqual(self.tick(mode=2,context=4,held=False,moving=False)[0x12],0)
        self.assertEqual(self.tick(mode=2,context=4,held=True,moving=False)[0x12],1)
        self.assertEqual(self.tick(mode=2,context=4,held=False,moving=False)[0x12],1)

    def test_non_sprinting_mount_and_original_mode_clear_latch(self):
        self.assertEqual(self.tick(mode=2,held=False,context=0)[0x12],0)
        self.assertEqual(self.tick(mode=2,held=True,context=0)[0x12],1)
        self.uc.mem_write(self.handler+0x70,struct.pack('<I',1))
        self.uc.emu_start(native.CONTEXT_SITE,native.CONTEXT_SITE+4,count=1000)
        self.assertEqual(self.tick(mode=2,held=False,context=0)[0x12],0)
        self.assertEqual(self.tick(mode=2,held=True,context=0)[0x12],1)
        self.tick(mode=0,context=0)
        self.assertEqual(self.tick(mode=2,held=False,context=0)[0x12],0)

    def test_toggle_requires_release_after_every_held_context_transition(self):
        for old in (0,2,4,5):
            for new in (0,2,4,5):
                if old==new:continue
                for button in (0,1):
                    self.tick(mode=2,button=button,context=old,held=False)
                    self.assertEqual(self.tick(mode=2,button=button,context=old,held=True)[0x12],1)
                    self.assertEqual(self.tick(mode=2,button=button,context=new,held=True)[0x12],0)
                    self.assertEqual(self.tick(mode=2,button=button,context=new,held=True)[0x12],0)
                    self.assertEqual(self.tick(mode=2,button=button,context=new,held=False)[0x12],0)
                    self.assertEqual(self.tick(mode=2,button=button,context=new,held=True)[0x12],1)
        for special in (1,3): # Sneasler/Ursaluna are non-sprinting input contexts
            self.tick(mode=2,context=0,held=False)
            self.tick(mode=2,context=0,held=True)
            self.uc.mem_write(self.handler+0x70,struct.pack('<I',special))
            self.uc.emu_start(native.CONTEXT_SITE,native.CONTEXT_SITE+4,count=1000)
            self.assertEqual(self.tick(mode=2,context=0,held=True)[0x12],0)
            self.tick(mode=2,context=0,held=False)
            self.assertEqual(self.tick(mode=2,context=0,held=True)[0x12],1)

    def test_held_mode_or_binding_change_cannot_start_toggle(self):
        both=(1<<1)|(1<<4)
        for context in (0,2,4,5):
            for old_mode in (0,1):
                for button in (0,1):
                    self.tick(mode=old_mode,button=button,context=context,held=True)
                    self.assertEqual(self.tick(mode=2,button=button,context=context,held=True)[0x12],0)
                    self.tick(mode=2,button=button,context=context,held=False)
                    self.assertEqual(self.tick(mode=2,button=button,context=context,held=True)[0x12],1)
            for button in (0,1):
                self.tick(mode=2,button=1-button,context=context,pressed=both)
                self.assertEqual(self.tick(mode=2,button=button,context=context,pressed=both)[0x12],0)
                self.tick(mode=2,button=button,context=context,held=False)
                self.assertEqual(self.tick(mode=2,button=button,context=context,held=True)[0x12],1)

    def test_hold_still_tracks_held_input_across_context_and_mode_changes(self):
        for context in (0,2,4,5):
            for button in (0,1):
                self.tick(mode=2,button=button,context=context,held=True)
                self.assertEqual(self.tick(mode=1,button=button,context=context,held=True)[0x12],1)
                self.assertEqual(self.tick(mode=1,button=button,context=context,held=False)[0x12],0)

    def test_stationary_b_crouch_requires_new_press_to_toggle_after_moving(self):
        self.tick(mode=2,button=1,held=False,moving=False)
        stationary=self.tick(mode=2,button=1,held=True,moving=False)
        self.assertEqual(stationary[0x12],0)
        self.assertEqual(stationary[0x01],0x01)
        self.assertEqual(self.tick(mode=2,button=1,held=True,moving=True)[0x12],0)
        self.tick(mode=2,button=1,held=False,moving=True)
        self.assertEqual(self.tick(mode=2,button=1,held=True,moving=True)[0x12],1)

    def test_config_exact_match_and_fallback(self):
        for category,key,match in [('definitive','sprint_mode',True),('definitive','sprint_mode_extra',False),('definitiveX','sprint_mode',False),('other','sprint_mode',False),('definitive','sprint_mod',False)]:
            self.word(0x250,2)
            self.uc.mem_write(0x7300000,category.encode()+b'\0')
            self.uc.mem_write(0x7300100,key.encode()+b'\0')
            self.uc.reg_write(arm.UC_ARM64_REG_X20,0x7300000)
            self.uc.reg_write(arm.UC_ARM64_REG_X0,0x7300100)
            stop=0xd9eba0 if match else native.CONFIG_SITE+4
            self.uc.emu_start(native.CONFIG_SITE,stop,count=1000)
            self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_PC),stop)
            if match:self.assertEqual(self.uc.reg_read(arm.UC_ARM64_REG_X22),2)

    def test_all_guards_validate_before_writing(self):
        for site in [s for s,_ in native.SITES]+[native.CONFIG_SITE,native.CONTEXT_SITE]+[s for s,_ in native.mount_qol_patches.SITES]:
            damaged=bytearray(self.source);damaged[site]^=1
            ctx=Context(damaged)
            with self.assertRaises(ValueError):native.apply(ctx)
            self.assertEqual(ctx.writes,{})


class AssemblySource(unittest.TestCase):
    def test_checked_in_words_match_assembly_source(self):
        DIST.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=DIST) as directory:
            stage=Path(directory)
            subprocess.run(['clang','--target=aarch64-linux-gnu','-c',str(Path(native.__file__).with_name('controls_hooks.S')),'-o',str(stage/'hooks.o')],check=True)
            subprocess.run(['llvm-objcopy','-O','binary','--only-section=.text',str(stage/'hooks.o'),str(stage/'hooks.bin')],check=True)
            expected=native.SPRINT_WORDS+native.CONFIG_WORDS+native.CONTEXT_WORDS
            self.assertEqual((stage/'hooks.bin').read_bytes(),struct.pack('<'+'I'*len(expected),*expected))


@unittest.skipUnless(os.environ.get('PLA_PLAYER_SCRIPT'), 'set PLA_PLAYER_SCRIPT to the confirmed player overlay')
class LuaControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(os.environ['PLA_PLAYER_SCRIPT']).read_bytes()
        cls.output=script.patch(cls.source)
        cls.header,cls.before=lua.read(cls.source)
        _,cls.after=lua.read(cls.output)

    def test_only_two_functions_change_and_repatch_is_rejected(self):
        after=copy.deepcopy(self.after)
        for index in (515,561):after.p[index]=self.before.p[index]
        self.assertEqual(lua.write(self.header,after),self.source)
        with self.assertRaises(ValueError):script.patch(self.output)

    @unittest.skipUnless(os.environ.get('PLA_LUA53'), 'set PLA_LUA53 for real Lua execution')
    def test_real_lua_sprint_blocks(self):
        DIST.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=DIST) as directory:
            stage=Path(directory)
            for index,start,base,input_reg,controller_reg in [(515,81,6,3,1),(561,241,8,3,2)]:
                p=copy.deepcopy(self.after.p[index])
                # Execute the exact emitted block with controller/input supplied
                # as arguments; preserve its native namespace upvalue.
                p.code=[script.abc(0,controller_reg,0),script.abc(0,input_reg,1)]+p.code[start:start+24]+[script.abc(38,0,1)]
                # When controller register is 1, move input before overwriting it.
                p.code[:2]=[script.abc(0,input_reg,1),script.abc(0,controller_reg,0)]
                p.np=2;p.p=[];p.lineinfo=[];p.locvars=[]
                (stage/f'{index}.blua').write_bytes(lua.write(self.header[:-1]+bytes([len(p.upvalues)]),p))
            harness='''
local n=0
for _,index in ipairs({515,561}) do
 local f=assert(loadfile(arg[1].."/"..index..".blua","b"))
 local mode=0
 debug.setupvalue(f,1,{AppConfig={GetIntValue=function(group,key) assert(group=="definitive" and key=="sprint_mode"); return mode end}})
 local c={dashing=false,calls=0}
 function c:IsDashing()return self.dashing end
 function c:Dash(v)self.dashing=v;self.calls=self.calls+1 end
 local input={dashButtonTrigger=false,dashButtonHold=false}
 f(c,input);assert(not c.dashing and c.calls==0)
 input.dashButtonTrigger=true;f(c,input);assert(c.dashing and c.calls==1)
 f(c,input);assert(not c.dashing and c.calls==2)
 for _,m in ipairs({1,2}) do
  mode=m;input.dashButtonHold=true;f(c,input);assert(c.dashing)
  local before=c.calls;f(c,input);assert(c.calls==before,"repeated hold restarted dash")
  input.dashButtonHold=false;f(c,input);assert(not c.dashing)
  before=c.calls;f(c,input);assert(c.calls==before)
 end
 n=n+1
end
print(n.." real Lua blocks passed")
'''
            (stage/'check.lua').write_text(harness)
            result=subprocess.run([os.environ['PLA_LUA53'],str(stage/'check.lua'),str(stage)],capture_output=True,text=True,check=True)
            self.assertIn('2 real Lua blocks passed',result.stdout)


if __name__=='__main__':unittest.main()
