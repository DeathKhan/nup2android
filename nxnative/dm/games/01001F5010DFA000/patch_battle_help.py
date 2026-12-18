"""English PLA 1.1.1 battle controls and tutorial clarity, with no combat patch.

The stock Swap hint is preserved: its option05 label could not be tied to
target selection in the native code or decoded battle layouts.
Stock control labels name Change target and View action order. All original
message indices, record flags and unrelated dialogue are preserved byte-for-byte.
"""
from pathlib import Path
import hashlib
import struct
from patch_definitive_scripts import _message_labels, _read_message, _crypt_message

ROOT='bin/message/English/common/'
SOURCE_SHA256={
    ROOT+'option.dat':'85c47416ca17ae149b0af3482197ea95acd525ff02ac9acee221956a10cffa43',
    ROOT+'option.tbl':'5cf7c550ecf2bc5855b4b9422313c29def8e38fe68426d93b7fa4b0e8d45c356',
    ROOT+'tips.dat':'35dfa7d7c37d81185b0d3361aee1836f0068cf724aad2ffc85b12a5755a899b1',
    ROOT+'tips.tbl':'28771195add20688f095789d2ec3b58dd59030d9fdf53b9bddd90b53a2926cb6',
}
HIGHLIGHT='\x10\x02\uff00\x06'
NORMAL='\x10\x02\uff00\x00'
BATTLE_TIP=(
    'Press the ZL Button to cycle between opposing Pokémon.\n'
    'Check the highlighted target before choosing a move.\n'
    '\n'
    f'Press the Y Button to show or hide the {HIGHLIGHT}action order{NORMAL}.\n'
    'When choosing a mastered move, use the L and R Buttons\n'
    'to change styles. Check the action order before confirming.\n'
    '\n'
    f'{HIGHLIGHT}Speed, moves, and styles{NORMAL} can change when Pokémon act.\n'
    'A Pokémon may act more than once before its opponent.'
)
TEXT_REPLACEMENTS={
    'option':{'msg_ui_option_63':'Cycle opponents','msg_ui_option_67':'Show/hide action order'},
    'tips':{'tips_title_200':'Targets and Action Order','tips_text_200_01':BATTLE_TIP},
}
EXPECTED_TEXT={
    'msg_ui_option_63':'Change target',
    'msg_ui_option_67':'View action order',
    'tips_title_200':'Action Speed in Battle',
}


def patch_messages(bank: str,data: bytes,labels: bytes) -> bytes:
    """Return a guarded DAT transform; the original TBL stays unchanged."""
    if bank not in TEXT_REPLACEMENTS:raise ValueError(f'Unknown battle-help bank: {bank}')
    for suffix,content in (('.dat',data),('.tbl',labels)):
        path=ROOT+bank+suffix
        if hashlib.sha256(content).hexdigest()!=SOURCE_SHA256[path]:
            raise ValueError(f'Unexpected PLA 1.1.1 battle-help source: {path}')
    names=_message_labels(labels)
    sections,count,total=struct.unpack_from('<HHI',data)
    if (sections!=1 or struct.unpack_from('<I',data,12)[0]!=16 or total!=len(data)-16
            or len(names)!=count+1 or struct.unpack_from('<I',data,16)[0]!=total):
        raise ValueError('Unexpected battle-help message layout')
    output=bytearray(data)
    for name,text in TEXT_REPLACEMENTS[bank].items():
        index=names.index(name)
        if name in EXPECTED_TEXT and _read_message(data,index)!=EXPECTED_TEXT[name]+'\0':
            raise ValueError(f'Unexpected battle-help original: {name}')
        output.extend(b'\0'*(-len(output)%4));position=len(output)
        plain=(text+'\0').encode('utf-16-le')
        words=struct.unpack(f'<{len(plain)//2}H',plain)
        output.extend(_crypt_message(words,index))
        # Retain the stock flags at record+6, including formatting metadata.
        struct.pack_into('<IH',output,20+index*8,position-16,len(words))
    output.extend(b'\0'*(-len(output)%4))
    struct.pack_into('<I',output,4,len(output)-16)
    struct.pack_into('<I',output,16,len(output)-16)
    return bytes(output)


def build_overlay(romfs,output):
    romfs,output=Path(romfs),Path(output)
    results={}
    # Validate all sources before writing any asset.
    for bank in TEXT_REPLACEMENTS:
        source=romfs/(ROOT+bank)
        results[ROOT+bank+'.dat']=patch_messages(bank,source.with_suffix('.dat').read_bytes(),source.with_suffix('.tbl').read_bytes())
    for path,data in results.items():
        target=output/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    return list(results)
