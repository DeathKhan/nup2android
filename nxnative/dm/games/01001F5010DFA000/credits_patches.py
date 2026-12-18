"""Arceus 1.1.1: let Plus end the staff roll through its normal close path.

The Credits state already checks appli_staffroll.skip at main+13b352c.
That branch enters state3, calls the normal exit animation (13b587c), and
waits for it via 13b58d0 before returning completion to the owning app. Add
Plus's pressed edge to that existing condition. No task/save state is forced.
Only state2 (actively scrolling) reaches this condition; setup and closing
retain their original waits. The existing configuration condition still works.

The following final-image state has a separate wait_the_end timeout (default
300 updates). After its opening animations finish, Plus makes only the local
elapsed-count comparison pass. The persistent timer is unchanged. Its normal
image-close animation, fade and completion path still run.

Hold to skip (cutscene_patches.py HOLD_STATE): both checks count themselves at
state +0x300 and take the host's yes (+0x308, set once Plus has been held for a
second while the port shows "+ Hold to skip") instead of Plus's pressed edge, so
a tap no longer ends the credits. Without the host's acknowledgement (+0x30c) they
read Plus's pressed edge as before.
"""
import os
from nso_asm import ADRP, B, BL

SITE = 0x13B352C
HOLD_MARK = 0x534B4950   # cutscene_patches.py HOLD_MARK
# Replaces a call: x8..x11 are the caller's scratch registers.
WORDS = (
    0xa9bf7bfd,  # stp x29, x30, [sp, #-0x10]!
    0x94000000,  # bl config skip
    0x35000320,  # cbnz w0, done
    0x90000009,  # adrp x9, state
    0x910C0129,  # add x9, x9, #0x300
    0xB940012A,  # ldr w10, [x9]
    0x1100054A,  # add w10, w10, #1
    0xB900012A,  # str w10, [x9]
    0x52892A0A,  # mov w10, #0x4950
    0x72AA696A,  # movk w10, #0x534b, lsl #16
    0xB900052A,  # str w10, [x9, #4]
    0xB9400D2B,  # ldr w11, [x9, #0xc]
    0x6B0A017F,  # cmp w11, w10
    0x540000C1,  # b.ne plus
    0x91002129,  # add x9, x9, #8
    0xB8FF8120,  # swpal wzr, w0, [x9]   (the host's yes, taken back)
    0x7100001F,  # cmp w0, #0
    0x1a9f07e0,  # cset w0, ne
    0x14000009,  # b done
    0x90000008,  # plus: adrp x8, #0
    0xf9436108,  # ldr x8, [x8, #0x6c0]
    0xb40000c8,  # cbz x8, done
    0xf9400108,  # ldr x8, [x8]
    0xb4000088,  # cbz x8, done
    0xf9408d08,  # ldr x8, [x8, #0x118]
    0xf276011f,  # tst x8, #0x400
    0x1a9f07e0,  # cset w0, ne
    0xa8c17bfd,  # done: ldp x29, x30, [sp], #0x10
    0xd65f03c0,  # ret
)


FINAL_SITE = 0x13B3CE8
# Inline in the state's update: x15..x17 are saved and restored.
FINAL_WORDS = (
    0xA9BE47F0,  # stp x16, x17, [sp, #-0x20]!
    0xF9000BEF,  # str x15, [sp, #0x10]
    0xb9409e74,  # ldr w20, [x19, #0x9c]
    0x90000010,  # adrp x16, state
    0x910C0210,  # add x16, x16, #0x300
    0xB9400211,  # ldr w17, [x16]
    0x11000631,  # add w17, w17, #1
    0xB9000211,  # str w17, [x16]
    0x52892A11,  # mov w17, #0x4950
    0x72AA6971,  # movk w17, #0x534b, lsl #16
    0xB9000611,  # str w17, [x16, #4]
    0xB9400E0F,  # ldr w15, [x16, #0xc]
    0x6B1101FF,  # cmp w15, w17
    0x540000C1,  # b.ne plus
    0x91002210,  # add x16, x16, #8
    0xB8FF820F,  # swpal wzr, w15, [x16]   (the host's yes, taken back)
    0x3400016F,  # cbz w15, out
    0x12b00014,  # mov w20, #0x7fffffff
    0x14000009,  # b out
    0x90000010,  # plus: adrp x16, #0
    0xf9436210,  # ldr x16, [x16, #0x6c0]
    0xb40000d0,  # cbz x16, out
    0xf9400210,  # ldr x16, [x16]
    0xb4000090,  # cbz x16, out
    0xf9408e10,  # ldr x16, [x16, #0x118]
    0x36500050,  # tbz w16, #0xa, out
    0x12b00014,  # mov w20, #0x7fffffff
    0xF9400BEF,  # out: ldr x15, [sp, #0x10]
    0xA8C247F0,  # ldp x16, x17, [sp], #0x20
    0x14000000,  # b back
)


def apply(ctx):
    mode = os.environ.get("DM_PLA_CUTSCENE_SKIP", "1")
    if mode not in ("0", "1"):
        raise ValueError("DM_PLA_CUTSCENE_SKIP must be 0 or 1")
    if mode == "0":
        return
    ctx.site(SITE, "f8abe797f403002a")
    ctx.site(0x13B355C, "94030037e0031f2a")
    ctx.site(0x13B35CC, "604a40f968008052689204b9a9080094e1ffff17")
    ctx.site(0x13B3CE4, "287601d0749e40b9083143f908fddf08")
    ctx.site(0x13B3EA4, "9f02156b8b0300544d000014")
    ctx.site(0x13B3FE0, "604a40f94f08009428008052689a00b9caffff17")
    start = ctx.here()
    for index, word in enumerate(WORDS):
        if index == 1:
            word = BL(ctx.here(), 0xD9E50C)
        elif index == 3:
            word = ADRP(9, ctx.here(), ctx.state)
        elif index == 19:
            word = ADRP(8, ctx.here(), 0x4279000)
        ctx.emit(word)
    ctx.put(SITE, [BL(SITE, start)],
            "cutscene skip: Plus held for a second (the host's yes) closes credits using the original exit animation and task completion")
    final = ctx.here()
    for index, word in enumerate(FINAL_WORDS):
        if index == 3:
            word = ADRP(16, ctx.here(), ctx.state)
        elif index == 19:
            word = ADRP(16, ctx.here(), 0x4279000)
        elif index == len(FINAL_WORDS) - 1:
            word = B(ctx.here(), FINAL_SITE + 4)
        ctx.emit(word)
    ctx.put(FINAL_SITE, [B(FINAL_SITE, final)],
            "cutscene skip: Plus held for a second (the host's yes) ends the final credits image through its normal close and fade")
