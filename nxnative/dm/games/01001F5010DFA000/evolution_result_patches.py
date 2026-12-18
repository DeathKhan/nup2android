"""Arceus 1.1.1: confirmed evolution skip seeks to the stock result scene.

The ordinary demo drain also drains the congratulations message and model
cleanup. Evolution instead needs its stock reveal/result commands to run and
wait for input. Mark only the native evolution task's instance. The spare
values 2/3 of its authored boolean skip-permission byte distinguish ready and
already-sought evolution instances; stock assets use only 0/1. No save data is
used for this marker, and demo startup replaces it for each new instance.

The original sd9110_evolution.bseq starts its final camera at 848 and opens
result messages at 1020. Seek to 847 and play that final reveal normally so
external camera/model/effect clocks advance together. Expired commands use
stock skip callbacks, with three narrow exceptions: group 2 (the evolved model
lives through 1069); visibility changes (including hiding the original at 627);
and already-started particle lifetimes (so their normal end stops live effects).
Unstarted expired particles have empty skip callbacks and are never created.
Do not replay them normally: their renderer may not be ready for same-frame
updates. Final camera 848, material reset 904, result messages, acknowledgement,
and the original save commit remain stock.
"""
import os
from nso_asm import B, BL

START_SITE = 0x115E264
CONFIRM_SITE = 0x14588C4
RESULT_FRAME = 1020
REVEAL_FRAME = 847

MARK_WORDS = (
    0xf9437008,  # ldr x8, [x0, #0x6e0]
    0xb40000a8,  # cbz x8, #0x18
    0xf941d908,  # ldr x8, [x8, #0x3b0]
    0xb4000068,  # cbz x8, #0x18
    0x52800049,  # mov w9, #2
    0x3922a109,  # strb w9, [x8, #0x8a8]
    0x14000000,  # b #0x18
)

SEEK_WORDS = (
    0xf941da68,  # ldr x8, [x19, #0x3b0]
    0x3962a109,  # ldrb w9, [x8, #0x8a8]
    0x7100093f,  # cmp w9, #2
    0x540000a0,  # b.eq #0x20
    0x71000d3f,  # cmp w9, #3
    0x540005e0,  # b.eq #0xd0
    0x52800048,  # mov w8, #2
    0x14000000,  # b #0x1c
    0x52800069,  # mov w9, #3
    0x3922a109,  # strb w9, [x8, #0x8a8]
    0xb947ed09,  # ldr w9, [x8, #0x7ec]
    0x710d3d3f,  # cmp w9, #0x34f
    0x5400050a,  # b.ge #0xd0
    0xf940e10a,  # ldr x10, [x8, #0x1c0]
    0xb400048a,  # cbz x10, #0xc8
    0xf9400d4b,  # ldr x11, [x10, #0x18]
    0xb400040b,  # cbz x11, #0xc0
    0xf941196c,  # ldr x12, [x11, #0x230]
    0xf9411d6d,  # ldr x13, [x11, #0x238]
    0x8b0d0d8d,  # add x13, x12, x13, lsl #3
    0xeb0d019f,  # cmp x12, x13
    0x54000362,  # b.hs #0xc0
    0xf840858e,  # ldr x14, [x12], #8
    0xb4ffffae,  # cbz x14, #0x50
    0xb9407dcf,  # ldr w15, [x14, #0x7c]
    0x710d41ff,  # cmp w15, #0x350
    0x54ffff4a,  # b.ge #0x50
    0xb94069cf,  # ldr w15, [x14, #0x68]
    0x710009ff,  # cmp w15, #2
    0x54fffee0,  # b.eq #0x50
    0xf94039cf,  # ldr x15, [x14, #0x70]
    0xd2983689,  # mov x9, #0xc1b4
    0xf2b4e8e9,  # movk x9, #0xa747, lsl #16
    0xf2d8aba9,  # movk x9, #0xc55d, lsl #32
    0xf2e23569,  # movk x9, #0x11ab, lsl #48
    0xeb0901ff,  # cmp x15, x9
    0x54fffe00,  # b.eq #0x50
    0xd291eb49,  # mov x9, #0x8f5a
    0xf2bf4ec9,  # movk x9, #0xfa76, lsl #16
    0xf2df9ec9,  # movk x9, #0xfcf6, lsl #32
    0xf2fd42a9,  # movk x9, #0xea15, lsl #48
    0xeb0901ff,  # cmp x15, x9
    0x54000061,  # b.ne #0xb4
    0x394311cf,  # ldrb w15, [x14, #0xc4]
    0x35fffd0f,  # cbnz w15, #0x50
    0x5280002f,  # mov w15, #1
    0x390321cf,  # strb w15, [x14, #0xc8]
    0x17ffffe5,  # b #0x50
    0xf940014a,  # ldr x10, [x10]
    0x17ffffdd,  # b #0x38
    0x528069e9,  # mov w9, #0x34f
    0xb907ed09,  # str w9, [x8, #0x7ec]
    0x14000000,  # b #0xd0
)


def apply(ctx):
    mode = os.environ.get("DM_PLA_CUTSCENE_SKIP", "1")
    if mode not in ("0", "1"):
        raise ValueError("DM_PLA_CUTSCENE_SKIP must be 0 or 1")
    if mode == "0":
        return
    # All original-byte checks precede emission/writes.
    ctx.site(0x115E260, "e00313aa41c70c9428008052")
    ctx.site(0x14134BC, "881240b9686a00b9880240f9683a00f9")
    # Base skip callbacks are empty; the particle normal end stops its objects.
    ctx.site(0x141365C, "7f7e15a97f7e16a97f7e1da97f7e1ea9")
    ctx.site(0x1438BEC, "f30f1ef8fd7b01a9fd430091130040f968c25239a8000035605e42f94e605d942800805268c21239fd7b41a9f30742f8")
    ctx.site(CONFIRM_SITE, "48008052682a04b968da41f92900805209a11f39")
    mark = ctx.here()
    for index, word in enumerate(MARK_WORDS):
        if index == len(MARK_WORDS) - 1:
            word = B(ctx.here(), 0x148FF68)
        ctx.emit(word)
    seek = ctx.here()
    for index, word in enumerate(SEEK_WORDS):
        if index == 7:
            word = B(ctx.here(), CONFIRM_SITE + 4)
        elif index == len(SEEK_WORDS) - 1:
            word = B(ctx.here(), 0x1458878)
        ctx.emit(word)
    ctx.put(START_SITE, [BL(START_SITE, mark)],
            "evolution skip: mark only the native evolution demo instance")
    ctx.put(CONFIRM_SITE, [B(CONFIRM_SITE, seek)],
            "evolution skip: retain the stock evolved-form result and acknowledgement")
