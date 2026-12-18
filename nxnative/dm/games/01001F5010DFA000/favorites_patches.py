"""Arceus 1.1.1: use favorited throwable items in the field selector.

Called only from this profile's build-gated frame_step. The original item list
builder still decides which items can be thrown, their counts, and their order.
After it returns to ItemChangeView, compact that temporary six-byte-entry list
in place if at least one eligible carried item is favorited. With no eligible
favorites, retain the original list so a new player cannot lose all throwables.

The stock satchel/storage sort comparator (main+0x101ea04) reads the favorite
bitset from save object +0x260, block +0x1a8, indexed by the item's low 16 bits.
Only ItemChangeView's temporary vector at +0x5c0 is modified; inventory records,
quantity, favorites, Pokémon selection and other users of the builder stay put.
The caller restores its selected item by ID after rebuilding this vector.
"""
import os
from nso_asm import ADRP, B

SITE = 0x247b9e0
RETURN = SITE + 4
SIGNATURE = "e00b40f9000100b4"  # ldr x0,[sp,#0x10]; cbz x0,main+0x247ba04

# clang --target=aarch64-linux-gnu; x8..x17 are call-clobbered at this point.
# The first ADRP and final return are relocated by apply. x19..x30 and SP stay
# unchanged. The displaced LDR is the penultimate instruction.
WORDS = (
    0xb00213c8,  # adrp x8, 0x4279000
    0xf942b108,  # ldr x8, [x8, #0x560]
    0xb4000468,  # cbz x8, done
    0xf9400108,  # ldr x8, [x8]
    0xb4000428,  # cbz x8, done
    0xf9413108,  # ldr x8, [x8, #0x260]
    0xb40003e8,  # cbz x8, done
    0x9106a108,  # add x8, x8, #0x1a8
    0xf942e269,  # ldr x9, [x19, #0x5c0]
    0xf942e66a,  # ldr x10, [x19, #0x5c8]
    0xeb0a013f,  # cmp x9, x10
    0x54000342,  # b.hs done
    0xaa0903eb,  # mov x11, x9
    0xaa0903ec,  # mov x12, x9
    0x7940018d,  # ldrh w13, [x12]
    0x53057dae,  # lsr w14, w13, #5
    0xb86e590e,  # ldr w14, [x8, w14, uxtw #2]
    0x1acd25ce,  # lsr w14, w14, w13
    0x370000ae,  # tbnz w14, #0, filter
    0x9100198c,  # add x12, x12, #6
    0xeb0a019f,  # cmp x12, x10
    0x54ffff23,  # b.lo find
    0x1400000f,  # b done
    0x7940018d,  # ldrh w13, [x12]
    0x53057dae,  # lsr w14, w13, #5
    0xb86e590e,  # ldr w14, [x8, w14, uxtw #2]
    0x1acd25ce,  # lsr w14, w14, w13
    0x360000ce,  # tbz w14, #0, next
    0xb940018f,  # ldr w15, [x12]
    0x79400990,  # ldrh w16, [x12, #4]
    0xb900016f,  # str w15, [x11]
    0x79000970,  # strh w16, [x11, #4]
    0x9100196b,  # add x11, x11, #6
    0x9100198c,  # add x12, x12, #6
    0xeb0a019f,  # cmp x12, x10
    0x54fffe83,  # b.lo filter
    0xf902e66b,  # str x11, [x19, #0x5c8]
    0xf9400be0,  # ldr x0, [sp, #0x10]
    0xd65f03c0,  # ret
)


def apply(ctx):
    mode = os.environ.get("DM_PLA_FAVORITES", "1")
    if mode not in ("0", "1"):
        raise ValueError("DM_PLA_FAVORITES must be 0 or 1")
    if mode == "0":
        return
    ctx.site(SITE, SIGNATURE)
    start = ctx.here()
    for index, word in enumerate(WORDS):
        if index == 0:
            word = ADRP(8, ctx.here(), 0x4279000)
        elif index == len(WORDS) - 1:
            word = B(ctx.here(), RETURN)
        ctx.emit(word)
    ctx.put(SITE, [B(SITE, start)],
            "definitive edition: field throw selector shows eligible favorites; "
            "all eligible items when none are favorited")
