#!/usr/bin/env python3
"""Append pasture-only action labels without changing stock messages/indices.

The stock inventory bank is already loaded by the pasture context menu. Apply
research's existing-label substitution first, then this append-only transform.
All ten languages get readable English fallback labels for the new actions;
every stock localized label remains unchanged.
"""
from pathlib import Path
import hashlib, struct
from patch_definitive_scripts import _crypt_message, _message_labels, _read_message

BANK='bin/message/English/common/inventory'
LABEL_SHA256='e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8'
# Original and exactly research-patched inputs are accepted; other edits fail closed.
SOURCE_DAT_SHA256={'English': ('7ebc6cf6a647f9deab292964645b61a68c709188829cb9022bb31db741d8b98f',
             'eb0711b3e30dd1c08b9e7eed89331a4faba48e889228237cd3f6c45c07c31aea'),
 'French': ('7ca59e224d078a653fec60037b117ff189e92c84684deb5d781178422190fc39',
            '09b474977edcdd448229c4188a1b152417e9814822f697a3ecec997ca4b633f1'),
 'German': ('2ffbe7210d713507b63a6622f92dfdfe0cd03a0d24bfc9f32805f2d78566f4e3',
            '8a94e8e10d245acd7f9cae1e8758ef9e8c2fc301c841bb22338c4edf3580e4ca'),
 'Italian': ('4f3e43a0e8528bb940f64821e8a4e4e78a980ed8f8218f8f25d705e8c8bc6370',
             'e24229e270d7acd1394dec100eff65d17d78bfd2bb7cb479d9dd153538f6c2f1'),
 'JPN': ('df2a2a8b2c7e1ee6305080472cd35ee1be392769cbff46f29f1da7f849b51436',
         'b26bb6733ec8fea8d3b9f9c7b882e83b44d49309e72a6d340d0fbd914048fb5b'),
 'JPN_KANJI': ('75555060c9236a6d501c02057868921396db3059cea853412cb3677b6daf6b69',
               'e100e633ead98f36afe9d61abe539d3a084acafb708693ae54b8ffb7f3f61669'),
 'Korean': ('e13f67d8507502f0cbc99cac6df7deddbdd76f88477c09461b2739ed3845a072',
            '6bbbc2278d7ef08b579a8cfb1e38835c333eca8db1a75a0b66219d25daf27c43'),
 'Simp_Chinese': ('887b2f2ebaab43c05fa8ab450978cd82c42fde1aaeaf60478536df7bbeb0503a',
                  '6700a997001d6cfc703db0d0f43582703ddff067344cd4f57ae28e7e64d649eb'),
 'Spanish': ('d49b28b8b62c2fe7daf0067839f5307dfcb87b8a58d0f959a98f03e74f4ab907',
             '627faf2dba7e7bbd0e4a53e3f3b5382c76bde58519d7d040f9e67e8ff2509271'),
 'Trad_Chinese': ('d0329321c7caf8babedef8c3385fd1774190abb876adc885f0a14f75dc1ecb20',
                  'd26e8f73d8c67a0fe2b2b16cbbd7f32804f4c11f05a60c9bd30dcd643359eacb')}
LANGUAGES=tuple(SOURCE_DAT_SHA256)
TEXT_ADDITIONS={
    'msg_ui_inventory_pasture_open':'Open pasture',
    'msg_ui_inventory_pasture_dex':'Sort this pasture: Pokédex',
    'msg_ui_inventory_pasture_name':'Sort this pasture: Name',
    'msg_ui_inventory_pasture_compact':'Compact this pasture',
    'msg_ui_inventory_pasture_next':'Next search match',
}


def message_hash(label):
    value=0xcbf29ce484222645
    for byte in label.encode('utf-8'):
        value=((value^byte)*0x100000001b3)&0xffffffffffffffff
    return value


def inventory_paths(language='English'):
    if language not in LANGUAGES:
        raise ValueError(f'Unsupported inventory language: {language}')
    prefix=f'bin/message/{language}/common/inventory'
    return prefix+'.dat',prefix+'.tbl'


def patch_inventory_labels(data,labels,language='English'):
    inventory_paths(language)
    if hashlib.sha256(data).hexdigest() not in SOURCE_DAT_SHA256[language]:
        raise ValueError(f'Unexpected PLA1.1.1 inventory.dat source: {language}')
    if hashlib.sha256(labels).hexdigest()!=LABEL_SHA256:
        raise ValueError('Pasture labels require the original PLA1.1.1 inventory.tbl')
    names=_message_labels(labels)
    sections,count,total=struct.unpack_from('<HHI',data)
    if sections!=1 or count!=39 or len(names)!=40 or names[-1]!='msg_inventory_max':
        raise ValueError('Unexpected inventory message count or terminal label')
    if struct.unpack_from('<I',data,12)[0]!=16 or total!=len(data)-16:
        raise ValueError('Unexpected inventory message section')
    if struct.unpack_from('<I',data,16)[0]!=total:
        raise ValueError('Unexpected inventory message section length')
    count_new=count+len(TEXT_ADDITIONS)
    records=[]; body=bytearray()
    start=4+count_new*8
    for index in range(count):
        offset,words,flags=struct.unpack_from('<IHH',data,20+index*8)
        if offset<4+count*8 or 16+offset+words*2>len(data):
            raise ValueError('Invalid inventory message record')
        records.append((start+len(body),words,flags))
        body.extend(data[16+offset:16+offset+words*2])
        body.extend(b'\0'*((-len(body))%4))
    for index,text in enumerate(TEXT_ADDITIONS.values(),count):
        raw=(text+'\0').encode('utf-16-le')
        words=struct.unpack('<'+'H'*(len(raw)//2),raw)
        records.append((start+len(body),len(words),0))
        body.extend(_crypt_message(words,index)); body.extend(b'\0'*((-len(body))%4))
    length=start+len(body)
    result=bytearray(data[:16]);struct.pack_into('<HHI',result,0,1,count_new,length)
    result.extend(struct.pack('<I',length))
    for record in records: result.extend(struct.pack('<IHH',*record))
    result.extend(body)
    # Keep every original index, including reference/control tokens, byte exact
    # after decryption. The terminal pseudo-label moves beyond the new entries.
    for index in range(count):
        assert _read_message(bytes(result),index)==_read_message(data,index)
    label_result=bytearray(labels[:8]);struct.pack_into('<I',label_result,4,len(names)+len(TEXT_ADDITIONS))
    offset=8; terminal=b''
    for index in range(len(names)):
        size=struct.unpack_from('<H',labels,offset+8)[0];entry=labels[offset:offset+10+size];offset+=10+size
        if index==len(names)-1:terminal=entry
        else:label_result.extend(entry)
    for name in TEXT_ADDITIONS:
        encoded=name.encode()+b'\0'
        label_result.extend(struct.pack('<QH',message_hash(name),len(encoded))+encoded)
    label_result.extend(terminal)
    assert _message_labels(bytes(label_result))==names[:-1]+list(TEXT_ADDITIONS)+names[-1:]
    return bytes(result),bytes(label_result)


def build_overlay(romfs,output,language='English'):
    romfs,output=Path(romfs),Path(output)
    bank=inventory_paths(language)[0][:-4]
    source=romfs/bank; destination=output/bank
    data=destination.with_suffix('.dat').read_bytes() if destination.with_suffix('.dat').exists() else source.with_suffix('.dat').read_bytes()
    labels=destination.with_suffix('.tbl').read_bytes() if destination.with_suffix('.tbl').exists() else source.with_suffix('.tbl').read_bytes()
    data,labels=patch_inventory_labels(data,labels,language)
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.with_suffix('.dat').write_bytes(data)
    destination.with_suffix('.tbl').write_bytes(labels)
    return [bank+'.dat',bank+'.tbl']
