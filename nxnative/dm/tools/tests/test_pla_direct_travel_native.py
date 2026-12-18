"""Execute scoped travel hooks and original PLA map/camp eligibility routines."""
import importlib
import os
from pathlib import Path
import struct
import sys
import tempfile
from typing import Any
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
PROFILE = TOOLS.parent / "games/01001F5010DFA000"
sys.path[:0] = [str(TOOLS), str(PROFILE)]
mod = importlib.import_module("direct_travel_patches")
data = importlib.import_module("patch_direct_travel")
generator = importlib.import_module("generate_direct_travel_code")
generated = importlib.import_module("direct_travel_code")
try:
    uc_api: Any = importlib.import_module("unicorn")
    arm: Any = importlib.import_module("unicorn.arm64_const")
except ImportError:
    uc_api, arm = None, None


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
    def test_native_and_data_markers_match_and_settings_reject_invalid(self):
        self.assertEqual(mod.EVENT_HASH, data.DIRECT_DEPARTURE_EVENT)
        self.assertEqual(mod.EVENT_HASH, data._hash("PLA_DE_FieldDeparture"))
        self.assertEqual(mod.MARKER, data.FIELD_TRAVEL_MARKER.encode())
        self.assertEqual(mod.MARKER_HASH, data._hash(mod.MARKER.decode()))
        self.assertEqual(len(mod.MARKER), 18)
        ctx = Context()
        with patch.dict(os.environ, {mod.ENV: "0"}):
            mod.apply(ctx)
        self.assertFalse(ctx.words or ctx.sites or ctx.patches)
        with patch.dict(os.environ, {mod.ENV: "bad"}), self.assertRaises(ValueError):
            mod.apply(ctx)
        with patch.dict(os.environ, {mod.ENV: "1"}):
            mod.apply(ctx)
        self.assertEqual(ctx.sites, [(a,s) for _,a,s in mod.SITES])
        self.assertEqual(len(ctx.patches), len(mod.SITES))

    def test_every_signature_is_checked_before_any_emission(self):
        for bad_index in range(len(mod.SITES)):
            ctx = Context()
            def reject(address, signature, rejected=mod.SITES[bad_index][1]):
                if address == rejected:
                    raise ValueError("signature")
            ctx.site = reject
            with patch.dict(os.environ, {mod.ENV: "1"}), self.assertRaises(ValueError):
                mod.apply(ctx)
            self.assertFalse(ctx.words or ctx.patches)

    def test_checked_in_words_equal_assembly(self):
        assert generated.__file__ is not None
        generator.DIST.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=generator.DIST) as directory:
            binary, symbols = generator.compile_hooks(Path(directory))
            self.assertEqual(generator.generated(binary,symbols),Path(generated.__file__).read_text())


@unittest.skipUnless(os.environ.get("PLA_MAIN") and uc_api is not None,
                     "set PLA_MAIN to original main and install Unicorn")
class NativeTravel(unittest.TestCase):
    MODEL, VIEW, ARG, STRING, VECTOR, ACTION = [0x600000+i*0x1000 for i in range(6)]
    SP, STATE, STOP = 0x609000, 0x5100440, 0x60a000

    @classmethod
    def setUpClass(cls):
        cls.original = Path(os.environ["PLA_MAIN"]).read_bytes()
        cls.ctx = Context()
        with patch.dict(os.environ, {mod.ENV:"1"}):
            mod.apply(cls.ctx)
        for _,address,signature in mod.SITES:
            assert cls.original[address:address+len(bytes.fromhex(signature))].hex()==signature

    def setUp(self):
        assert uc_api is not None and arm is not None
        self.u = uc_api.Uc(uc_api.UC_ARCH_ARM64,uc_api.UC_MODE_ARM)
        pages = {a&~0xfff for _,a,_ in mod.SITES}
        pages |= {0x5000000,0x5100000,0x121c000,0x121d000,0x4279000,0x4104000,0x4105000,0x155b000,0x1228000}
        for page in pages:self.u.mem_map(page,0x1000)
        self.u.mem_map(0x600000,0x20000)
        for _,address,signature in mod.SITES:
            self.u.mem_write(address,self.original[address:address+len(bytes.fromhex(signature))])
        self.u.mem_write(0x5000000,struct.pack("<%dI"%len(self.ctx.words),*self.ctx.words))
        for address,words,_ in self.ctx.patches:
            self.u.mem_write(address,struct.pack("<%dI"%len(words),*words))
        self.u.mem_write(self.VIEW+0x5c0,struct.pack("<Q",self.MODEL))

    def put(self,address,value,size=8):
        self.u.mem_write(address,value.to_bytes(size,"little"))
    def get(self,address,size=8):
        return int.from_bytes(self.u.mem_read(address,size),"little")
    def state(self):
        return struct.unpack("<IIQQQ",self.u.mem_read(self.STATE,32))
    def seed(self,overrides):
        for i in range(31):self.u.reg_write(getattr(arm,f"UC_ARM64_REG_X{i}"),0xabc000+i)
        for i in range(32):self.u.reg_write(getattr(arm,f"UC_ARM64_REG_Q{i}"),0x12345678+i)
        self.u.reg_write(arm.UC_ARM64_REG_SP,self.SP)
        self.u.reg_write(arm.UC_ARM64_REG_NZCV,0xa0000000)
        for i,value in overrides.items():self.u.reg_write(getattr(arm,f"UC_ARM64_REG_X{i}"),value)
    def run_hook(self,name,registers=None,changed=None,site=None):
        self.seed(registers or {})
        before=[self.u.reg_read(getattr(arm,f"UC_ARM64_REG_X{i}")) for i in range(31)]
        address=site or next(a for n,a,_ in mod.SITES if n==name)
        self.u.emu_start(address,address+4,count=300)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_PC),address+4)
        expected=before.copy()
        for i,value in (changed or {}).items():expected[i]=value
        self.assertEqual([self.u.reg_read(getattr(arm,f"UC_ARM64_REG_X{i}")) for i in range(31)],expected)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_SP),self.SP-(0xa0 if name=="marker" else 0))
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_NZCV),0xa0000000)
        self.assertEqual([self.u.reg_read(getattr(arm,f"UC_ARM64_REG_Q{i}")) for i in range(32)],
                         [0x12345678+i for i in range(32)])

    def argument(self,text=mod.MARKER,hash_value=mod.MARKER_HASH,length=None):
        self.put(self.ARG+0x78,self.VECTOR)
        self.put(self.ARG+0x80,self.VECTOR+8)
        self.put(self.VECTOR,self.STRING)
        self.put(self.STRING+0x58,hash_value)
        self.put(self.STRING+0x60,self.STRING+0x100)
        self.put(self.STRING+0x68,len(text) if length is None else length)
        self.u.mem_write(self.STRING+0x100,text+b"\0")

    def authorize(self,source=0,mode=1):
        self.argument()
        self.run_hook("marker",{1:self.ARG})
        self.assertEqual(self.state(),(1,0,0,0,0))
        self.run_hook("created",{21:self.ACTION,20:0x123456}, {8:0x123456})
        self.run_hook("returned",changed={0:2})
        self.assertEqual(self.state(),(0,0,self.ACTION,0,0))
        self.run_hook("request",{19:self.ACTION},{1:3})
        self.put(self.MODEL+0x80,mode,4)
        self.put(self.MODEL+0x88,source,4)
        self.put(self.MODEL+0x350,1,1)
        self.run_hook("opened",{21:self.MODEL})
        self.assertEqual(self.get(self.MODEL+0x350,1),0)

    def test_literal_marker_is_exact_and_every_entry_clears_stale_state(self):
        for invalid in ("empty","unknown","hash","bytes","length","null_context","null_begin","short_vector","reverse_vector","null_string","null_bytes"):
            with self.subTest(invalid=invalid):
                self.u.mem_write(self.STATE,b"\xff"*32)
                self.argument()
                ctx=self.ARG
                if invalid=="empty":self.argument(b"",data._hash(""))
                if invalid=="unknown":self.argument(b"ordinary",data._hash("ordinary"))
                if invalid=="hash":self.put(self.STRING+0x58,mod.MARKER_HASH^1)
                if invalid=="bytes":self.u.mem_write(self.STRING+0x100,b"X")
                if invalid=="length":self.put(self.STRING+0x68,19)
                if invalid=="null_context":ctx=0
                if invalid=="null_begin":self.put(self.ARG+0x78,0)
                if invalid=="short_vector":self.put(self.ARG+0x80,self.VECTOR+4)
                if invalid=="reverse_vector":self.put(self.ARG+0x80,self.VECTOR-8)
                if invalid=="null_string":self.put(self.VECTOR,0)
                if invalid=="null_bytes":self.put(self.STRING+0x60,0)
                self.run_hook("marker",{1:ctx})
                self.assertEqual(self.state(),(0,0,0,0,0))
        self.argument()
        self.run_hook("marker",{1:self.ARG})
        self.assertEqual(self.state(),(1,0,0,0,0))

    def test_failed_creation_return_request_and_reopen_cannot_reuse_marker(self):
        self.argument();self.run_hook("marker",{1:self.ARG})
        self.run_hook("created",{21:0,20:0x111},{8:0x111})
        self.assertEqual(self.state(),(0,0,0,0,0))
        self.argument();self.run_hook("marker",{1:self.ARG})
        self.run_hook("returned",changed={0:2})
        self.run_hook("created",{21:self.ACTION,20:0x111},{8:0x111})
        self.assertEqual(self.state(),(0,0,0,0,0))
        self.authorize()
        self.assertEqual(self.state(),(0,0,self.ACTION,self.MODEL,1))
        self.run_hook("opened",{21:self.MODEL}) # reinit consumes no token
        self.assertEqual(self.state(),(0,0,0,0,0))
        self.authorize()
        self.run_hook("request",{19:self.ACTION+8},{1:3})
        self.assertEqual(self.state(),(0,0,0,0,0))
        # Request accepted by factory, but UI never initialized: completion/failure
        # still clears the armed capability before another ordinary map.
        self.argument();self.run_hook("marker",{1:self.ARG})
        self.run_hook("created",{21:self.ACTION,20:0x111},{8:0x111})
        self.run_hook("request",{19:self.ACTION},{1:3})
        self.run_hook("finished",{0:1},{8:0xfffffffe})
        self.assertEqual(self.state(),(0,1,self.ACTION,0,0))
        for result in (1, 0xffffffff, 0, 2):
            self.u.mem_write(self.STATE,struct.pack("<IIQQQ",0,1,self.ACTION,0,0))
            self.run_hook("finished",{0:result},{8:(~result)&0xffffffff})
            self.assertEqual(self.state(),(0,1,self.ACTION,0,0) if result&1 else (0,0,0,0,0))

    def test_stock_scheduler_does_not_poll_parent_while_child_is_pending(self):
        # Execute the original top-action update and return branch. The child
        # callback's pending result is modeled; native UIResident uses exactly
        # that result while its app handle is live (275eeac -> 275f280).
        self.u.mem_map(0xc89000,0x2000)
        self.u.mem_write(0xc89e68,self.original[0xc89e68:0xc8a170])
        manager, child, parent, vtable, callback = 0x60b000,0x60c000,0x60d000,0x60e000,0x60f000
        self.put(manager+0x70,child);self.put(child+0x68,parent)
        self.put(child,vtable);self.put(child+0x74,1,4);self.put(vtable+0x50,callback)
        self.u.mem_write(callback,struct.pack("<II",0x52800000,0xd65f03c0)) # MOV0;RET
        calls=[]
        def observe(u,address,size,user):
            if address==callback:calls.append(u.reg_read(arm.UC_ARM64_REG_X0))
        self.u.hook_add(uc_api.UC_HOOK_CODE,observe)
        self.authorize()
        capability=self.state()
        self.seed({0:manager})
        self.u.emu_start(0xc89e68,0xc89e84,count=100)
        self.assertEqual(calls,[child])
        self.assertEqual(self.get(manager+0x70),child)
        self.assertEqual(self.get(child+0x68),parent)
        self.assertEqual(self.state(),capability)
        self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_X0),0)

    def test_original_map_initialization_preserves_mode_and_captures_source(self):
        self.u.mem_write(0x12212b0,self.original[0x12212b0:0x1221380])
        opened=next(row for row in self.ctx.patches if row[0]==0x1221324)
        self.u.mem_write(opened[0],struct.pack("<I",opened[1][0]))
        self.put(self.VIEW+0x720,self.ARG)
        self.put(self.ARG+0x98,0xffffffff,4) # force ordinary first-open path
        for mode in (0,1):
            for source in range(7):
                self.argument();self.run_hook("marker",{1:self.ARG})
                self.run_hook("created",{21:self.ACTION,20:0x111},{8:0x111})
                self.run_hook("request",{19:self.ACTION},{1:3})
                self.put(self.ARG,mode,4)
                self.seed({0:source,8:self.ARG,19:self.VIEW,20:self.ARG,21:self.MODEL})
                self.u.emu_start(0x12212b0,0x1221328,count=200)
                self.assertEqual(self.get(self.MODEL+0x80,4),mode)
                self.assertEqual(self.get(self.MODEL+0x88,4),source)
                self.assertEqual(self.get(self.MODEL+0x84,4),7 if mode==1 else source)
                self.assertEqual(self.state(),(0,0,self.ACTION,self.MODEL,source+1)
                                 if mode==1 and source<=4 else (0,0,0,0,0))

    def test_only_private_departure_initialization_binds_ordinary_field_source(self):
        for mode in (0,1,2):
            for source in (*range(8),0xffffffff):
                self.authorize(source,mode)
                expected=(0,0,self.ACTION,self.MODEL,source+1) if mode==1 and source<=4 else (0,0,0,0,0)
                self.assertEqual(self.state(),expected)

    def test_both_queries_require_exact_bound_model_mode_source_and_field_arguments(self):
        for site in (0x124a5b4,0x124ccdc):
            for private,mode,source,selected,actual,full,wrong_model in (
                (True,1,0,1,0,0,False),(True,1,4,0,4,0,False),
                (False,1,0,1,0,0,False),(False,1,5,1,5,0,False),
                (True,0,0,1,0,0,False),(True,2,0,1,0,0,False),
                (True,1,0,5,0,0,False),(True,1,0,1,5,0,False),
                (True,1,0,6,0,0,False),(True,1,0,7,0,0,False),
                (True,1,0,0xffffffff,0,0,False),(True,1,0,1,0,1,False),
                (True,1,0,1,0,0,True),(True,1,6,1,0,0,False)):
                self.u.mem_write(self.STATE,bytes(32))
                self.put(self.MODEL+0x80,mode,4)
                if private:
                    self.put(self.STATE+16,self.MODEL+(8 if wrong_model else 0))
                    self.put(self.STATE+24,source+1)
                self.seed({0:selected,1:actual,2:self.MODEL+0xe4,3:full,19:self.VIEW})
                before=[self.u.reg_read(getattr(arm,f"UC_ARM64_REG_X{i}")) for i in range(31)]
                self.u.emu_start(site,0x121c8b8,count=150)
                expected=before.copy();expected[30]=site+4
                if private and mode==1 and source<=4 and selected<=4 and actual<=4 and full==0 and not wrong_model:
                    expected[1]=selected
                self.assertEqual([self.u.reg_read(getattr(arm,f"UC_ARM64_REG_X{i}")) for i in range(31)],expected)
                self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_NZCV),0xa0000000)
                self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_SP),self.SP)

    def test_private_dispatch_captures_source_before_selected_region_mutates(self):
        self.u.mem_write(0x1228e5c,self.original[0x1228e5c:0x1228eb4])
        for private,source,selected,mode,confirmed in (
            (False,5,0,1,1), # ordinary Village departure after selection overwrites+88
            (False,0,1,1,1),(False,0,1,0,1),
            (True,0,4,1,1),(True,4,0,1,1),(True,0,1,1,0),
            (True,5,0,1,1),(True,6,0,1,1),(True,0,5,1,1),
            (True,0,1,0,1),(True,0,1,2,1)):
            self.u.mem_write(self.STATE,bytes(32))
            if private:self.authorize(source,mode)
            self.put(self.MODEL+0x80,mode,4)
            self.put(self.MODEL+0x88,selected,4)
            self.put(self.MODEL+0x350,confirmed,1)
            self.seed({20:self.MODEL})
            self.u.emu_start(0x1228e5c,0x155b1f8,count=150)
            descriptor=self.SP+(0x28 if confirmed else 0x48)
            expected=data.WORLD_DEPARTURE_EVENT if confirmed else 0x114fe10eedd9d9be
            if private and source<=4 and selected<=4 and mode==1 and confirmed:expected=mod.EVENT_HASH
            self.assertEqual(self.get(descriptor),expected)
            self.assertEqual(self.state(),(0,0,0,0,0))
            self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_SP),self.SP)
            for i in range(19,30):
                self.assertEqual(self.u.reg_read(getattr(arm,f"UC_ARM64_REG_X{i}")),
                                 self.MODEL if i==20 else 0xabc000+i)

    def setup_native_flags(self,open_camps,open_regions=(0,1,2,3,4)):
        # Actual routine reads its original constant tables and event-work hash
        # map. Only the stock story-chapter helper is mocked (not camp filtering).
        self.u.mem_write(0x121c8b8,self.original[0x121c8b8:0x121d0f4])
        self.u.mem_write(0x121d328,self.original[0x121d328:0x121d580])
        self.u.mem_write(0x121c25c,struct.pack("<I",0xd65f03c0))
        self.u.mem_write(0x4104000,self.original[0x4104000:0x4106000])
        self.u.mem_map(0x397a000,0x1000)
        self.u.mem_write(0x397a000,self.original[0x397a000:0x397b000])
        self.put(0x4279558,0x60e000);self.put(0x60e000,1,1)
        self.put(0x4279560,0x60e008);self.put(0x60e008,0x60f000)
        self.put(0x4279568,0x60e010)
        self.put(0x60f228,0x610000);self.put(0x610058,0x611000)
        self.put(0x611018,0x610000);self.put(0x611010,1);self.put(0x61100c,100,4)
        self.put(0x6101b8,0x612000);self.put(0x612000,0x613000);self.put(0x612008,1)
        self.put(0x613000,0x613100);self.put(0x613100,0x614000)
        self.u.mem_write(0x60d000,b"flag\0")
        flags={}
        for table,count,opened in ((0x4104d48,7,open_regions),(0x4104df0,26,open_camps)):
            for i in range(count):
                a=table+i*24
                key=struct.unpack_from("<Q",self.original,a)[0]
                self.put(a+8,0x60d000)
                flags[key]=int(i in opened)
        for index,(key,value) in enumerate(flags.items()):
            a=0x614000+index*0x30
            self.put(a,a+0x30 if index+1<len(flags) else 0)
            self.put(a+8,key);self.put(a+16,key);self.put(a+24,value,1)
        def chapter(u,address,size,user):
            if address==0x121c25c:u.reg_write(arm.UC_ARM64_REG_X0,0)
        self.u.hook_add(uc_api.UC_HOOK_CODE,chapter)

    def test_both_original_callers_reject_locked_regions_before_private_query(self):
        self.setup_native_flags(open_camps={1,5,8,12,16},open_regions={0,2,4})
        self.u.mem_write(0x124a584,self.original[0x124a584:0x124a5d0])
        self.u.mem_write(0x124ccb4,self.original[0x124ccb4:0x124cce4])
        for address,words,_ in self.ctx.patches:
            if address in (0x124a5b4,0x124ccdc):
                self.u.mem_write(address,struct.pack("<I",words[0]))
        self.put(self.MODEL+0x80,1,4)
        self.put(self.STATE+16,self.MODEL);self.put(self.STATE+24,1)
        calls=[]
        def observe(u,address,size,user):
            if address==0x121c8b8:calls.append(address)
            if address==0x124cce4:u.emu_stop()
        self.u.hook_add(uc_api.UC_HOOK_CODE,observe)
        for region in range(5):
            for prompt in (True,False):
                calls.clear()
                self.put(self.VIEW+0x95a,0,1)
                self.seed({19:self.VIEW,20:0 if prompt else region,21:region if prompt else 0})
                self.u.emu_start(0x124a584 if prompt else 0x124ccb4,
                                 0x124a5d0 if prompt else 0x124cd4c,count=4000)
                self.assertEqual(len(calls),int(region in {0,2,4}),(region,prompt))
                if prompt:self.assertEqual(self.get(self.VIEW+0x95a,1),int(region in {0,2,4}))
                else:self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_PC),
                                      0x124cce4 if region in {0,2,4} else 0x124cd4c)

    def test_real_native_camp_enumerator_retains_each_unlock_and_original_origin_gate(self):
        camps={0:[1,2],1:[4,5],2:[8,9],3:[11,12,13],4:[15,16]}
        self.setup_native_flags(open_camps={1,5,8,12,16},open_regions={0,2,4})
        for region,ids in camps.items():
            # Execute stock region unlock query, used before both patched calls.
            self.seed({0:region,30:self.STOP})
            self.u.emu_start(0x121d328,self.STOP,count=1000)
            self.assertEqual(self.u.reg_read(arm.UC_ARM64_REG_X0),int(region in {0,2,4}))
            for origin in range(6):
                self.seed({0:region,1:origin,2:0x60c000,3:0,30:self.STOP})
                self.u.emu_start(0x121c8b8,self.STOP,count=4000)
                count=self.get(0x60c000,4)
                actual=[self.get(0x60c004+i*4,4) for i in range(count)]
                expected=[i for i in ids if i in {1,5,8,12,16}] if origin in (region,5) else []
                self.assertEqual(actual,expected,(region,origin))
        # Execute both real query callsites -> our wrapper -> original enumerator.
        self.put(self.MODEL+0x80,1,4);self.put(self.STATE+16,self.MODEL);self.put(self.STATE+24,1)
        for site in (0x124a5b4,0x124ccdc):
            for region,ids in camps.items():
                self.seed({0:region,1:0,2:self.MODEL+0xe4,3:0,19:self.VIEW})
                self.u.emu_start(site,site+4,count=4000)
                count=self.get(self.MODEL+0xe4,4)
                actual=[self.get(self.MODEL+0xe8+i*4,4) for i in range(count)]
                self.assertEqual(actual,[i for i in ids if i in {1,5,8,12,16}])
        # All camps locked remains unavailable even for positively marked flow.
        self.u.mem_write(0x614000,bytes(0x1000))
        self.put(0x613100,0)
        self.seed({0:1,1:0,2:self.MODEL+0xe4,3:0,19:self.VIEW})
        self.u.emu_start(0x124a5b4,0x124a5b8,count=4000)
        self.assertEqual(self.get(self.MODEL+0xe4,4),0)


if __name__ == "__main__":
    unittest.main()
