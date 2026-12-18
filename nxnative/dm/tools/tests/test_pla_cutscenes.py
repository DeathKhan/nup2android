"""Execute native Arceus skip paths and evolution seek on Unicorn.

No copyrighted image is included. Supply the locally decompressed Arceus 1.1.1
main via --image PATH or PLA_TEST_MAIN_IMAGE. Without it this integration test
is explicitly skipped; Unicorn is also optional for normal test discovery.

The test executes actual original functions for prompt input, skip command
completion, and command callbacks against controlled guest memory. It validates
both generated hooks, original-byte rejection, null paths and register state.
It does not substitute for device tests of rendering or real story progression.
"""
import argparse
import importlib
import importlib.util
import os
from pathlib import Path
import struct
import sys
import unittest
try:
    unicorn = importlib.import_module("unicorn")
    arm64 = importlib.import_module("unicorn.arm64_const")
    Uc = unicorn.Uc
    UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE = unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM, unicorn.UC_HOOK_CODE
except ImportError:
    Uc = None

TOOLS = Path(__file__).resolve().parents[1]
PROFILE = TOOLS.parent / "games/01001F5010DFA000"
sys.path.insert(0, str(TOOLS))
IMAGE_PATH = os.environ.get("PLA_TEST_MAIN_IMAGE")


def run_checks(image_path):
    assert Uc is not None
    spec = importlib.util.spec_from_file_location('cutscene_patches', PROFILE/'cutscene_patches.py')
    assert spec is not None and spec.loader is not None
    patch = importlib.util.module_from_spec(spec); spec.loader.exec_module(patch)
    IMAGE = image_path.read_bytes()
    class Context:
        def __init__(self, image): self.image=bytearray(image); self.writes=[]; self.pos=0x3200000; self.state=0x3100000
        def here(self): return self.pos
        def emit(self, word):
            struct.pack_into("<I",self.image,self.pos,word);self.pos+=4
        def site(self, offset, original):
            expected=bytes.fromhex(original)
            assert self.image[offset:offset+len(expected)]==expected, hex(offset)
        def put(self, offset, words, desc):
            self.writes.append(offset)
            self.image[offset:offset+4*len(words)] = struct.pack('<'+'I'*len(words),*words)
    ctx=Context(IMAGE); patch.apply(ctx); PATCHED=bytes(ctx.image)
    assert ctx.writes==[0x1459e0c,0x14585d8,0x13cf644,0x15b2f5c]+[off for _name,_bit,off,_setting,_original in patch._app_hooks()]
    assert PATCHED[0x15b2f60:0x15b2f64]==IMAGE[0x15b2f60:0x15b2f64]
    os.environ['DM_PLA_CUTSCENE_SKIP']='0'; c=Context(IMAGE); patch.apply(c); assert not c.writes
    os.environ['DM_PLA_CUTSCENE_SKIP']='1'
    for off in (0x1459e0c,0x14585d8,0x13cf640,0x15b2f58,0x2087770,0x2483808,0x2769794,0x276ada0,0x2766dac,0xd90184,0xd901c8,0xd90214,0x1370010,0x136fddc,0x294756c,*[off for _name,_bit,off,_setting,_original in patch._app_hooks()]):
        bad=bytearray(IMAGE); bad[off+4]^=1; c=Context(bad)
        try: patch.apply(c)
        except AssertionError: pass
        else: raise AssertionError('changed build accepted')
        assert not c.writes
    print('PASS enabled/disabled, exact change boundaries, all-sites fail-before-write guards')
    H=0x10000000; DEMO=H; PAY=H+0x1000; PARAM=H+0x2000; INPUT=H+0x3000
    UI=H+0x4000; FADE=H+0x5000; GUARD=H+0x6000; SINGLETON=H+0x6010; MIRROR=H+0x6020
    STACK=0x20000000; STOP=H+0xff000
    def make(patched=True):
        assert Uc is not None
        u=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
        u.ctl_set_cpu_model(arm64.UC_CPU_ARM64_MAX)   # ARMv8.1 atomics (the hold-to-skip stub's SWPAL)
        data=PATCHED if patched else IMAGE
        u.mem_map(0,(len(data)+0xfff)&~0xfff); u.mem_write(0,data)
        u.mem_map(H,0x100000); u.mem_map(STACK,0x10000)
        u.reg_write(arm64.UC_ARM64_REG_SP,STACK+0x8000)
        u.reg_write(arm64.UC_ARM64_REG_LR,STOP)
        def q(a,v): u.mem_write(a,struct.pack('<Q',v))
        def w(a,v): u.mem_write(a,struct.pack('<I',v))
        w(0x3100248,0)
        q(DEMO+0x3b0,PAY);q(DEMO+0x470,UI);q(0x4279e28,GUARD);q(0x4279e30,SINGLETON);q(0x4279e38,MIRROR)
        q(SINGLETON,FADE);u.mem_write(GUARD,b'\1')
        for off in (0x7f0,0x7f8,0x800,0x808,0x810): q(PAY+off,0xcbf29ce484222645)
        return u,q,w
    def getw(u,a): return struct.unpack('<I',u.mem_read(a,4))[0]
    def gate(patched, authored):
        u,q,w=make(patched); u.mem_write(PARAM+0x50,bytes([authored]));u.reg_write(arm64.UC_ARM64_REG_X20,PARAM)
        stop=[]
        def hook(u,a,size,data):
            if a in (0x1459e14,0x1459e38): stop.append(a);u.emu_stop()
        u.hook_add(UC_HOOK_CODE,hook);u.emu_start(0x1459e0c,0,count=10)
        assert stop==[0x1459e38 if patched or authored else 0x1459e14],stop
    for patched in (False,True):
        for authored in (0,1): gate(patched,authored)
    print('PASS original/patched allocation gate for both authored permission values')
    def input_case(name, patched, authored, state, held, trigger, ui, expected_state, confirm=False):
        u,q,w=make(patched);u.mem_write(PAY+0x8a8,bytes([authored]));w(DEMO+0x478,state);q(DEMO+0x470,UI if ui else 0)
        q(INPUT+0x110,held);q(INPUT+0x118,trigger);u.reg_write(arm64.UC_ARM64_REG_X19,DEMO);u.reg_write(arm64.UC_ARM64_REG_X22,INPUT)
        seen=[]
        def hook(u,a,size,data):
            if a in (0x145867c,0x14588d8): seen.append(a);u.emu_stop()
            elif a in (0x2746dfc,0x2746e5c,0x2746e54,0x2746e8c):
                seen.append(a);u.reg_write(arm64.UC_ARM64_REG_X0,1);u.reg_write(arm64.UC_ARM64_REG_PC,u.reg_read(arm64.UC_ARM64_REG_LR))
        u.hook_add(UC_HOOK_CODE,hook);u.emu_start(0x14585d4,0,count=1000)
        assert getw(u,DEMO+0x478)==expected_state,(name,seen)
        assert getw(u,DEMO+0x428)==(2 if confirm else 0),(name,seen)
        assert bytes(u.mem_read(PAY+0x7e8,1))==(b'\1' if confirm else b'\0'),(name,seen)
        print('PASS',name)
    input_case('authored disabled + Plus remains unchanged in original',False,0,0,0x400,0,True,0)
    input_case('enabled without input does not skip',True,0,0,0,0,True,0)
    input_case('enabled Plus opens existing prompt',True,0,0,0x400,0,True,1)
    input_case('original authored Plus still opens prompt',False,1,0,0x400,0,True,1)
    input_case('missing UI remains guarded',True,0,0,0x400,0,False,0)
    input_case('title demo: Plus does not open Skip movie?',True,4,0,0x400,0,True,0)
    input_case('evolution marker still accepts Plus',True,2,0,0x400,0,True,1)
    for null in (False,True):
        u,q,w=make();OWNER=H+0x10000;q(OWNER+0x6e0,0 if null else DEMO)
        u.reg_write(arm64.UC_ARM64_REG_X19,OWNER)   # the title passes x19
        reached=[]
        def title_start_hook(u,a,size,data,reached=reached):
            if a==0x148ff68:reached.append(a);u.emu_stop()
        u.hook_add(UC_HOOK_CODE,title_start_hook);u.emu_start(0x13cf640,0,count=30)
        assert reached and u.reg_read(arm64.UC_ARM64_REG_X0)==OWNER
        assert u.reg_read(arm64.UC_ARM64_REG_LR)==0x13cf648
        assert u.mem_read(PAY+0x8a8,1)==bytes([0 if null else 4])
    print('PASS title demo start marks only its payload and keeps the original start call')
    input_case('opening animation completes normally',True,0,1,0,0,True,2)
    input_case('B cancels prompt without skipping',True,0,2,2,0,True,3)
    input_case('Plus cancels prompt without skipping',True,0,2,0,0x400,True,3)
    input_case('X confirms native reason and skip flag',True,0,2,4,0,True,2,True)
    def drain(faded):
        u,q,w=make();u.reg_write(arm64.UC_ARM64_REG_X0,DEMO);w(DEMO+0x3b8,4);w(DEMO+0x3bc,0)
        NODE=H+0x7000; BLOCK=H+0x8000; ARRAY=H+0x9000
        q(PAY+0x1c0,NODE);q(NODE+0x18,BLOCK);q(BLOCK+0x230,ARRAY);q(BLOCK+0x238,2)
        commands=[H+0xa000,H+0xb000]; counts={c:0 for c in commands}
        for i,c in enumerate(commands):
            ref=c+0x400;q(ARRAY+i*8,c);q(c+0x58,ref);q(ref+0x18,c);q(ref+0x10,1);w(ref+0xc,100)
        stop=[]
        def hook(u,a,size,data):
            if a==STOP: stop.append(a);u.emu_stop()
            elif a in (0xcbe81c,0xc26428):
                u.reg_write(arm64.UC_ARM64_REG_X0,int(faded) if a==0xc26428 else 0)
                u.reg_write(arm64.UC_ARM64_REG_PC,u.reg_read(arm64.UC_ARM64_REG_LR))
            elif a==0x1414928:
                c=u.reg_read(arm64.UC_ARM64_REG_X0);counts[c]+=1
                assert u.mem_read(c+0xc8,1)==b'\1'
                if counts[c]>=(2 if c==commands[0] else 3):u.mem_write(c+0xc5,b'\1')
                u.reg_write(arm64.UC_ARM64_REG_PC,u.reg_read(arm64.UC_ARM64_REG_LR))
        u.hook_add(UC_HOOK_CODE,hook);u.emu_start(0x145e1c0,0,count=10000)
        assert stop,[hex(u.reg_read(arm64.UC_ARM64_REG_PC)),counts]
        assert getw(u,DEMO+0x3b8)==(5 if faded else 4)
        if faded:
            assert counts[commands[0]]>=2 and counts[commands[1]]>=3,counts
            assert all(u.mem_read(c+0xc6,1)==b'\1' for c in commands)
        else: assert not any(counts.values())
        print('PASS native sequence drain', 'executes both pending commands before state 5' if faded else 'waits for fade before advancing', counts)
    drain(False);drain(True)


    def choice_input(state, triggered, null_link=None, app_busy=0, ui_busy=0, ui_null_link=None, item_busy=0, item_null_link=None, item_hash=0x8ea3ed3dd8c601e2, empty_inventory=False, host=None):
        u,q,w=make()
        HOLD=0x3100000+patch.HOLD_STATE
        w(HOLD,7)
        if host is not None:w(HOLD+0xc,patch.HOLD_MARK);w(HOLD+8,host)
        RUNTIME=H+0x10000; FIELD=H+0x11000; MANAGER=H+0x12000; MENU=H+0x13000
        links=[(0x4279680,SINGLETON),(SINGLETON,RUNTIME),
               (RUNTIME+0xd0,FIELD),(FIELD+0x68,MANAGER),(MANAGER+0x60,MENU)]
        for index,(a,v) in enumerate(links):q(a,0 if index==null_link else v)
        UI_STORAGE=H+0x14000;UI_SINGLETON=H+0x15000;UI_INTERNAL=H+0x16000;UI_CONTROL=H+0x19000
        ui_links=[(0x4279698,UI_STORAGE),(UI_STORAGE,UI_SINGLETON),
                  (UI_SINGLETON+0x50,UI_INTERNAL),(UI_INTERNAL+0x2d30,UI_CONTROL)]
        for index,(a,v) in enumerate(ui_links):q(a,0 if index==ui_null_link else v)
        w(UI_CONTROL+0xc,ui_busy)
        ITEM_TASK=H+0x20000;ITEM_MANAGER=H+0x21000;ITEM_ENTRIES=H+0x22000
        ITEM_COMPONENT=H+0x23000;ITEM_META=H+0x24000;ITEM_POPUP=H+0x25000
        item_links=[(UI_INTERNAL+0x30,ITEM_TASK),(ITEM_TASK+0x4c8,ITEM_MANAGER),
                    (ITEM_MANAGER+0x70,ITEM_ENTRIES),(ITEM_ENTRIES+16,ITEM_COMPONENT),
                    (ITEM_COMPONENT+0x5a0,ITEM_META),(ITEM_COMPONENT+0x2c8,ITEM_POPUP)]
        for index,(a,v) in enumerate(item_links):q(a,0 if index==item_null_link else v)
        q(ITEM_MANAGER+0x78,ITEM_ENTRIES+(0 if empty_inventory else 24))
        # The first two entries exercise null component/metadata handling.
        q(ITEM_ENTRIES+8,H+0x26000)
        q(ITEM_META+0x58,item_hash);u.mem_write(ITEM_POPUP+0x1f4,bytes([item_busy]))
        w(0x3100248,app_busy);w(MENU+0x68,state&0xffffffff);q(INPUT+0xa8,triggered)
        saved={}
        for i in range(1,30):
            if i==8:continue
            value=0x400 if i==1 else 0x3000+i
            u.reg_write(arm64.UC_ARM64_REG_X0+i,value);saved[i]=value
        u.reg_write(arm64.UC_ARM64_REG_X0,INPUT)
        original_sp=u.reg_read(arm64.UC_ARM64_REG_SP)
        seen=[]
        def hook(u,a,size,data):
            if a==0xc9a45c:seen.append('input')
            elif a==0x15b2f60:u.emu_stop()
        u.hook_add(UC_HOOK_CODE,hook);u.emu_start(0x15b2f5c,0,count=500)
        busy=(state==-2 and null_link is None) or bool(app_busy) or (bool(ui_busy) and ui_null_link is None)
        busy |= bool(item_busy) and item_null_link is None and ui_null_link not in (0,1,2) and item_hash==0x8ea3ed3dd8c601e2 and not empty_inventory
        assert u.reg_read(arm64.UC_ARM64_REG_PC)==0x15b2f60
        if host is None or busy:
            assert u.reg_read(arm64.UC_ARM64_REG_X0)==int(bool(triggered&0x400) and not busy)
            assert seen==([] if busy or host is not None else ['input'])
        else:
            assert u.reg_read(arm64.UC_ARM64_REG_X0)==int(bool(host)),'hold to skip: only the host\'s yes skips'
            assert seen==[],'hold to skip: the pad is not read once the host acknowledges'
            assert getw(u,HOLD+8)==0,'the yes is taken back'
        assert getw(u,HOLD)==(7 if busy else 8),'one query counted per call, none while a choice is pending'
        if not busy:assert getw(u,HOLD+4)==patch.HOLD_MARK
        assert u.reg_read(arm64.UC_ARM64_REG_SP)==original_sp
        for i,v in saved.items():assert u.reg_read(arm64.UC_ARM64_REG_X0+i)==v,(i,hex(v))
    for state in (-2,-1,0,1):
        for triggered in (0,0x400):choice_input(state,triggered)
    for link in range(5):choice_input(-2,0x400,link)
    print('PASS event Plus query: pending choice blocks skip; completed/no choice permits; all five pointer links null-safe; caller registers/SP preserved')
    for app_busy in (1,2,4,8,16,32,64,128,256,511):choice_input(0,0x400,app_busy=app_busy)
    print('PASS native decision app busy state suppresses event Plus')
    for ui_busy in (0,1,2):choice_input(0,0x400,ui_busy=ui_busy)
    for link in range(4):choice_input(0,0x400,ui_busy=1,ui_null_link=link)
    print('PASS standard UIResident menus suppress event Plus only while live; expired/no task and all null links permit ordinary dialogue skip')

    for item_busy in (0,1,2):
        for triggered in (0,0x400):choice_input(0,triggered,item_busy=item_busy)
    for link in range(6):choice_input(0,0x400,item_busy=1,item_null_link=link)
    for link in range(4):choice_input(0,0x400,item_busy=1,ui_null_link=link)
    choice_input(0,0x400,item_busy=1,item_hash=0x1234)
    choice_input(0,0x400,item_busy=1,empty_inventory=True)
    print('PASS item-description popup blocks Plus only while open; closed, unrelated, empty and null component paths permit skip')
    for host in (0,1):
        for triggered in (0,0x400):
            choice_input(0,triggered,host=host)
            choice_input(-2,triggered,host=host)
            choice_input(0,triggered,app_busy=1,host=host)
    print('PASS hold to skip: with the host acknowledging, a tap of Plus never skips, only the host\'s yes does (taken back once); choices still block; queries counted')

    def native_app_lifecycle():
        u,q,w=make();OBJECT=H+0x70000
        regs={arm64.UC_ARM64_REG_X0+i:0x31415900+i for i in range(29)}
        for i in (21,22,23,24): regs[arm64.UC_ARM64_REG_X0+i]=OBJECT
        for reg,value in regs.items():u.reg_write(reg,value)
        u.reg_write(arm64.UC_ARM64_REG_NZCV,0xa0000000)
        hooks=list(patch._app_hooks())
        expected=0
        for _name,bit,site,setting,_original in hooks:
            if not setting:continue
            old=getw(u,0x3100248);q(OBJECT+0x78,0xffffffffffffffff)
            before_sp=u.reg_read(arm64.UC_ARM64_REG_SP)
            u.emu_start(site,site+4,count=100)
            assert getw(u,0x3100248)==old|bit
            assert bytes(u.mem_read(OBJECT+0x78,16))==b'\0'*16
            assert u.reg_read(arm64.UC_ARM64_REG_SP)==before_sp
            expected|=bit
        assert getw(u,0x3100248)==expected
        for _name,bit,site,setting,_original in reversed(hooks):
            if setting:continue
            old=getw(u,0x3100248);before_sp=u.reg_read(arm64.UC_ARM64_REG_SP)
            u.emu_start(site,site+4,count=100)
            assert getw(u,0x3100248)==old&~bit
            assert u.reg_read(arm64.UC_ARM64_REG_SP)==before_sp-0x30
            u.reg_write(arm64.UC_ARM64_REG_SP,before_sp)
            # A repeated teardown must not disturb any other active task bit.
            u.emu_start(site,site+4,count=100)
            assert getw(u,0x3100248)==old&~bit
            u.reg_write(arm64.UC_ARM64_REG_SP,before_sp)
        assert getw(u,0x3100248)==0
        assert {reg:u.reg_read(reg) for reg in regs}==regs
        assert u.reg_read(arm64.UC_ARM64_REG_NZCV)==0xa0000000
    native_app_lifecycle()
    print('PASS native app constructors/teardowns, overlapping bits, idempotent cancellation cleanup, displaced instructions, all registers and condition flags')
    print('ALL NATIVE CUTSCENE CHECKS PASSED')

    spec=importlib.util.spec_from_file_location('credits_patches',PROFILE/'credits_patches.py')
    assert spec is not None and spec.loader is not None
    credits=importlib.util.module_from_spec(spec);spec.loader.exec_module(credits)
    ctx=Context(PATCHED);ctx.pos=0x3200800;credits.apply(ctx);PATCHED=bytes(ctx.image)
    assert ctx.writes==[credits.SITE,credits.FINAL_SITE]
    for off in (credits.SITE,0x13b355c,0x13b35cc,0x13b3ce4,0x13b3ea4,0x13b3fe0):
        bad=bytearray(IMAGE);bad[off]^=1;c=Context(bad)
        try:credits.apply(c)
        except AssertionError:pass
        else:raise AssertionError('credits unrecognized original accepted')
        assert not c.writes and c.pos==0x3200000
    os.environ['DM_PLA_CUTSCENE_SKIP']='0';c=Context(IMAGE);credits.apply(c);assert not c.writes
    os.environ['DM_PLA_CUTSCENE_SKIP']='1'
    for configured,host in ((False,None),(True,None),(False,0),(False,1),(True,0)):
        for pressed in (0,1,0x400):
            for null_link in (None,0,1):
                u,q,w=make();CREDITS=H+0x60000;INPUT_MANAGER=H+0x61000
                if host is not None:w(0x3100000+0x30c,credits.HOLD_MARK);w(0x3100000+0x308,host)
                q(0x42796c0,0 if null_link==0 else SINGLETON)
                q(SINGLETON,0 if null_link==1 else INPUT_MANAGER)
                q(INPUT_MANAGER+0x118,pressed)
                q(CREDITS+0x90,H+0x62000);w(CREDITS+0x490,2)
                u.reg_write(arm64.UC_ARM64_REG_X19,CREDITS)
                initial_sp=u.reg_read(arm64.UC_ARM64_REG_SP)
                closed=[]
                def credits_scroll_hook(u,a,size,data,configured=configured,closed=closed):
                    if a==0xd9e50c:
                        u.reg_write(arm64.UC_ARM64_REG_X0,int(configured));u.reg_write(arm64.UC_ARM64_REG_PC,u.reg_read(arm64.UC_ARM64_REG_LR))
                    elif a==0x13b587c:closed.append(True);u.emu_stop()
                    elif a==0x13b3560:u.emu_stop()
                u.hook_add(UC_HOOK_CODE,credits_scroll_hook);u.emu_start(credits.SITE,0,count=100)
                expected=configured or (bool(host) if host is not None else pressed==0x400 and null_link is None)
                assert bool(closed)==expected
                assert getw(u,CREDITS+0x490)==(3 if expected else 2)
                if host is not None and not configured:assert getw(u,0x3100000+0x308)==0
                assert u.reg_read(arm64.UC_ARM64_REG_SP)==initial_sp
    print('PASS credits Plus uses original close-animation path; no input/other input continues, null links safe, config skip unchanged; with the host, only its yes (a held Plus) closes, never a tap')

    for elapsed,host in ((50,None),(300,None),(50,0),(50,1),(300,0)):
        for pressed in (0,1,0x400):
            for null_link in (None,0,1):
                u,q,w=make();CREDITS=H+0x60000;INPUT_MANAGER=H+0x61000
                if host is not None:w(0x3100000+0x30c,credits.HOLD_MARK);w(0x3100000+0x308,host)
                q(0x42796c0,0 if null_link==0 else SINGLETON)
                q(SINGLETON,0 if null_link==1 else INPUT_MANAGER)
                q(INPUT_MANAGER+0x118,pressed)
                q(CREDITS+0x90,H+0x62000);w(CREDITS+0x98,0);w(CREDITS+0x9c,elapsed)
                u.reg_write(arm64.UC_ARM64_REG_X19,CREDITS)
                saved={reg:0x12340000+reg for reg in (arm64.UC_ARM64_REG_X8,arm64.UC_ARM64_REG_X15,arm64.UC_ARM64_REG_X16,arm64.UC_ARM64_REG_X17)}
                for reg,value in saved.items():u.reg_write(reg,value)
                initial_sp=u.reg_read(arm64.UC_ARM64_REG_SP);closed=[]
                def credits_image_hook(u,a,size,data,saved=saved,initial_sp=initial_sp,closed=closed):
                    if a==credits.FINAL_SITE+4:
                        assert {reg:u.reg_read(reg) for reg in saved}==saved
                        assert u.reg_read(arm64.UC_ARM64_REG_SP)==initial_sp
                        # The original config lookup yields wait_the_end=300.
                        # Continue with its actual compare/close/state instructions.
                        u.reg_write(arm64.UC_ARM64_REG_W21,300);u.reg_write(arm64.UC_ARM64_REG_PC,0x13b3ea4)
                    elif a==0x13b6120:
                        closed.append(True);u.reg_write(arm64.UC_ARM64_REG_PC,u.reg_read(arm64.UC_ARM64_REG_LR))
                    elif a==0x13b3f18:u.emu_stop()
                u.hook_add(UC_HOOK_CODE,credits_image_hook);u.emu_start(credits.FINAL_SITE,0,count=100)
                expected=elapsed>=300 or (bool(host) if host is not None else pressed==0x400 and null_link is None)
                assert bool(closed)==expected
                assert getw(u,CREDITS+0x98)==int(expected)
                assert getw(u,CREDITS+0x9c)==elapsed
                assert u.reg_read(arm64.UC_ARM64_REG_SP)==initial_sp
    print('PASS final credits image Plus uses original timeout/close path; elapsed timer unchanged, original timeout works and null inputs safe; with the host, only its yes ends it')

    original=IMAGE
    spec=importlib.util.spec_from_file_location('evolution_result_patches',PROFILE/'evolution_result_patches.py')
    assert spec is not None and spec.loader is not None
    patch=importlib.util.module_from_spec(spec);spec.loader.exec_module(patch)
    ctx=Context(PATCHED);ctx.pos=0x3201000;patch.apply(ctx)
    PATCHED=bytes(ctx.image)
    assert ctx.writes==[patch.START_SITE,patch.CONFIRM_SITE]
    for off in (0x115e260,0x14588c4,0x14134bc,0x141365c,0x1438bec):
        bad=bytearray(original);bad[off+4]^=1;c=Context(bad)
        try:patch.apply(c)
        except AssertionError:pass
        else:raise AssertionError('unrecognized original accepted')
        assert not c.writes and c.pos==0x3200000
    os.environ['DM_PLA_CUTSCENE_SKIP']='0';c=Context(original);patch.apply(c);assert not c.writes
    os.environ['DM_PLA_CUTSCENE_SKIP']='1'
    for null in (False,True):
        u,q,w=make();MAN=H+0x10000;q(MAN+0x6e0,0 if null else DEMO)
        u.reg_write(arm64.UC_ARM64_REG_X0,MAN)
        reached=[]
        def evolution_start_hook(u,a,size,data,reached=reached):
            if a==0x148ff68:reached.append(a);u.emu_stop()
        u.hook_add(UC_HOOK_CODE,evolution_start_hook);u.emu_start(patch.START_SITE,0,count=30)
        assert reached and u.reg_read(arm64.UC_ARM64_REG_X0)==MAN
        assert u.mem_read(PAY+0x8a8,1)==bytes([0 if null else 2])
    print('PASS evolution marking only affects the expected demo payload and preserves the original start call')

    def seek(marker,frame):
        u,q,w=make();u.reg_write(arm64.UC_ARM64_REG_X19,DEMO)
        u.mem_write(PAY+0x8a8,bytes([marker]));w(PAY+0x7ec,frame)
        NODE1=H+0x20000;NODE2=H+0x21000;BLOCK1=H+0x22000;BLOCK2=H+0x23000
        ARRAY1=H+0x24000;ARRAY2=H+0x25000
        q(PAY+0x1c0,NODE1);q(NODE1,NODE2);q(NODE1+0x18,BLOCK1);q(NODE2+0x18,BLOCK2)
        cases=[(0,0,0,0),(40,220,80,0),(848,848,0,0xaf8d93f685c2ff1c),
               (904,904,2,0),(274,274,202,0),(281,281,0,0x56a2a958745e7f77),
               (1020,1020,200,0),(0,847,60,0),(692,847,40,0),
               (752,752,2,0x11abc55da747c1b4),(0,0,2,0),(668,1069,2,0),
               (627,627,1,0x11abc55da747c1b4),
               (0,847,60,0xea15fcf6fa768f5a),(692,847,40,0xea15fcf6fa768f5a)]
        commands=[H+0x30000+i*0x1000 for i in range(len(cases))]
        q(BLOCK1+0x230,ARRAY1);q(BLOCK1+0x238,3)
        q(BLOCK2+0x230,ARRAY2);q(BLOCK2+0x238,len(commands)-2)
        for i,c in enumerate(commands[:3]):q(ARRAY1+i*8,c)
        for i,c in enumerate([0]+commands[3:]):q(ARRAY2+i*8,c)
        for c,(start,end,group,kind) in zip(commands,cases):
            w(c+0x78,start);w(c+0x7c,end);w(c+0x68,group);q(c+0x70,kind)
        u.mem_write(commands[-2]+0xc4,b'\1')  # initial background already active
        expected='cancel' if marker in (2,3) else 'original'
        saved={}
        for i in list(range(8))+list(range(16,19))+list(range(20,31)):
            val=0x44000+i;u.reg_write(arm64.UC_ARM64_REG_X0+i,val);saved[i]=val
        saved_sp=u.reg_read(arm64.UC_ARM64_REG_SP)
        reached=[]
        def hook(u,a,size,data):
            if a in (0x14588c8,0x1458878):reached.append('cancel' if a==0x1458878 else 'original');u.emu_stop()
        u.hook_add(UC_HOOK_CODE,hook);u.emu_start(patch.CONFIRM_SITE,0,count=1000)
        assert reached==[expected],reached
        advanced=marker==2 and frame<847
        assert getw(u,PAY+0x7ec)==(847 if advanced else frame)
        assert [int(u.mem_read(c+0xc8,1)[0]) for c in commands]==([int(end<848 and group!=2 and kind!=0x11abc55da747c1b4 and not (kind==0xea15fcf6fa768f5a and i==len(cases)-2)) for i,(_,end,group,kind) in enumerate(cases)] if advanced else [0]*len(cases))
        assert u.mem_read(PAY+0x8a8,1)==bytes([3 if marker==2 else marker])
        assert getw(u,DEMO+0x428)==0 and u.mem_read(PAY+0x7e8,1)==b'\0'
        assert u.reg_read(arm64.UC_ARM64_REG_SP)==saved_sp
        for i,v in saved.items():assert u.reg_read(arm64.UC_ARM64_REG_X0+i)==v,i
    for marker in (0,1,2,3):
        for frame in (0,500,846,847,848,1019,1020,1030):seek(marker,frame)
    print('PASS 32 confirmation cases: ordinary demos unchanged, seek is one-shot/non-rewinding, expired effects are not created, active effects end normally, original is hidden, and final model/camera/results remain normal')

    # The result uses global input+0x118 (byte+0x11c &6), which is the
    # pressed-edge field +0xa8 of its child at+0x70 (getter c9f320).
    # Execute the original input edge calculation to prove a held confirm
    # cannot dismiss a result that opens later; release then press can.
    for previous,current in ((0,1<<33),(1<<33,1<<33),(1<<33,0),(0,1<<34)):
        u,q,w=make();CONTROL=H+0x68000
        q(CONTROL+0xe8,previous)
        u.reg_write(arm64.UC_ARM64_REG_X19,CONTROL)
        u.reg_write(arm64.UC_ARM64_REG_X10,current)
        u.reg_write(arm64.UC_ARM64_REG_X9,1)
        u.emu_start(0xc9ac40,0xc9ad00,count=2000)
        pressed=int.from_bytes(u.mem_read(CONTROL+0xa8,8),'little')
        assert pressed==current&~previous
        assert bool(pressed&(6<<32))==bool((current&~previous)&(6<<32))
    assert original[0xc9f320:0xc9f328].hex()=='00c00191c0035fd6'
    assert original[0x144a6b8:0x144a6c4].hex()=='087144391f051f7240040054'
    print('PASS original result input reads pressed-edge bits: held confirm remains zero; a fresh confirm edge is accepted')

    def command_callbacks(start,end,skipped):
        u,q,w=make();CMD=H+0x50000;fn=[H+0x60000+i*0x1000 for i in range(4)]
        w(0x7ec,1019)
        for off in (0x7f0,0x7f8,0x800,0x808,0x810):q(off,0xcbf29ce484222645)
        u.mem_write(0x81c,b'\0');w(CMD+0x78,start);w(CMD+0x7c,end);w(CMD+0xc0,0xffffffff)
        u.mem_write(CMD+0xc8,bytes([skipped]))
        for off,target in zip((0xd0,0x150,0x350,0x1d0),fn):q(CMD+off,target)
        calls=[];u.reg_write(arm64.UC_ARM64_REG_X0,CMD)
        def hook(u,a,size,data):
            if a==STOP:u.emu_stop()
            elif a in fn:calls.append(fn.index(a));u.reg_write(arm64.UC_ARM64_REG_PC,u.reg_read(arm64.UC_ARM64_REG_LR))
        u.hook_add(UC_HOOK_CODE,hook);u.emu_start(0x1414928,0,count=100000)
        assert u.reg_read(arm64.UC_ARM64_REG_PC)==STOP
        return calls,int(u.mem_read(CMD+0xc5,1)[0])
    assert command_callbacks(0,100,1)==([1,3],1)
    assert command_callbacks(0,100,0)==([0,2],1)
    assert command_callbacks(900,1083,0)==([0],0)
    assert command_callbacks(1020,1022,0)==([],0)
    print('PASS original command dispatcher uses skip start/end for earlier commands, normal initialization for spanning model commands, and leaves future result commands pending')
    print('ALL EVOLUTION SEEK CHECKS PASSED')

class NativeCutscenes(unittest.TestCase):
    def test_native_skip_and_evolution_result(self):
        if Uc is None:
            self.skipTest("requires Unicorn to execute native ARM64 instructions")
        if not IMAGE_PATH:
            self.skipTest("requires --image PATH or PLA_TEST_MAIN_IMAGE (decompressed Arceus 1.1.1 main)")
        image = Path(IMAGE_PATH).expanduser()
        if not image.is_file():
            self.fail(f"supplied native image does not exist: {image}")
        previous = os.environ.get("DM_PLA_CUTSCENE_SKIP")
        try:
            os.environ["DM_PLA_CUTSCENE_SKIP"] = "1"
            run_checks(image)
        finally:
            if previous is None:
                os.environ.pop("DM_PLA_CUTSCENE_SKIP", None)
            else:
                os.environ["DM_PLA_CUTSCENE_SKIP"] = previous


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--image")
    args, unittest_args = parser.parse_known_args()
    if args.image:
        IMAGE_PATH = args.image
    unittest.main(argv=[sys.argv[0], *unittest_args])
