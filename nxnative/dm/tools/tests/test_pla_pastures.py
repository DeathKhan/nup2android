"""Execute the shipped ARM64 pasture implementation against opaque records.

The optional original executable enables the actual stock swap implementation,
not a Python substitute. Every byte of every slot and the occupancy bitset is
checked, including untouched adjacent pastures and unrelated party memory.
"""
import importlib, os, random, struct, sys, unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch
TOOLS=Path(__file__).resolve().parents[1]
PROFILE=TOOLS.parent/'games/01001F5010DFA000'
sys.path[:0]=[str(TOOLS),str(PROFILE)]
mod=importlib.import_module("pasture_patches")
textmod=importlib.import_module("patch_pasture_text")
_messages=importlib.import_module("patch_definitive_scripts")
_read_message,_message_labels=_messages._read_message,_messages._message_labels
try:
    unicorn=importlib.import_module("unicorn")
    arm=importlib.import_module("unicorn.arm64_const")
    Uc=unicorn.Uc
    UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE=unicorn.UC_ARCH_ARM64,unicorn.UC_MODE_ARM,unicorn.UC_HOOK_CODE
except ImportError:Uc=None
ORIGINAL=Path(os.environ['PLA_MAIN_ORIGINAL']) if os.environ.get('PLA_MAIN_ORIGINAL') else None
ROMFS=Path(os.environ['PLA_ROMFS']) if os.environ.get('PLA_ROMFS') else None


class Context:
    def __init__(self):self.words=[];self.patches=[];self.sites=[];self.state=0x5100000
    def here(self):return 0x5000000+len(self.words)*4
    def emit(self,w):self.words.append(w)
    def site(self,a,s):self.sites.append((a,s))
    def put(self,a,w,s):self.patches.append((a,w,s))

class PatchBuild(unittest.TestCase):
    def test_guards_and_settings(self):
        c=Context();mod.apply(c)
        self.assertEqual(len(c.patches),8)
        if ORIGINAL is not None and ORIGINAL.is_file():
            original=ORIGINAL.read_bytes()
            for a,s in c.sites:self.assertEqual(original[a:a+len(bytes.fromhex(s))],bytes.fromhex(s),hex(a))
        with patch.dict(os.environ,{'DM_PLA_PASTURES':'0'}):
            c=Context();mod.apply(c);self.assertEqual(c.words,[])
        with patch.dict(os.environ,{'DM_PLA_PASTURES':'invalid'}):
            with self.assertRaises(ValueError):mod.apply(Context())
    def test_every_hisui_number_exactly_once(self):
        dex=struct.unpack_from('<906H',mod.CODE,mod.SYMBOLS['hisui_dex'])
        self.assertEqual(sorted(v for v in dex if v),list(range(1,243)))
        self.assertEqual([dex[s] for s in [722,724,157,503,899,905]],[1,3,6,9,50,234])

@unittest.skipIf(Uc is None,'requires Unicorn')
class NativePastures(unittest.TestCase):
    BASE=0x5000000;STOP=0x5fff000;STATE=0x600000;VIEW=0x602000
    CONFIG=0x604000;SEARCH=0x605000;SEARCH_VIEW=0x606000;NAMES=0x608000
    MANAGER=0x60a000;BOXES=0x60b000;MON=0x60d000;HEAP=0x60e000
    STORAGE=0x700000;STACK=0x690000;ENTRY=0x60f000;TEMP=0x680000
    def setup_guest(self,species,selected=1,search=None,names=None,actual_swap=False):
        assert Uc is not None
        self.uc=uc=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
        for address,size in [(self.BASE,0x2000),(0x5100000,0x1000),(self.STOP,0x1000),(0x600000,0x100000),(self.STORAGE,0x60000),(0x4279000,0x1000)]:uc.mem_map(address,size)
        pages=set(a&~4095 for a in mod.EXTERNALS.values() if a!=mod.EXTERNALS['SAVE_GOT'])
        pages|={0x32a2000,0x770000}
        for page in pages:uc.mem_map(page,0x1000)
        uc.mem_write(self.BASE,mod.relocated_image(self.BASE))
        self.q(0x4279560,0x600800);self.q(0x600800,self.MANAGER)
        self.q(self.MANAGER+0x240,self.STORAGE);self.q(self.MANAGER+0x248,self.BOXES)
        self.q(self.STATE+0x90,self.VIEW);self.q(self.STATE+0x98,self.SEARCH_VIEW)
        self.q(self.VIEW+0x1648,self.CONFIG);self.q(self.VIEW+0x1658,self.SEARCH)
        self.q(self.VIEW+0x1660,self.MON);self.q(self.VIEW+8,self.HEAP)
        self.w(self.VIEW+0x167c,1);self.b(self.BOXES+0x4a8,4);self.b(self.BOXES+0x4a9,selected)
        self.q(self.SEARCH_VIEW+0x5b8,self.NAMES);self.q(self.NAMES+0xa0,self.NAMES+0x100)
        if names is None:names=list(range(906))
        uc.mem_write(self.NAMES+0x100,struct.pack('<'+'H'*len(names),*names));self.w(self.NAMES+0xa8,len(names)*2)
        self.b(self.SEARCH+0x16,bool(search));self.search=set(search or [])
        self.cursor={0:0,1:selected};self.swaps=[];self.calls=[];self.current_species=0
        rng=random.Random(73);self.before=[]
        for box in range(4):
            records=[]
            for slot in range(30):
                s=species[slot] if box==selected else ((box+1)*20+slot)
                raw=struct.pack('<H',s)+rng.randbytes(358)
                uc.mem_write(self.slot(box,slot),raw);records.append(raw)
                self.occupied(box,slot,bool(s))
            self.before.append(records)
        self.party=rng.randbytes(6*360);uc.mem_write(0x620000,self.party)
        self.actual_swap=actual_swap
        if actual_swap:
            assert ORIGINAL is not None
            original=ORIGINAL.read_bytes();uc.mem_write(0xfe1418,original[0xfe1418:0xfe16c0])
            self.q(self.HEAP,self.HEAP+0x100)
            for offset,address in [(0x10,0x770000),(0x18,0x770004),(0xc0,0x770008)]:self.q(self.HEAP+0x100+offset,address)
        uc.hook_add(UC_HOOK_CODE,self.on_code)
    def q(self,a,v):self.uc.mem_write(a,struct.pack('<Q',v))
    def w(self,a,v):self.uc.mem_write(a,struct.pack('<I',v))
    def b(self,a,v):self.uc.mem_write(a,bytes([v]))
    def reg(self,i):return self.uc.reg_read(getattr(arm,'UC_ARM64_REG_X'+str(i)))
    def ret(self,value=None):
        if value is not None:self.uc.reg_write(arm.UC_ARM64_REG_X0,value)
        self.uc.reg_write(arm.UC_ARM64_REG_PC,self.reg(30))
    def slot(self,b,s):return self.STORAGE+0x68+b*0x2a30+s*0x168
    def occupied(self,b,s,value):
        index=b*30+s;a=self.STORAGE+0x54670+(index//64)*8
        old=struct.unpack('<Q',self.uc.mem_read(a,8))[0]
        self.q(a,(old|(1<<(index%64))) if value else (old&~(1<<(index%64))))
    def on_code(self,uc,address,size,_):
        e=mod.EXTERNALS
        if address==e['ReadStorageSlot']:
            self.assertEqual(self.reg(0),self.STORAGE)
            self.assertEqual(struct.unpack('<Q',uc.mem_read(self.reg(1),8))[0],self.MON)
            b,s=self.reg(2),self.reg(3);self.assertLess(b,4);self.assertLess(s,30)
            self.current_species=struct.unpack('<H',uc.mem_read(self.slot(b,s),2))[0];self.ret()
        elif address==e['Species']:self.ret(self.current_species)
        elif address==e['SearchMatches']:self.ret(self.current_species in self.search)
        elif address==e['CursorIndex']:self.ret(self.cursor[self.reg(1)])
        elif address==e['ExtraPastures']:self.ret(0)
        elif address==e['SetCursor']:
            self.cursor[self.reg(3)]=self.reg(1);self.ret()
        elif address==e['SetPasture']:
            self.b(self.BOXES+0x4a9,self.reg(1));self.ret()
        elif address in [e['RebuildPane'],e['RefreshSearch']]:self.calls.append(address);self.ret()
        elif address==e['SwapStorageSlots']:
            self.assertEqual(self.reg(0),self.STORAGE);self.assertEqual(self.reg(5),self.HEAP)
            b,a,c,d=[self.reg(i) for i in range(1,5)]
            self.assertEqual(b,c);self.assertLess(a,30);self.assertLess(d,30);self.swaps.append((b,a,d))
            if not self.actual_swap:
                left=bytes(uc.mem_read(self.slot(b,a),360));right=bytes(uc.mem_read(self.slot(c,d),360))
                uc.mem_write(self.slot(b,a),right);uc.mem_write(self.slot(c,d),left)
                self.occupied(b,a,bool(struct.unpack_from('<H',right)[0]));self.occupied(c,d,bool(struct.unpack_from('<H',left)[0]));self.ret()
        elif address==0x770000:self.ret(self.TEMP)
        elif address in [0x770004,0x770008]:self.ret(0)
        elif address==0x32a23b0:
            uc.mem_write(self.reg(0),bytes(uc.mem_read(self.reg(1),self.reg(2))));self.ret(self.reg(0))
    def run_fn(self,name,args,stop=None):
        uc=self.uc;uc.reg_write(arm.UC_ARM64_REG_SP,self.STACK)
        saved={}
        for i in range(19,30):
            reg=getattr(arm,'UC_ARM64_REG_X'+str(i));saved[reg]=0xabc000+i;uc.reg_write(reg,saved[reg])
        for i,v in enumerate(args):uc.reg_write(getattr(arm,'UC_ARM64_REG_X'+str(i)),v)
        uc.reg_write(arm.UC_ARM64_REG_LR,self.STOP)
        uc.emu_start(self.BASE+mod.SYMBOLS[name],stop or self.STOP,count=500000)
        self.assertEqual(uc.reg_read(arm.UC_ARM64_REG_SP),self.STACK)
        for reg,v in saved.items():self.assertEqual(uc.reg_read(reg),v)
    def after(self,b):return [bytes(self.uc.mem_read(self.slot(b,s),360)) for s in range(30)]
    def verify(self,selected,expected):
        self.assertEqual(self.after(selected),expected)
        self.assertEqual(Counter(self.after(selected)),Counter(self.before[selected]))
        for box in range(4):
            if box!=selected:self.assertEqual(self.after(box),self.before[box])
            for slot,record in enumerate(self.after(box)):
                i=box*30+slot;bits=struct.unpack('<Q',self.uc.mem_read(self.STORAGE+0x54670+i//64*8,8))[0]
                self.assertEqual(bool(bits&(1<<(i%64))),bool(struct.unpack_from('<H',record)[0]))
        self.assertEqual(bytes(self.uc.mem_read(0x620000,len(self.party))),self.party)
        self.assertLessEqual(len(self.swaps),29)
    def sort_case(self,action,species,names=None,actual=False):
        self.setup_guest(species,names=names,actual_swap=actual)
        dex=struct.unpack_from('<906H',mod.CODE,mod.SYMBOLS['hisui_dex'])
        def key(raw):
            s=struct.unpack_from('<H',raw)[0]
            if not s:return 0xffffffff
            if action==12:return 0
            if action==10:return dex[s] or 0x10000+s
            assert names is not None
            return names.index(s) if s in names else 0x10000+s
        expected=sorted(self.before[1],key=key)
        self.run_fn('pasture_action',[self.STATE,action]);self.verify(1,expected)
    def test_dex_stable_duplicates_and_hisuian_species(self):self.sort_case(10,[905,0,722,899,157,722,503,25,0,724]*3)
    def test_localized_order_uses_stock_resource(self):self.sort_case(11,[25,722,0,899,503,157]*5,[503,899,157,25,722])
    def test_compact_preserves_relative_order_and_empty_bytes(self):self.sort_case(12,[0,25,0,722,0,0,157,899,0,503]*3)
    def test_empty_and_full_pastures(self):
        for species in [[0]*30,[722]*30,list(range(1,31))]:self.sort_case(10,species)
    @unittest.skipUnless(ORIGINAL is not None and ORIGINAL.is_file(),'set PLA_MAIN_ORIGINAL for stock swap validation')
    def test_actual_stock_record_and_occupancy_swap(self):self.sort_case(10,[905,0,722,899,157,722,503,25,0,724]*3,actual=True)
    def test_guards_do_not_move_records(self):
        for mode in ['trade','mass_release','held','not_overview','missing_names','locked']:
            self.setup_guest([25,0,722]*10)
            if mode=='trade':self.w(self.CONFIG,1)
            elif mode=='mass_release':self.w(self.VIEW+0x6e0,1)
            elif mode=='held':self.b(self.VIEW+0x6f8,1)
            elif mode=='not_overview':self.w(self.VIEW+0x167c,0)
            elif mode=='missing_names':self.q(self.NAMES+0xa0,0)
            elif mode=='locked':self.cursor[1]=4
            self.run_fn('pasture_action',[self.STATE,11]);self.verify(1,self.before[1]);self.assertEqual(self.swaps,[])
    def test_next_match_wraps_and_never_moves_records(self):
        self.setup_guest([0,25,0,722]+[0]*26,search={25,722})
        self.cursor[0]=1;self.run_fn('pasture_action',[self.STATE,13])
        self.w(self.VIEW+0x167c,0);self.run_fn('pasture_restore_cursor',[self.VIEW,0,0,0,1]);self.assertEqual(self.cursor,{0:3,1:1})
        self.w(self.VIEW+0x167c,1);self.run_fn('pasture_action',[self.STATE,13])
        self.w(self.VIEW+0x167c,0);self.run_fn('pasture_restore_cursor',[self.VIEW,0,0,0,1]);self.assertEqual(self.cursor,{0:5,1:0}) # previous pasture has species25
        for box in range(4):self.assertEqual(self.after(box),self.before[box])
    def test_pending_selection_is_owned_consumed_once_and_reset(self):
        pending=0x5100000+mod.PENDING_OFFSET
        for case in ['valid','other_view','invalid_slot','wrong_phase']:
            self.setup_guest([25]*30)
            self.q(pending,self.VIEW if case!='other_view' else self.VIEW+16)
            self.w(pending+8,30 if case=='invalid_slot' else 7)
            self.w(self.VIEW+0x167c,1 if case=='wrong_phase' else 0)
            self.run_fn('pasture_restore_cursor',[self.VIEW,0,0,0,1])
            self.assertEqual(self.cursor[0],7 if case=='valid' else 0)
            self.assertEqual(bytes(self.uc.mem_read(pending,8)),bytes(8))
            self.run_fn('pasture_restore_cursor',[self.VIEW,0,0,0,1])
            self.assertEqual(self.cursor[0],0)
            self.q(pending,self.VIEW);self.w(pending+8,7)
            self.run_fn('pasture_menu',[self.ENTRY,self.VIEW])
            self.assertEqual(bytes(self.uc.mem_read(pending,8)),bytes(8))

    def test_no_match_retains_cursor(self):
        self.setup_guest([25]*30,search={999});before=dict(self.cursor)
        self.run_fn('pasture_action',[self.STATE,13]);self.assertEqual(self.cursor,before);self.assertEqual(self.swaps,[])
    @unittest.skipUnless(ORIGINAL is not None and ORIGINAL.is_file(),'set PLA_MAIN_ORIGINAL for stock dispatch/close regression')
    def test_no_match_survives_actual_dispatch_and_stock_close_cursor_reset(self):
        assert ORIGINAL is not None
        original=ORIGINAL.read_bytes()
        for legacy_clear in [True,False]:
            with self.subTest(legacy_clear=legacy_clear):
                self.setup_guest([25]*30,search={999})
                self.cursor[0]=7
                uc=self.uc
                # Execute the shipped dispatcher and the real stock continuation,
                # including its overview-close request. The ordinary animation
                # completes between this request and the later cursor-reset block.
                uc.mem_map(0x1116000,0x1000)
                uc.mem_map(0x1120000,0x2000)
                for start,end in [(0x110569c,0x11056dc),(0x1116d90,0x1116ee0),
                                  (0x1120ce0,0x1120ce8),(0x1120ff8,0x1121010)]:
                    uc.mem_write(start,original[start:end])
                uc.mem_write(mod.DISPATCH_SITE,struct.pack('<I',
                    mod.B(mod.DISPATCH_SITE,self.BASE+mod.SYMBOLS['pasture_dispatch_hook'])))
                uc.mem_write(mod.CURSOR_SITE,struct.pack('<I',
                    mod.B(mod.CURSOR_SITE,self.BASE+mod.SYMBOLS['pasture_restore_cursor'])|0x80000000))
                uc.reg_write(arm.UC_ARM64_REG_SP,self.STACK)
                uc.reg_write(arm.UC_ARM64_REG_X19,self.STATE)
                uc.reg_write(arm.UC_ARM64_REG_X0,13)
                uc.emu_start(mod.DISPATCH_SITE,0x1105380,count=500000)
                self.assertEqual(self.cursor[0],7)
                self.assertEqual(struct.unpack('<Q',uc.mem_read(self.STATE+0xb0,8))[0],5)
                pending=0x5100000+mod.PENDING_OFFSET
                self.assertEqual(struct.unpack('<Q',uc.mem_read(pending,8))[0],self.VIEW)
                if legacy_clear:
                    # Exact old no-result state reproduces the selection loss
                    # only when the real close block runs.
                    self.q(pending,0)
                self.w(self.VIEW+0x167c,0)
                uc.reg_write(arm.UC_ARM64_REG_X19,self.VIEW)
                uc.emu_start(0x1120ff8,0x1121010,count=1000)
                self.assertEqual(self.cursor[0],0 if legacy_clear else 7)
                self.assertEqual(bytes(uc.mem_read(pending,8)),bytes(8))
                self.assertEqual(uc.reg_read(arm.UC_ARM64_REG_SP),self.STACK)
                self.verify(1,self.before[1])
                self.assertEqual(self.swaps,[])

    def test_menu_visible_scope_and_search_gating(self):
        for active in [False,True]:
            self.setup_guest([25]*30,search={25} if active else None)
            self.run_fn('pasture_menu',[self.ENTRY,self.VIEW])
            actual=struct.unpack('<7I',self.uc.mem_read(self.ENTRY+0x2c,28))
            self.assertEqual(actual,(9,10,11,12,13,2,0) if active else (9,10,11,12,2,0,0))
            self.w(self.CONFIG,1);self.run_fn('pasture_menu',[self.ENTRY,self.VIEW]);self.assertEqual(bytes(self.uc.mem_read(self.ENTRY+0x2c,28)),bytes(28))

@unittest.skipUnless(ROMFS is not None and (ROMFS/(textmod.BANK+'.dat')).is_file(),'set PLA_ROMFS for text composition validation')
class MessageComposition(unittest.TestCase):
    def test_append_preserves_original_choices_and_research(self):
        assert ROMFS is not None
        research=importlib.import_module("patch_research_shortcut")
        self.assertEqual(textmod.LANGUAGES,research.LANGUAGES)
        for language in textmod.LANGUAGES:
            with self.subTest(language=language):
                dat,tbl=textmod.inventory_paths(language)
                original=(ROMFS/dat).read_bytes();labels=(ROMFS/tbl).read_bytes()
                # The standalone pass and research-composed pass both accept only
                # exact audited sources, including the correct language bank.
                textmod.patch_inventory_labels(original,labels,language)
                data=research.patch_inventory_labels(original,labels,language)
                actual,newlabels=textmod.patch_inventory_labels(data,labels,language)
                for i in range(39):self.assertEqual(_read_message(actual,i),_read_message(data,i))
                self.assertEqual(_read_message(actual,11).rstrip('\0'),'View research')
                names=_message_labels(newlabels)
                for label,value in textmod.TEXT_ADDITIONS.items():self.assertEqual(_read_message(actual,names.index(label)).rstrip('\0'),value)
                self.assertEqual(struct.unpack_from('<H',actual,2)[0],44)
                with self.assertRaises(ValueError):textmod.patch_inventory_labels(actual,newlabels,language)
                with self.assertRaises(ValueError):textmod.patch_inventory_labels(data+b'\0',labels,language)
                with self.assertRaises(ValueError):textmod.patch_inventory_labels(data,labels+b'\0',language)
                other='Spanish' if language!='Spanish' else 'English'
                with self.assertRaises(ValueError):textmod.patch_inventory_labels(data,labels,other)
        with self.assertRaises(ValueError):textmod.inventory_paths('unknown')

if __name__=='__main__':unittest.main()
