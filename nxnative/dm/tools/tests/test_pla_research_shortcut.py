"""Execute actual emitted ARM64 research hooks against synthetic native objects.

Native APIs are ABI stubs; these checks cover ownership, registers, exact menu
contents, selected Pokemon routing, fallback, and persistent parameter lifetime.
A real device is still required to verify Pokédex init/close and layout.
"""
import importlib
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
from typing import Any

TOOLS = Path(__file__).resolve().parents[1]
PROFILE = TOOLS.parent / "games/01001F5010DFA000"
sys.path[:0] = [str(TOOLS), str(PROFILE)]
mod = importlib.import_module("research_shortcut_patches")
labels = importlib.import_module("patch_research_shortcut")
try:
    uc_api: Any = importlib.import_module("unicorn")
    arm: Any = importlib.import_module("unicorn.arm64_const")
except ImportError:
    uc_api, arm = None, None


class Context:
    def __init__(self):
        self.words, self.patches, self.sites = [], [], []
    def here(self):
        return 0x5000000 + len(self.words) * 4
    def emit(self, word):
        self.words.append(word)
    def site(self, address, signature):
        self.sites.append((address, signature))
    def put(self, address, words, description):
        self.patches.append((address, words, description))


class Settings(unittest.TestCase):
    def test_disabled_invalid_and_all_sites_guarded(self):
        ctx = Context()
        with patch.dict(os.environ, {mod.ENV: "0"}):
            mod.apply(ctx)
        self.assertEqual(ctx.words, [])
        with patch.dict(os.environ, {mod.ENV: "wrong"}):
            with self.assertRaises(ValueError):
                mod.apply(Context())
        with patch.dict(os.environ, {mod.ENV: "1"}):
            mod.apply(ctx)
        self.assertEqual(ctx.sites, [(a, s) for a, s, _, _ in mod.SITES])
        self.assertEqual(len(ctx.patches), 8)
        self.assertEqual(len({a for a, *_ in ctx.patches}), 8)

    def test_signature_failure_cannot_emit_partial_patch(self):
        ctx = Context()
        def reject(address, signature):
            if address == mod.SITES[-1][0]:
                raise ValueError("signature")
        ctx.site = reject
        with self.assertRaises(ValueError):
            mod.apply(ctx)
        self.assertEqual(ctx.words, [])
        self.assertEqual(ctx.patches, [])


@unittest.skipIf(uc_api is None, "requires Unicorn")
class Native(unittest.TestCase):
    STACK = 0x638000
    RET = 0x630000
    def setUp(self):
        ctx = Context()
        with patch.dict(os.environ, {mod.ENV: "1"}):
            mod.apply(ctx)
        assert uc_api is not None and arm is not None
        self.u = uc_api.Uc(uc_api.UC_ARCH_ARM64, uc_api.UC_MODE_ARM)
        self.u.mem_map(0x600000, 0x40000)
        self.u.mem_map(0x5000000, 0x1000)
        self.u.mem_map(0x4279000, 0x1000)
        pages = {a & ~0xfff for a, *_ in mod.SITES}
        pages |= {a & ~0xfff for _, kind, a in mod.RELOCATIONS if kind in ('B', 'BL')}
        for page in pages:
            self.u.mem_map(page, 0x1000)
        self.u.mem_write(0x5000000, struct.pack('<%dI' % len(ctx.words), *ctx.words))
        for address, words, _ in ctx.patches:
            self.u.mem_write(address, struct.pack('<%dI' % len(words), *words))
        self.calls = {}
        self.trace = []
        self.stops = set()
        self.u.hook_add(uc_api.UC_HOOK_CODE, self.on_code)
        self.r(arm.UC_ARM64_REG_SP, self.STACK)
        self.r(arm.UC_ARM64_REG_LR, self.RET)
        for reg in range(arm.UC_ARM64_REG_X19, arm.UC_ARM64_REG_X28 + 1):
            self.r(reg, 0xabc000 + reg)

    def on_code(self, uc, address, size, user):
        if address in self.stops:
            self.stopped = address
            uc.emu_stop()
        elif address in self.calls:
            self.trace.append(address)
            self.calls[address]()
            self.r(arm.UC_ARM64_REG_PC, self.r(arm.UC_ARM64_REG_LR))

    def r(self, reg, value=None) -> Any:
        if value is None:
            return self.u.reg_read(reg)
        self.u.reg_write(reg, value)
    def q(self, address, value=None):
        return self.mem(address, 'Q', value)
    def w(self, address, value=None):
        return self.mem(address, 'I', value)
    def byte(self, address, value=None):
        return self.mem(address, 'B', value)
    def mem(self, address, fmt, value) -> Any:
        if value is None:
            return struct.unpack('<' + fmt, self.u.mem_read(address, struct.calcsize(fmt)))[0]
        self.u.mem_write(address, struct.pack('<' + fmt, value))
    def run_code(self, start, stops):
        self.stops = set(stops)
        self.stopped = None
        before = {r: self.r(r) for r in range(arm.UC_ARM64_REG_X19, arm.UC_ARM64_REG_X28 + 1)}
        self.u.emu_start(start, 0, count=2000)
        self.assertIn(self.stopped, self.stops, "hook failed to return")
        self.assertEqual(self.r(arm.UC_ARM64_REG_SP), self.STACK)
        self.assertEqual({r: self.r(r) for r in before}, before)

    def test_pasture_menu_retains_every_gameplay_action(self):
        for values in ([14, 6, 24, 15, 3, 0, 0], [14, 6, 24, 8, 15, 3, 0],
                       [18, 6, 0, 0, 0, 0, 0], [0]*7):
            with self.subTest(values=values):
                row, dest = 0x600000, 0x600044
                self.u.mem_write(row, b'L'*0x2c + struct.pack('<7I', *values) + b'R'*16)
                old = bytes(self.u.mem_read(row, 0x58))
                self.r(arm.UC_ARM64_REG_X24, row)
                self.r(arm.UC_ARM64_REG_X8, dest)
                self.run_code(0x1115d78, [0x1115d7c])
                self.assertEqual(self.r(arm.UC_ARM64_REG_W9), 7 if 6 in values[:6] else 2)
                self.assertEqual(self.r(arm.UC_ARM64_REG_X8), dest)
                self.assertEqual(bytes(self.u.mem_read(row, 0x58)), old)

    def test_bag_menu_replaces_only_cancel_on_pokemon(self):
        for values in ([6,24,8,2,0,0,0], [21,6,24,2,0,0,0], [6,2,0,0,0,0,0],
                       [2,0,0,0,0,0,0], [6,24,0,0,0,0,0]):
            with self.subTest(values=values):
                row = 0x600000
                self.u.mem_write(row, b'L'*0x2c + struct.pack('<7I', *values) + b'R'*16)
                self.r(arm.UC_ARM64_REG_X23, row)
                self.run_code(0x109c5d0, [0x109c5d4])
                expected = [7 if n == 2 and 6 in values else n for n in values]
                self.assertEqual(list(struct.unpack('<7I', self.u.mem_read(row+0x2c,28))), expected)
                self.assertEqual(bytes(self.u.mem_read(row, 0x2c)), b'L'*0x2c)
                self.assertEqual(bytes(self.u.mem_read(row+0x48, 16)), b'R'*16)
                self.assertEqual(self.r(arm.UC_ARM64_REG_X8), self.r(arm.UC_ARM64_REG_X19)+0x50)

    def test_dispatch_preserves_all_stock_action_ids(self):
        for bag, site, route, ret, reg in [
                (False,0x11053a0,0x11056f0,0x11053a4,arm.UC_ARM64_REG_W0),
                (True,0x1092d68,0x1092ee0,0x1092d6c,arm.UC_ARM64_REG_W21)]:
            for action in range(30):
                self.r(reg, action)
                self.run_code(site, [route,ret])
                self.assertEqual(self.stopped, route if action == 7 else ret)
                self.assertEqual(self.r(reg), action)
                if action != 7:
                    self.assertEqual(self.r(arm.UC_ARM64_REG_W8), (action-2)&0xffffffff)

    def run_request(self, bag, action=7, pane=0, selected=17, species=899, variant=1, present=True):
        state, data, mon, view = 0x600000,0x603000,0x604000,0x606000
        param = data + (0xa8 if bag else 0x78)
        self.r(arm.UC_ARM64_REG_X19,state)
        self.r(arm.UC_ARM64_REG_X20,pane)
        self.r(arm.UC_ARM64_REG_X21,action)
        self.r(arm.UC_ARM64_REG_X0,data)
        self.r(arm.UC_ARM64_REG_W1,selected if bag else int(pane!=0))
        self.r(arm.UC_ARM64_REG_W2,selected)
        self.q(state+(0x1a8 if bag else 0x90),view)
        self.q(0x4279560,0x608000)
        self.q(0x608000,0x609000)
        self.q(0x609248,0x60a000)
        self.byte(0x60a4a9,11)
        def stock_request():
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),data)
            self.u.mem_write(param,b'\0'*32)
            self.w(param,1 if bag or pane else 2)
            self.w(param+0x1c,selected)
        def getter():
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),view)
            self.assertEqual(self.r(arm.UC_ARM64_REG_W1),1 if bag else pane)
            self.assertEqual(self.r(arm.UC_ARM64_REG_W3),selected)
            if not bag:
                self.assertEqual(self.r(arm.UC_ARM64_REG_W2),11)
            self.r(arm.UC_ARM64_REG_X0,mon if present else 0)
        def get_species():
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),mon)
            self.r(arm.UC_ARM64_REG_W0,species)
        def get_variant():
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),mon)
            self.r(arm.UC_ARM64_REG_W0,variant)
        self.calls = {0x108fb68 if bag else 0x10fa8a0: stock_request,
                      0xc58e54: lambda:self.r(arm.UC_ARM64_REG_W0,action),
                      0x111fbdc:getter,0x2b5be48:get_species,0x2b628dc:get_variant}
        site = 0x1092f04 if bag else 0x1105768
        self.run_code(site,[site+4])
        marked = action==7 and present and species!=0
        self.assertEqual(self.w(param),(1 if bag or pane else 2) | (0x100 if marked else 0))
        self.assertEqual(self.w(param+0x1c),selected)
        self.assertEqual(self.w(param+4),species if marked else 0)
        self.assertEqual(self.byte(param+0x19),variant&1 if marked else 0)

    def test_request_captures_selected_pasture_party_and_satchel(self):
        for bag,pane,index in [(False,0,29),(False,1,5),(True,1,2)]:
            with self.subTest(bag=bag,pane=pane,index=index):
                self.run_request(bag,pane=pane,selected=index)

    def test_summary_and_missing_pokemon_never_tag_request(self):
        for bag in (False,True):
            self.run_request(bag,action=6)
            self.run_request(bag,present=False)
            self.run_request(bag,species=0)

    def run_launch(self, marked=True, global_present=True, can_attach=True, consumed=True, resource_manager=True):
        parent,heap,heap_ptr,param,param_ptr,bool_ptr,out = (0x600000,0x601000,0x602000,
                                                           0x603000,0x604000,0x605000,0x606000)
        resident,internal,child,control,weak = 0x608000,0x609000,0x610000,0x612000,0x613000
        dex = internal+0x2e04
        self.q(heap_ptr,heap);self.q(param_ptr,param);self.byte(bool_ptr,0)
        self.w(param,0x101 if marked else 1);self.w(param+4,899 if marked else 0)
        self.byte(param+0x19,1 if marked else 0);self.w(param+0x1c,5)
        self.q(0x4279698,0x607000 if global_present else 0)
        self.q(0x607000,resident);self.q(resident+0x50,internal)
        self.u.mem_write(dex,b'\x55'*0x20)
        manager = 0x614000
        self.q(internal+0x48,manager if resource_manager else 0)
        ready = False
        for reg,val in [(arm.UC_ARM64_REG_X0,parent),(arm.UC_ARM64_REG_X1,heap),(arm.UC_ARM64_REG_W2,1),
                        (arm.UC_ARM64_REG_X3,heap_ptr),(arm.UC_ARM64_REG_X4,param_ptr),
                        (arm.UC_ARM64_REG_X5,bool_ptr),(arm.UC_ARM64_REG_X8,out)]:self.r(reg,val)
        def original_summary():
            self.assertEqual(self.r(arm.UC_ARM64_REG_X4),param_ptr)
            self.assertEqual(self.w(param),1)
        def load_resource():
            nonlocal ready
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),manager)
            self.assertEqual(self.r(arm.UC_ARM64_REG_W1),5)
            ready = True
            # A real native call may overwrite every caller-saved argument.
            for reg in range(arm.UC_ARM64_REG_X0,arm.UC_ARM64_REG_X18+1):
                self.r(reg,0xfeed0000+reg)
        def factory():
            self.assertTrue(ready, "Pokédex views require the archive before construction")
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),heap)
            self.assertEqual(self.q(self.r(arm.UC_ARM64_REG_X1)),heap)
            self.assertEqual(self.byte(self.r(arm.UC_ARM64_REG_X2)),1)
            self.assertNotEqual(self.r(arm.UC_ARM64_REG_X2),bool_ptr)
            self.assertEqual(self.byte(bool_ptr),0, "Summary launch flag must stay untouched")
            self.assertEqual(self.q(self.r(arm.UC_ARM64_REG_X3)),dex)
            self.assertEqual(self.w(dex),2)
            self.assertEqual(self.w(dex+4),899)
            self.assertEqual(self.byte(dex+0x1c),1)
            self.assertEqual(bytes(self.u.mem_read(dex+8,20)),b'\x55'*20)
            self.q(self.r(arm.UC_ARM64_REG_X8),child)
            self.q(child+0x58,control);self.w(control+0xc,2)
        def weak_getter():
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),child)
            self.assertEqual(self.r(arm.UC_ARM64_REG_X8),out)
            self.q(out,weak);self.q(out+8,child)
        def attach():
            self.assertEqual(self.r(arm.UC_ARM64_REG_X0),parent)
            self.assertEqual(self.q(self.r(arm.UC_ARM64_REG_X1)),child)
            self.assertEqual(self.r(arm.UC_ARM64_REG_W2),1)
            self.assertEqual(self.r(arm.UC_ARM64_REG_W3),0)
            if consumed:self.q(self.r(arm.UC_ARM64_REG_X1),0)
        self.calls={0x1088efc:original_summary,0xc400a0:lambda:self.r(arm.UC_ARM64_REG_W0,int(can_attach)),
                    0x275841c:load_resource,0x276d000:factory,0x276d078:weak_getter,0xc400dc:attach}
        self.trace=[]
        self.run_code(0x10f28fc,[0x10f2900])
        self.assertEqual(self.w(param),1)
        self.assertEqual(self.w(param+4),0)
        self.assertEqual(self.byte(param+0x19),0)
        self.assertEqual(self.w(param+0x1c),5)
        if not marked or not global_present:
            self.assertEqual(self.trace,[0x1088efc])
        elif not can_attach or not resource_manager:
            self.assertEqual(self.trace,[0xc400a0])
            self.assertEqual(self.q(out),0);self.assertEqual(self.q(out+8),0)
        else:
            self.assertEqual(self.trace,[0xc400a0,0x275841c,0x276d000,0x276d078,0xc400dc])
            self.assertEqual(self.q(out),weak)
            self.assertEqual(self.w(control+0xc),2 if consumed else 1)
            self.assertEqual(self.w(dex+4),899)

    def test_stock_summary_launch_is_unchanged(self):
        self.run_launch(marked=False)

    def test_pokedex_uses_persistent_parameter_and_correct_weak_type(self):
        self.run_launch()
        self.run_launch(consumed=False)

    def test_launch_fallback_and_busy_parent_preserve_selection(self):
        self.run_launch(global_present=False)
        self.run_launch(can_attach=False)
        self.run_launch(resource_manager=False)


@unittest.skipUnless(uc_api is not None and os.environ.get('PLA_TEST_MAIN_IMAGE'),
                     'requires Unicorn and PLA_TEST_MAIN_IMAGE for stock lifecycle regression')
class StockLifecycle(unittest.TestCase):
    """Run the game's actual init/open/state selection/close control flow.

    Graphics, allocation and weak-ref APIs are substituted. The controller
    framework, child activation, Pokédex state selector and mode-2 opening
    branch execute original 1.1.1 instructions. The previous false flag must
    reproduce the null-state crash; true must create a state and cleanly close.
    """
    def test_activate_on_open_prevents_null_initial_state(self):
        assert uc_api is not None and arm is not None
        image = Path(os.environ['PLA_TEST_MAIN_IMAGE']).read_bytes()
        self.assertEqual(image[0xc3894c:0xc38950].hex(), 'a80240f9')
        for activate in (False, True):
            with self.subTest(activate=activate):
                self.run_lifecycle(image,activate)

    def run_lifecycle(self, image, activate):
        assert uc_api is not None and arm is not None
        u = uc_api.Uc(uc_api.UC_ARCH_ARM64, uc_api.UC_MODE_ARM)
        u.mem_map(0x1000, ((len(image)+0xfff)&~0xfff)-0x1000)
        u.mem_write(0x1000,image[0x1000:])
        u.mem_map(0x6000000,0x50000)
        ctrl, model, state, vt, statevt = 0x6000000,0x6002000,0x6004000,0x6010000,0x6011000
        group,parent,map_array,block = 0x6005000,0x6006000,0x6007000,0x6008000
        stack,ret = 0x6040000,0x6041000
        getter,on_open,on_update,on_start,on_tick,on_end = (ret+16*n for n in range(1,7))
        stops={ret}; opened=[]; ended=[]; constructed=[]
        def r(reg, value=None):
            if value is None:return u.reg_read(reg)
            u.reg_write(reg,value)
        def put(address,fmt,value):u.mem_write(address,struct.pack('<'+fmt,value))
        def get(address,fmt='Q'):return struct.unpack('<'+fmt,u.mem_read(address,struct.calcsize(fmt)))[0]
        def finish():r(arm.UC_ARM64_REG_PC,r(arm.UC_ARM64_REG_LR))
        def hook(_u,address,_size,_user):
            if address in stops:
                u.emu_stop();return
            if address == getter:
                u.mem_write(r(arm.UC_ARM64_REG_X8),b'\0'*16);finish()
            elif address == 0x1060f90:
                finish()  # empty weak handle, avoiding unrelated allocator calls
            elif address == 0x12e86c0:
                r(arm.UC_ARM64_REG_X0,model);finish()
            elif address == on_open:
                opened.append(address)
                # Real target-species OnOpen branch, including the state=5 write.
                r(arm.UC_ARM64_REG_X28,model)
                r(arm.UC_ARM64_REG_PC,0x12e6efc)
            elif address == 0x12e6f30:
                finish()  # remaining calls animate views; the state is now selected
            elif address in (0x12e599c,0x12e65dc,0x12e5cac,0x12e5fbc,0x12e62cc):
                constructed.append(address)
                put(r(arm.UC_ARM64_REG_X8),'Q',state);finish()
            elif address == 0xc3dc40:
                put(r(arm.UC_ARM64_REG_X1),'Q',get(r(arm.UC_ARM64_REG_X2)));finish()
            elif address == on_tick:
                r(arm.UC_ARM64_REG_W0,0);finish()
            elif address == on_end:
                ended.append(address);finish()
            elif address in (on_update,on_start):finish()
            elif address == 0xc39140:
                self.assertEqual(r(arm.UC_ARM64_REG_X0),ctrl+0x450)
                put(ctrl+0x498,'Q',0);finish()
        u.hook_add(uc_api.UC_HOOK_CODE,hook)
        put(ctrl,'Q',vt);put(ctrl+0x368,'Q',model)
        put(ctrl+0x4c0,'I',2);put(ctrl+0x4d0,'B',int(activate))
        for offset,target in ((0x60,on_update),(0xb8,on_update),(0xc8,0x12e5758),(0xe8,on_open)):
            put(vt+offset,'Q',target)
        put(model,'Q',statevt);put(statevt+0x10,'Q',getter)
        put(model+0xf10,'B',1)  # target-species mode established by stock parameter copying
        put(state,'Q',statevt);put(state+0x58,'Q',state+0x100)
        put(state+0x10c,'I',10)
        for offset,target in ((0x40,on_start),(0x48,on_tick),(0x50,on_end)):
            put(statevt+offset,'Q',target)
        put(ctrl+0x458,'Q',map_array);put(ctrl+0x460,'Q',map_array+8)
        put(map_array,'Q',block)
        put(group+0x138,'Q',parent);put(group+0x168,'Q',ctrl)
        put(parent,'Q',vt);put(parent+0x4c0,'I',5)
        def run(start, stop=ret):
            stops.clear();stops.add(stop)
            r(arm.UC_ARM64_REG_SP,stack);r(arm.UC_ARM64_REG_LR,ret)
            u.emu_start(start,0,count=2000)
            self.assertEqual(r(arm.UC_ARM64_REG_PC),stop)
        r(arm.UC_ARM64_REG_X0,ctrl)
        run(0xc38488)
        self.assertEqual(get(ctrl+0x4c0,'I'),5 if activate else 3)
        r(arm.UC_ARM64_REG_X19,group)
        run(0x26f95f4,0x26f93d4)
        self.assertEqual(get(ctrl+0x4c0,'I'),3)
        r(arm.UC_ARM64_REG_X0,ctrl)
        if not activate:
            with self.assertRaises(uc_api.UcError):run(0xc388d0)
            self.assertEqual(r(arm.UC_ARM64_REG_PC),0xc3894c)
            self.assertEqual(opened,[])
            self.assertEqual(constructed,[])
            return
        run(0xc388d0)
        self.assertEqual(len(opened),1)
        self.assertEqual(len(constructed),1)
        self.assertEqual(get(block),state)
        self.assertEqual(get(ctrl+0x4c0,'I'),4)
        r(arm.UC_ARM64_REG_X0,ctrl)
        run(0xc39d58)
        self.assertEqual(get(ctrl+0x4d0,'B'),0)
        self.assertEqual(get(ctrl+0x4c0,'I'),6)
        self.assertEqual(len(ended),1)


class Messages(unittest.TestCase):
    def test_mismatched_source_rejected(self):
        with self.assertRaises(ValueError):
            labels.patch_inventory_labels(b'wrong',b'wrong')

    @unittest.skipUnless(os.environ.get('PLA_ROMFS'), 'set PLA_ROMFS for source-backed message test')
    def test_original_inventory_all_other_records_unchanged(self):
        root=Path(os.environ['PLA_ROMFS'])
        for language in labels.LANGUAGES:
            with self.subTest(language=language):
                dat_path,tbl_path=labels.inventory_paths(language)
                data=(root/dat_path).read_bytes();tbl=(root/tbl_path).read_bytes()
                output=labels.patch_inventory_labels(data,tbl,language)
                names=labels._message_labels(tbl)
                count=struct.unpack_from('<H',data,2)[0]
                for index,name in enumerate(names[:count]):
                    expected=(labels.TEXT_REPLACEMENTS[name]+'\0' if name in labels.TEXT_REPLACEMENTS
                              else labels._read_message(data,index))
                    self.assertEqual(labels._read_message(output,index),expected)
                    self.assertEqual(output[26+index*8:28+index*8],data[26+index*8:28+index*8])
                self.assertEqual(struct.unpack_from('<I',output,4)[0],len(output)-16)


if __name__ == '__main__':
    unittest.main()
