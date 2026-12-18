"""PLA 1.1.1: visible research shortcut from selected pasture/party Pokemon.

Build-gated by the profile. Cancel's redundant menu row becomes View research
when the menu contains Check summary; B retains normal cancellation. The stock
Pokédex opens as a child, using the same species/variant fields as its field
shortcut. Existing Summary pending/close/selection restoration is retained.
The stock resource loader readies poke_dex.gfpak before the child is created.
The factory gets activate-on-open=true: the stock manager must call Pokédex
OnOpen before requesting its initial state (Summary's false flag skips it).
No saved Pokémon, research progress, selection indices or inventory is edited.

A transient 0x100 bit distinguishes our SummaryParam until child creation.
+4 is alignment padding used for species, +19 is its otherwise-clear flag byte.
Both are cleared before native return. The persistent UIResident Pokédex launch
parameter is used (its constructor stores a pointer; stack storage is unsafe).

Machine words are assembled from research_shortcut_aarch64.S with clang.
"""
import os
from nso_asm import ADRP, B, BL

ENV = "DM_PLA_RESEARCH_SHORTCUT"
OFFSETS = {"menu": 0, "dispatch": 0x2c, "request": 0x40, "launch": 0xcc, "child": 0x148, "bag_menu": 0x248, "bag_dispatch": 0x294, "bag_request": 0x2a8}

SITES = (
    (0x1115d78, "49008052090100b9", "menu", False),
    (0x11053a0, "080800511f590071", "dispatch", False),
    (0x1105768, "4ed4ff975fffff17", "request", True),
    (0x10f28fc, "8059fe9760a21c91", "launch", True),
    (0x109c5d0, "6842019109fd5f88", "bag_menu", False),
    (0x1092d68, "a80a0051e0031f2a", "bag_dispatch", False),
    (0x1092f04, "19f3ff97d1ffff17", "bag_request", True),
    (0x1085d7c, "600c009460a21c91", "launch", True),
)

RELOCATIONS = (
    (0x20, "B", 0x1115d7c),
    (0x28, "B", 0x1115d7c),
    (0x38, "B", 0x11053a4),
    (0x3c, "B", 0x11056f0),
    (0x48, "BL", 0x10fa8a0),
    (0x50, "BL", 0xc58e54),
    (0x5c, "ADRP9", 0x4279000),
    (0x88, "BL", 0x111fbdc),
    (0x94, "BL", 0x2b5be48),
    (0xa8, "BL", 0x2b628dc),
    (0xe0, "ADRP10", 0x4279000),
    (0x130, "LOCAL", 0x148),
    (0x144, "B", 0x1088efc),
    (0x17c, "BL", 0xc400a0),
    (0x184, "ADRP9", 0x4279000),
    (0x1a0, "BL", 0x275841c),
    (0x1c0, "BL", 0x276d000),
    (0x1cc, "BL", 0x276d078),
    (0x1ec, "BL", 0xc400dc),
    (0x290, "B", 0x109c5d4),
    (0x2a0, "B", 0x1092d6c),
    (0x2a4, "B", 0x1092ee0),
    (0x2b0, "BL", 0x108fb68),
    (0x2cc, "BL", 0x111fbdc),
    (0x2d8, "BL", 0x2b5be48),
    (0x2ec, "BL", 0x2b628dc),
)

WORDS = (
    0x52800049,  # +000
    0x9100b30a,  # +004
    0x528000cb,  # +008
    0xb840454c,  # +00c
    0x7100199f,  # +010
    0x54000080,  # +014
    0x7100056b,  # +018
    0x54ffff81,  # +01c
    0x14000000,  # +020
    0x528000e9,  # +024
    0x14000000,  # +028
    0x71001c1f,  # +02c
    0x54000060,  # +030
    0x51000808,  # +034
    0x14000000,  # +038
    0x14000000,  # +03c
    0xa9bd7bfd,  # +040
    0xa9010be0,  # +044
    0x94000000,  # +048
    0xf9404a60,  # +04c
    0x94000000,  # +050
    0x71001c1f,  # +054
    0x54000361,  # +058
    0x90000009,  # +05c
    0xf942b129,  # +060
    0xb4000309,  # +064
    0xf9400129,  # +068
    0xb40002c9,  # +06c
    0xf9412529,  # +070
    0xb4000289,  # +074
    0x3952a522,  # +078
    0x2a1403e1,  # +07c
    0xb9401be3,  # +080
    0xf9404a60,  # +084
    0x94000000,  # +088
    0xb40001c0,  # +08c
    0xf90013e0,  # +090
    0x94000000,  # +094
    0x34000160,  # +098
    0xf9400be9,  # +09c
    0xb9007d20,  # +0a0
    0xf94013e0,  # +0a4
    0x94000000,  # +0a8
    0xf9400be9,  # +0ac
    0x12000000,  # +0b0
    0x39024520,  # +0b4
    0xb940792a,  # +0b8
    0x3218014a,  # +0bc
    0xb900792a,  # +0c0
    0xa8c37bfd,  # +0c4
    0xd65f03c0,  # +0c8
    0xf9400089,  # +0cc
    0xb940012a,  # +0d0
    0x3640038a,  # +0d4
    0x1217794a,  # +0d8
    0xb900012a,  # +0dc
    0x9000000a,  # +0e0
    0xf9434d4a,  # +0e4
    0xb40002aa,  # +0e8
    0xf940014a,  # +0ec
    0xb400026a,  # +0f0
    0xf940294a,  # +0f4
    0xb400022a,  # +0f8
    0x5285c08b,  # +0fc
    0x8b0b014a,  # +100
    0x5280004b,  # +104
    0xb900014b,  # +108
    0xb940052b,  # +10c
    0xb900054b,  # +110
    0x3940652b,  # +114
    0x3900714b,  # +118
    0xb900053f,  # +11c
    0x3900653f,  # +120
    0xa9be7bfd,  # +124
    0xf9000bea,  # +128
    0x910043e4,  # +12c
    0x94000000,  # +130
    0xa8c27bfd,  # +134
    0xd65f03c0,  # +138
    0xb900053f,  # +13c
    0x3900653f,  # +140
    0x14000000,  # +144
    0xd10183ff,  # +148
    0xf9000bf9,  # +14c
    0xa9025ff8,  # +150
    0xa90357f6,  # +154
    0xa9044ff4,  # +158
    0xa9057bfd,  # +15c
    0xaa0503f5,  # +160
    0xaa0403f7,  # +164
    0xaa0303f8,  # +168
    0x2a0203f4,  # +16c
    0xaa0103f9,  # +170
    0xaa0003f3,  # +174
    0xaa0803f6,  # +178
    0x94000000,  # +17c
    0x36000600,  # +180
    0x90000009,  # +184
    0xf9434d29,  # +188
    0xf9400129,  # +18c
    0xf9402929,  # +190
    0xf9402520,  # +194
    0xb4000540,  # +198
    0x528000a1,  # +19c
    0x94000000,  # +1a0
    0x910063e8,  # +1a4
    0xaa1903e0,  # +1a8
    0xaa1803e1,  # +1ac
    0x52800029,  # +1b0
    0x390003e9,  # +1b4
    0x910003e2,  # +1b8
    0xaa1703e3,  # +1bc
    0x94000000,  # +1c0
    0xf9400fe0,  # +1c4
    0xaa1603e8,  # +1c8
    0x94000000,  # +1cc
    0xf9400fe8,  # +1d0
    0x12001e82,  # +1d4
    0x910023e1,  # +1d8
    0xaa1303e0,  # +1dc
    0x2a1f03e3,  # +1e0
    0xf9000fff,  # +1e4
    0xf90007e8,  # +1e8
    0x94000000,  # +1ec
    0xf94007e0,  # +1f0
    0xb4000180,  # +1f4
    0xf9402c08,  # +1f8
    0x91003109,  # +1fc
    0x885ffd2a,  # +200
    0x7100054a,  # +204
    0x880bfd2a,  # +208
    0x35ffffab,  # +20c
    0x540000a1,  # +210
    0xf9000d1f,  # +214
    0xf9400008,  # +218
    0xf9401108,  # +21c
    0xd63f0100,  # +220
    0xa9457bfd,  # +224
    0xf9400bf9,  # +228
    0xa9444ff4,  # +22c
    0xa94357f6,  # +230
    0xa9425ff8,  # +234
    0x910183ff,  # +238
    0xd65f03c0,  # +23c
    0xa9007edf,  # +240
    0x17fffff8,  # +244
    0x9100b2e9,  # +248
    0x528000ea,  # +24c
    0x2a1f03ec,  # +250
    0xaa1f03ed,  # +254
    0xb940012b,  # +258
    0x7100197f,  # +25c
    0x1a9f17ee,  # +260
    0x2a0e018c,  # +264
    0x7100097f,  # +268
    0x9a8d012d,  # +26c
    0x91001129,  # +270
    0x7100054a,  # +274
    0x54ffff01,  # +278
    0x3400008c,  # +27c
    0xb400006d,  # +280
    0x528000eb,  # +284
    0xb90001ab,  # +288
    0x91014268,  # +28c
    0x14000000,  # +290
    0x71001ebf,  # +294
    0x54000060,  # +298
    0x51000aa8,  # +29c
    0x14000000,  # +2a0
    0x14000000,  # +2a4
    0xa9bd7bfd,  # +2a8
    0xa90107e0,  # +2ac
    0x94000000,  # +2b0
    0x71001ebf,  # +2b4
    0x54000281,  # +2b8
    0xf940d660,  # +2bc
    0x52800021,  # +2c0
    0x2a1f03e2,  # +2c4
    0xb9401be3,  # +2c8
    0x94000000,  # +2cc
    0xb40001c0,  # +2d0
    0xf90013e0,  # +2d4
    0x94000000,  # +2d8
    0x34000160,  # +2dc
    0xf9400be9,  # +2e0
    0xb900ad20,  # +2e4
    0xf94013e0,  # +2e8
    0x94000000,  # +2ec
    0xf9400be9,  # +2f0
    0x12000000,  # +2f4
    0x39030520,  # +2f8
    0xb940a92a,  # +2fc
    0x3218014a,  # +300
    0xb900a92a,  # +304
    0xa8c37bfd,  # +308
    0xd65f03c0,  # +30c
)


def apply(ctx):
    setting = os.environ.get(ENV, "1")
    if setting not in ("0", "1"):
        raise ValueError(f"{ENV} must be 0 or 1")
    if setting == "0":
        return
    for address, signature, _name, _call in SITES:
        ctx.site(address, signature)
    start = ctx.here()
    relocations = {off: (kind, target) for off, kind, target in RELOCATIONS}
    for index, word in enumerate(WORDS):
        off = index * 4
        if off in relocations:
            kind, target = relocations[off]
            if kind.startswith("ADRP"):
                word = ADRP(int(kind[4:]), ctx.here(), target)
            elif kind == "LOCAL":
                word = BL(ctx.here(), start + target)
            else:
                word = (BL if kind == "BL" else B)(ctx.here(), target)
        ctx.emit(word)
    for address, _signature, name, call in SITES:
        branch = BL if call else B
        ctx.put(address, [branch(address, start + OFFSETS[name])],
                f"definitive edition: research shortcut {name}")
