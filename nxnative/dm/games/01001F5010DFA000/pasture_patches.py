"""PLA1.1.1: selected-pasture sorting, compaction and next search result.

The menu is added exclusively to All Pastures overview entries. Full Pokémon
records move through the game's storage swap API, including occupancy bits.
Name order comes from the stock localized species-name sort resource already
held by the search view. See pasture_native.c for the small freestanding body.
"""
import os, struct
from nso_asm import ADRP, B
from pasture_code import CODE, RELOCATIONS, SYMBOLS
from patch_pasture_text import TEXT_ADDITIONS, message_hash

EXTERNALS={
    'SAVE_GOT':0x4279560,
    'ReadStorageSlot':0xfe0448,
    'SwapStorageSlots':0xfe1418,
    'Species':0x2b5be48,
    'SearchMatches':0x1123198,
    'CursorIndex':0xc4bf2c,
    'ExtraPastures':0xfe630c,
    'SetCursor':0xc52f90,
    'SetPasture':0xfe677c,
    'RebuildPane':0x1115538,
    'RefreshSearch':0x11234ac,
    'dispatch_return':0x11056a0,
}
MENU_SITE=0x111593c
DISPATCH_SITE=0x110569c
CURSOR_SITE=0x112100c
PENDING_OFFSET=0x380  # private16-byte state reservation, root audited
ACTION_TABLE=0x3978380
GUARDS={
    CURSOR_SITE:'e1c7ec97e00313aa7f7a1b39',
    MENU_SITE:'55ccec97e00314aae103172a',
    DISPATCH_SITE:'604a40f9906d00941f040071',
    0xfe0448:'5f7c0071a80100547f740071',
    0xfe1418:'ffc301d1fc6f01a9fa6702a9',
    0x2b5be48:'004c40f994310014004c40f9',
    0x1123198:'f90f1bf8f85f01a9f65702a9',
    0xc4bf2c:'fd7bbfa9fd0300913f080071',
    0xc52f90:'f85fbca9f65701a9f44f02a9',
    0xfe630c:'f44fbea9fd7b01a9fd430091',
    0xfe677c:'ff8300d1fd7b01a9fd430091',
    0x1115538:'ff4302d1fc6f03a9fa6704a9',
    0x11234ac:'f90f1bf8f85f01a9f65702a9',
}


def relocated_image(base,state=0x5100000):
    if base%16:raise ValueError('Pasture payload must be16-byte aligned')
    result=bytearray(CODE)
    for offset,kind,scope,symbol,addend in RELOCATIONS:
        if scope=='local':
            assert isinstance(symbol,int)
            target=base+symbol+addend
        else:
            assert isinstance(symbol,str)
            target=(state+PENDING_OFFSET if symbol=='PasturePending' else EXTERNALS[symbol])+addend
        pc=base+offset
        word=struct.unpack_from('<I',result,offset)[0]
        if kind in (282,283): word=B(pc,target)|(0x80000000 if kind==283 else 0)
        elif kind==275: word=ADRP(word&31,pc,target)
        elif kind in (277,286,299):
            shift={277:0,286:3,299:4}[kind]
            if target%(1<<shift):raise ValueError('Misaligned pasture relocation')
            word=(word&~0x3ffc00)|(((target&4095)>>shift)<<10)
        else:raise ValueError(f'Unsupported pasture relocation{kind}')
        struct.pack_into('<I',result,offset,word)
    return bytes(result)


def apply(ctx):
    mode=os.environ.get('DM_PLA_PASTURES','1')
    if mode not in ('0','1'):raise ValueError('DM_PLA_PASTURES must be0 or1')
    if mode=='0':return
    for address,expected in GUARDS.items():ctx.site(address,expected)
    # Action9..12 are stock unused held-item options;13 is an unused move variant.
    for action in range(9,14):
        original='6f52295446a6f9610000000000000000' if action<13 else '094f295446a4f9610100000000000000'
        ctx.site(ACTION_TABLE+16*action,original)
    while ctx.here()%16:ctx.emit(0xd503201f)
    base=ctx.here()
    for word, in struct.iter_unpack('<I',relocated_image(base,ctx.state)):ctx.emit(word)
    target=base+SYMBOLS['pasture_menu_hook']
    ctx.put(MENU_SITE,[B(MENU_SITE,target)|0x80000000],
            'definitive edition: selected pasture tools in All Pastures A-menu')
    target=base+SYMBOLS['pasture_dispatch_hook']
    ctx.put(DISPATCH_SITE,[B(DISPATCH_SITE,target)],
            'definitive edition: stable scoped pasture sort, compact and next match')
    target=base+SYMBOLS['pasture_restore_cursor']
    ctx.put(CURSOR_SITE,[B(CURSOR_SITE,target)|0x80000000],
            'definitive edition: restore next-match cursor once after overview close')
    for action,label in enumerate(TEXT_ADDITIONS,9):
        value=message_hash(label)
        ctx.put(ACTION_TABLE+16*action,[value&0xffffffff,value>>32,0,0],
                'definitive edition: pasture-only action label '+label)
