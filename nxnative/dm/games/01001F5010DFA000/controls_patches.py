"""PLA 1.1.1 controls: bridge the visible host sprint setting to player Lua.

The native input builder normally reads different semantic sprint actions on foot
and mounts. Our explicit binding reads raw Switch bits 4 (left stick) and 1 (B). Hook after each eligible context has filled PlayerInputInfo,
before the existing controller receives it; preserve every other input byte.
Native field offsets are backed by the sol PlayerInputInfo registration at
main+0x227be70 (trigger +0x11, held +0x12). Context IDs: 0 Wyrdeer, 2 Basculegion,
4 Braviary, 5 on foot. Ursaluna/Sneasler retain their own specialized controls.

Only the exact AppConfig.GetIntValue("definitive", "sprint_mode") query returns
the host setting; other config calls execute their original binding unchanged.
State page: +0x250 mode (0 original,1 hold,2 toggle), +0x254 binding (0 stick,1 B),
+0x258 latch, +0x25c previous held, +0x260 previous input context, +0x264 config.
The generated words below correspond to controls_hooks.S; tests assemble it
again and execute these actual AArch64 stubs in Unicorn.
"""
import os
from nso_asm import ADRP, B
import mount_qol_patches

SPRINT_WORDS = (
    0xa9bb27e8,
    0xa9012fea,
    0xa90237ec,
    0xa9033fee,
    0xa90447f0,
    0x910263ef,
    0x90000010,
    0xb9425211,
    0x340007f1,
    0x71000a3f,
    0x540007a8,
    0xb942560c,
    0xb940726e,
    0x2a0c2231,
    0xb9426608,
    0x6b08023f,
    0x54000081,
    0xb9426208,
    0x6b0801df,
    0x54000080,
    0xb9025a1f,
    0x52800028,
    0xb9025e08,
    0xb9026611,
    0xb902620e,
    0x52800088,
    0x52800029,
    0x7100019f,
    0x1a890108,
    0xf9408aad,
    0x9ac825ad,
    0x120001ad,
    0xb94025e8,
    0xb94029e9,
    0x12007908,
    0x12007929,
    0x529999aa,
    0x72a7c98a,
    0x6b0a011f,
    0x1a9f37e8,
    0x6b0a013f,
    0x1a9f37e9,
    0x2a09010a,
    0x710015df,
    0x54000081,
    0x3400006c,
    0x3400022a,
    0x390005ff,
    0x12001e31,
    0x7100063f,
    0x54000220,
    0xb9425e08,
    0xb9025e0d,
    0xb9425a09,
    0x0a2801a8,
    0x4a080129,
    0x710011df,
    0x54000060,
    0x3500004a,
    0x2a1f03e9,
    0xb9025a09,
    0x2a0903ed,
    0x14000007,
    0xb9025e0d,
    0x2a1f03ed,
    0xb9025a1f,
    0x14000003,
    0xb9025e0d,
    0xb9025a1f,
    0x390049ed,
    0x390045ed,
    0xa94447f0,
    0xa9433fee,
    0xa94237ec,
    0xa9412fea,
    0xa8c527e8,
    0xd503201f,
    0x14000000,
)

CONFIG_WORDS = (
    0xb4000260,
    0xb4000254,
    0xaa1403e8,
    0x10000249,
    0x3840150a,
    0x3840152b,
    0x6b0b015f,
    0x54000181,
    0x35ffff8a,
    0xaa0003e8,
    0x700001a9,
    0x3840150a,
    0x3840152b,
    0x6b0b015f,
    0x540000a1,
    0x35ffff8a,
    0x90000008,
    0xb9425116,
    0x14000000,
    0xd503201f,
    0x14000000,
    0x69666564,
    0x6974696e,
    0x73006576,
    0x6e697270,
    0x6f6d5f74,
    0x00006564,
)

CONTEXT_WORDS = (
    0xa9be2be9,
    0xa90133eb,
    0x90000009,
    0xb9407268,
    0xb942612a,
    0xb942512b,
    0x6b0a011f,
    0x54000041,
    0x3500008b,
    0xb902593f,
    0x5280002c,
    0xb9025d2c,
    0xb9026128,
    0xa94133eb,
    0xa8c22be9,
    0x14000000,
)
CONTEXT_SITE = 0x25087f0
CONTEXT_SIGNATURE = "687240b91f15007121020054"

SITES = (
    (0x25090b8, "88eb009008ad42f908fddf08"),
    (0x2508b80, "604240f9604400b5ff1700f9"),
    (0x250935c, "767a40f9b62500b5e83f4139"),
    (0x25089b0, "605a40f9205000b5ff1700f9"),
)
CONFIG_SITE = 0xd9e928
CONFIG_SIGNATURE = "f7a60190f8a60190f76a40f9"

def apply(ctx):
    mode = os.environ.get("DM_PLA_CONTROLS", "1")
    if mode == "0":
        return
    if mode != "1":
        raise ValueError("DM_PLA_CONTROLS must be 0 or 1")
    mount_qol_patches.preflight(ctx)
    for site, signature in SITES:
        ctx.site(site, signature)
    ctx.site(CONFIG_SITE, CONFIG_SIGNATURE)
    ctx.site(CONTEXT_SITE, CONTEXT_SIGNATURE)
    for site, signature in SITES:
        start = ctx.here()
        for index, word in enumerate(SPRINT_WORDS):
            offset = index * 4
            if offset == 0x18:
                word = ADRP(16, ctx.here(), ctx.state)
            elif offset == 0x130:
                if site == 0x25090b8:
                    word = ADRP(8, ctx.here(), 0x4279000)
                else:
                    word = int.from_bytes(bytes.fromhex(signature)[:4], "little")
            elif offset == 0x134:
                word = B(ctx.here(), site + 4)
            ctx.emit(word)
        ctx.put(site, [B(site, start)], "definitive controls: visible sprint binding and hold/toggle mode")
    start = ctx.here()
    for index, word in enumerate(CONFIG_WORDS):
        offset = index * 4
        if offset == 0x40:
            word = ADRP(8, ctx.here(), ctx.state)
        elif offset == 0x48:
            word = B(ctx.here(), 0xd9eba0)
        elif offset == 0x4c:
            word = ADRP(23, ctx.here(), 0x427a000)
        elif offset == 0x50:
            word = B(ctx.here(), CONFIG_SITE + 4)
        ctx.emit(word)
    ctx.put(CONFIG_SITE, [B(CONFIG_SITE, start)], "definitive controls: exact named sprint-mode Lua config bridge")
    start = ctx.here()
    for index, word in enumerate(CONTEXT_WORDS):
        if index * 4 == 8:
            word = ADRP(9, ctx.here(), ctx.state)
        elif index == len(CONTEXT_WORDS) - 1:
            word = B(ctx.here(), CONTEXT_SITE + 4)
        ctx.emit(word)
    ctx.put(CONTEXT_SITE, [B(CONTEXT_SITE, start)], "definitive controls: clear sprint latch across all mount contexts and original mode")

    mount_qol_patches.apply(ctx)
