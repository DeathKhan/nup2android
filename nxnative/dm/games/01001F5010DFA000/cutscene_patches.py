"""Enable the authored demo skip machinery in Arceus 1.1.1.

Called only by this build's FRAME_STEP registration in patches.py. This changes
permission checks, not timeline completion, event flags, or the skip result.
DM_PLA_CUTSCENE_SKIP=0 at patch/build time preserves the original permissions.
Event-script permissions live in event_list.bin and are patched separately.
"""

import os


# Both checks are needed. The first allocates/loads the existing movie_skip UI;
# the second allows the demo update to process its input. Merely bypassing the
# second leaves instance+0x470 null and cannot show or activate a skip prompt.
# Each signature includes the following conditional branch so a changed layout
# fails before either replacement is installed.
_demo_gates = (
    (0x1459E0C, "8842413948010035", 0x52800028,
     "cutscene skip: create the existing Plus/X skip prompt for every demo"),
    (0x14585D8, "08a1623908050034", None,
     "cutscene skip: accept skip input regardless of the demo's authored permission, except the title screen's background demo"),
)

# The title screen plays its own demo (sd9010_title) behind "Press A". That is
# not a movie: the first gate above still creates the (hidden) movie_skip UI for
# it, but Plus there must not open "Skip movie?". The title's demo player starts
# playback with the same call as evolution (main+0x13cf640: mov x0,x19; bl
# 0x148ff68). Mark that payload's authored-permission byte with the spare value
# TITLE_MARK (stock assets use 0/1, evolution 2/3) and let the second gate
# accept input for every payload except a marked one. Nothing is saved.
TITLE_SITE = 0x13CF644
TITLE_MARK = 4
_TITLE_WORDS = (
    0xf9437008,  # ldr x8, [x0, #0x6e0]   demo instance
    0xb40000a8,  # cbz x8, #0x18
    0xf941d908,  # ldr x8, [x8, #0x3b0]   payload
    0xb4000068,  # cbz x8, #0x18
    0x52800089,  # mov w9, #TITLE_MARK
    0x3922a109,  # strb w9, [x8, #0x8a8]
    0x14000000,  # b 0x148ff68 (the original start)
)
_GATE_WORDS = (
    0x3962a108,  # ldrb w8, [x8, #0x8a8]  (the original load)
    0x7100111f,  # cmp w8, #TITLE_MARK
    0x1a9f07e8,  # cset w8, ne
    0x14000000,  # b 0x14585dc (the original cbz w8)
)


def _apply_title_exclusion(ctx):
    from nso_asm import B, BL
    gate = ctx.here()
    for index, word in enumerate(_GATE_WORDS):
        if index == len(_GATE_WORDS) - 1:
            word = B(ctx.here(), 0x14585DC)
        ctx.emit(word)
    ctx.put(0x14585D8, [B(0x14585D8, gate)], _demo_gates[1][3])
    mark = ctx.here()
    for index, word in enumerate(_TITLE_WORDS):
        if index == len(_TITLE_WORDS) - 1:
            word = B(ctx.here(), 0x148FF68)
        ctx.emit(word)
    ctx.put(TITLE_SITE, [BL(TITLE_SITE, mark)],
            "cutscene skip: mark the title screen's background demo so Plus there does nothing")


def apply(ctx):
    """Apply both build-guarded gates, or leave both untouched when disabled.

    Original entry: start parameter+0x50 is copied by main+0x1469a28 into
    demo-payload+0x8a8 (payload+0x858 holds the copied parameter object).
    main+0x1459e0c checks that parameter before creating movie_skip, and
    main+0x14585d8 checks the copied byte before handling its inputs.

    The first replacement is MOV W8,#1; the second accepts every payload but
    the title screen's marked one (TITLE_MARK, below). The null-UI check, input checks, modal-UI
    checks, fade, sequence drain and cleanup remain original. Plus opens the
    stock prompt; X confirms, while B/Plus can dismiss it. Ordinary playback
    and game input are unchanged until the player deliberately confirms.

    Confirming uses main+0x14588c4: reason=2, payload+0x7e8=1, then the normal
    fade. main+0x145e1c0 waits for that fade; main+0x145e2f8 executes pending
    commands and advances until their completion flags are set. Only then is
    instance state set to 5 (finished). Do not replace this with returning
    'done' or setting a large timeline value: that would bypass side effects.

    The evolution caller at main+0x115e160 applies the species/save changes
    after state 5 and does not branch on the skip reason. Runtime comparisons
    remain necessary for individual demo types and chained story scenes.
    """
    setting = os.environ.get("DM_PLA_CUTSCENE_SKIP", "1")
    if setting not in ("0", "1"):
        raise ValueError("DM_PLA_CUTSCENE_SKIP must be 0 or 1")
    if setting == "0":
        return
    _validate_choice_guard(ctx)
    _validate_native_apps(ctx)
    for offset, original, _replacement, _description in _demo_gates:
        ctx.site(offset, original)
    ctx.site(TITLE_SITE - 4, "e00313aa49020394")   # mov x0, x19; bl 0x148ff68
    for offset, _original, replacement, description in _demo_gates:
        if replacement is not None:
            ctx.put(offset, [replacement], description)
    _apply_title_exclusion(ctx)
    _apply_choice_guard(ctx)
    _apply_native_apps(ctx)

# Event choices use their own native context menu. Do not start the event skip
# fade while one is awaiting an answer: the script must see the real choice.
# This hook replaces only the event runner's Plus edge query (reached only while
# the running event may be skipped and is not already skipping). With no choice
# pending it no longer reads the pad: a single tap of Plus must not skip. It
# counts the query at state +0x300 and writes HOLD_MARK at +0x304; the host shows
# "+ Hold to skip" while the queries come and, once Plus has been held for a
# second, sets +0x308, which this takes back with one SWPAL (one skip per hold).
# The host acknowledges with HOLD_MARK at +0x30c; without that (a host that does
# not know the prompt) it tail-calls the original input check as before.
# Message boxes are allowed. Plus everywhere else is untouched.
_CHOICE_SITE = 0x15B2F5C
_CHOICE_WORDS = (
    0xa9be2be9,  # stp x9, x10, [sp, #-0x20]!
    0xa90133eb,  # stp x11, x12, [sp, #0x10]
    0x90000008,  # adrp x8, #0
    0xb9424908,  # ldr w8, [x8, #0x248]
    0x35000668,  # cbnz w8, #0xdc
    0x90000008,  # adrp x8, #0
    0xf9434d08,  # ldr x8, [x8, #0x698]
    0xb4000448,  # cbz x8, #0xa4
    0xf9400108,  # ldr x8, [x8]
    0xb4000408,  # cbz x8, #0xa4
    0xf9402908,  # ldr x8, [x8, #0x50]
    0xb40003c8,  # cbz x8, #0xa4
    0xf9569909,  # ldr x9, [x8, #0x2d30]
    0xb4000089,  # cbz x9, #0x44
    0x91003129,  # add x9, x9, #0xc
    0x88dffd29,  # ldar w9, [x9]
    0x350004e9,  # cbnz w9, #0xdc
    0xf9401908,  # ldr x8, [x8, #0x30]
    0xb40002e8,  # cbz x8, #0xa4
    0xf9426508,  # ldr x8, [x8, #0x4c8]
    0xb40002a8,  # cbz x8, #0xa4
    0xa9472909,  # ldp x9, x10, [x8, #0x70]
    0xb4000269,  # cbz x9, #0xa4
    0xb400024a,  # cbz x10, #0xa4
    0xd2803c48,  # mov x8, #0x1e2
    0xf2bb18c8,  # movk x8, #0xd8c6, lsl #16
    0xf2dda7a8,  # movk x8, #0xed3d, lsl #32
    0xf2f1d468,  # movk x8, #0x8ea3, lsl #48
    0xeb0a013f,  # cmp x9, x10
    0x54000182,  # b.hs #0xa4
    0xf840852b,  # ldr x11, [x9], #8
    0xb4ffffab,  # cbz x11, #0x70
    0xf942d16c,  # ldr x12, [x11, #0x5a0]
    0xb4ffff6c,  # cbz x12, #0x70
    0xf9402d8c,  # ldr x12, [x12, #0x58]
    0xeb08019f,  # cmp x12, x8
    0x54ffff01,  # b.ne #0x70
    0xf9416568,  # ldr x8, [x11, #0x2c8]
    0xb4000068,  # cbz x8, #0xa4
    0x3947d108,  # ldrb w8, [x8, #0x1f4]
    0x350001e8,  # cbnz w8, #0xdc
    0x90000008,  # adrp x8, #0
    0xf9434108,  # ldr x8, [x8, #0x680]
    0xb4000208,  # cbz x8, #0xec
    0xf9400108,  # ldr x8, [x8]
    0xb40001c8,  # cbz x8, #0xec
    0xf9406908,  # ldr x8, [x8, #0xd0]
    0xb4000188,  # cbz x8, #0xec
    0xf9403508,  # ldr x8, [x8, #0x68]
    0xb4000148,  # cbz x8, #0xec
    0xf9403108,  # ldr x8, [x8, #0x60]
    0xb4000108,  # cbz x8, #0xec
    0xb9406908,  # ldr w8, [x8, #0x68]
    0x3100091f,  # cmn w8, #2
    0x540000a1,  # b.ne #0xec
    0xa94133eb,  # ldp x11, x12, [sp, #0x10]
    0xa8c22be9,  # ldp x9, x10, [sp], #0x20
    0x2a1f03e0,  # mov w0, wzr
    0xd65f03c0,  # ret
    0xa94133eb,  # ldp x11, x12, [sp, #0x10]
    0xa8c22be9,  # ldp x9, x10, [sp], #0x20
    0x14000000,  # b #0xf4
)

HOLD_STATE = 0x300   # +0 queries, +4 HOLD_MARK, +8 the host's yes, +0xc the host's HOLD_MARK
HOLD_MARK = 0x534B4950
# Replaces the last three words above (restore, restore, tail call). x9..x12 are
# still saved on the stack here; x0 (the pad) and x1 (the Plus mask) are kept for
# the fallback tail call.
_HOLD_WORDS = (
    None,        # adrp x9, state
    0x910C0129,  # add x9, x9, #0x300
    0xB940012A,  # ldr w10, [x9]
    0x1100054A,  # add w10, w10, #1
    0xB900012A,  # str w10, [x9]
    0x52892A0A,  # mov w10, #0x4950
    0x72AA696A,  # movk w10, #0x534b, lsl #16
    0xB900052A,  # str w10, [x9, #4]
    0xB9400D2B,  # ldr w11, [x9, #0xc]
    0x6B0A017F,  # cmp w11, w10
    0x54000101,  # b.ne fallback (+0x20)
    0x9100212C,  # add x12, x9, #8
    0xB8FF818B,  # swpal wzr, w11, [x12]
    0x7100017F,  # cmp w11, #0
    0x1A9F07E0,  # cset w0, ne
    0xa94133eb,  # ldp x11, x12, [sp, #0x10]
    0xa8c22be9,  # ldp x9, x10, [sp], #0x20
    0xd65f03c0,  # ret
    0xa94133eb,  # fallback: ldp x11, x12, [sp, #0x10]
    0xa8c22be9,  # ldp x9, x10, [sp], #0x20
    0x14000000,  # b original input check
)


def _validate_choice_guard(ctx):
    ctx.site(0x15B2F58, "01808052409ddb97f503002a")
    # Getter bindings establish the field layout used by the leaf hook:
    # Global.GetFieldMessageWindowManager: d91380 => runtime+d0 => +68.
    # GetContextmenu's getter at 2087764 => manager+60.
    # IsEndContextMenu at 2483808 => context+68 != -2.
    # Standard menus: UIResident singleton+50 => internal+2d30 weak control.
    # Stock launch refuses when the control block's strong count (+c) is live.
    # Message windows use the separate field manager below and do not set it.
    ctx.site(0x2769794, "88d80090084d43f989d80090295143f9000140f9200100f9")
    ctx.site(0x276ADA0, "802a40f9f4030091")
    ctx.site(0x2766DAC, "089856f9f803042af30303aaf70302aaf40300aaf903012a680400b40831009108fddf8868030034")
    # Item-description popup uses a separate resident component. Its inventory
    # lookup compares component metadata hashes; the native closed getter reads
    # component+2c8 -> byte+1f4. Preserve exactly that busy/closed distinction.
    ctx.site(0xD90184, "082940f9131940f9f30100b4")
    ctx.site(0xD901C8, "606642f9493c80d2c918bbf2c85201d008d10f91a9a7ddf269d4f1f2e92300a988018052e1030091")
    ctx.site(0xD90214, "886641f9c80200b408d147391f010071f4179f1a")
    ctx.site(0x1370010, "f30300aa145447a9e80300f9")
    ctx.site(0x136FDDC, "680240f900811691e8030091de5d5794e00f40f9")
    ctx.site(0x294756C, "140040f989c900d0f30308aa294546f99f0200f1886201912801889a8ac900d089820191080140f9")
    ctx.site(0x2087770, "133040f9730100b4")
    ctx.site(0x2483808, "086840b91f090031e0079f1ac0035fd6")


def _apply_choice_guard(ctx):
    from nso_asm import ADRP, B, BL
    start = ctx.here()
    for index, word in enumerate(_CHOICE_WORDS[:-3]):
        if index == 2:
            word = ADRP(8, ctx.here(), ctx.state)
        elif index in (5, 41):
            word = ADRP(8, ctx.here(), 0x4279000)
        ctx.emit(word)
    for index, word in enumerate(_HOLD_WORDS):
        if index == 0:
            word = ADRP(9, ctx.here(), ctx.state)
        elif index == len(_HOLD_WORDS) - 1:
            word = B(ctx.here(), 0xC9A45C)
        ctx.emit(word)
    ctx.put(_CHOICE_SITE, [BL(_CHOICE_SITE, start)],
            "cutscene skip: wait for the player's answer before accepting Plus; skip only when the host saw Plus held for a second (hold to skip)")

# Reserve one word of this profile's frame-state page. Host fields currently
# use +0x00..+0x23c; the timing-counter bank starts at +0x1000. This word is
# private to the guest hooks and begins zero in a fresh game process.
_NATIVE_APP_BUSY = 0x248
# The outer CallEvent task owns the decision app's future. Mark after its
# successful construction and clear in its destructor, covering both ordinary
# completion and cancellation. Every app has its own bit, so teardown of one
# cannot unblock another. Constructor/destructor sites share these signatures.
# name, bit, constructor initialization, primary destructor
_NATIVE_APPS = (
    ("language", 1, 0x1199FFC, 0x11996E4),
    ("appearance", 2, 0x1345B2C, 0x134543C),
    ("name", 4, 0x12918DC, 0x12911CC),
    ("appearance confirmation", 8, 0x134A38C, 0x1349C18),
)
# Tips have two constructor overloads; both own the same native task future.
# Report, rank, mission notices and serial input use the separate engine queue.
# These tasks own only their native UI child, not the calling event script.
# name, bit, site, setting, guarded original instructions
_EXTRA_APP_HOOKS = (
    ("mission notification", 256, 0x1282F94, True, "dffe07a9882640a9"),
    ("mission notification", 256, 0x1282758, False, "ffc300d1f30b00f9"),
    ("report", 64, 0x105D410, True, "bffe07a9884240f9"),
    ("report", 64, 0x105CB64, False, "ffc300d1f30b00f9"),
    ("rank", 128, 0x13E6498, True, "dffe07a9a84240f9"),
    ("rank", 128, 0x13E5CCC, False, "ffc300d1f30b00f9"),
    ("tip", 16, 0x13A8F10, True, "fffe07a9880240f9"),
    ("tip", 16, 0x13A93C8, True, "1fff07a9880240f9"),
    ("tip", 16, 0x13A846C, False, "ffc300d1f30b00f9"),
    ("serial input", 32, 0x139B200, True, "bffe07a9884240f9"),
    ("serial input", 32, 0x139AAC8, False, "ffc300d1f30b00f9"),
)
_APP_SET = {1: 0x32000231, 2: 0x321f0231, 4: 0x321e0231, 8: 0x321d0231,
            16: 0x321c0231, 32: 0x321b0231, 64: 0x321a0231, 128: 0x32190231, 256: 0x32180231}
_APP_CLEAR = {1: 0x121f7a31, 2: 0x121e7a31, 4: 0x121d7a31, 8: 0x121c7a31,
              16: 0x121b7a31, 32: 0x121a7a31, 64: 0x12197a31, 128: 0x12187a31, 256: 0x12177a31}


def _app_hooks():
    for name, bit, constructor, destructor in _NATIVE_APPS:
        yield name, bit, constructor, True, "bffe07a9884240f9"
        yield name, bit, destructor, False, "ffc300d1f30b00f9"
    yield from _EXTRA_APP_HOOKS


def _validate_native_apps(ctx):
    for _name, _bit, site, _setting, original in _app_hooks():
        ctx.site(site, original)


def _apply_native_apps(ctx):
    from nso_asm import ADRP, B
    for name, bit, offset, setting, original in _app_hooks():
        start = ctx.here()
        # The constructor hook is inside a live function. Preserve all
        # scratch registers used by this stub as well as its stack/flags.
        ctx.emit(0xa9be43ef)  # stp x15,x16,[sp,#-0x20]!
        ctx.emit(0xf9000bf1)  # str x17,[sp,#0x10]
        ctx.emit(ADRP(16, ctx.here(), ctx.state))
        words = (
            0x91092210,  # add x16,x16,#0x248
            0x885ffe11,  # ldaxr w17,[x16]
            (_APP_SET if setting else _APP_CLEAR)[bit],
            0x880ffe11,  # stlxr w15,w17,[x16]
            0x35ffffaf,  # cbnz w15, retry
            0xf9400bf1,  # ldr x17,[sp,#0x10]
            0xa8c243ef,  # ldp x15,x16,[sp],#0x20
            int.from_bytes(bytes.fromhex(original)[:4], "little"),  # displaced STP / SUB SP
        )
        for word in words:
            ctx.emit(word)
        ctx.emit(B(ctx.here(), offset + 4))
        ctx.put(offset, [B(offset, start)],
                "cutscene skip: " + ("suspend" if setting else "resume") +
                " event skip across the " + name + " decision task")
