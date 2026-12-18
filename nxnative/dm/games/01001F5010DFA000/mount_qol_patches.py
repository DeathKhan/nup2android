"""Guarded PLA 1.1.1 mount memory and sprint control hints.

Remember only successful Wyrdeer/Ursaluna mounts. On a successful Sneasler or
Braviary dismount, verify that the remembered ride is still unlocked, then
restore the HUD's land selection without mounting or changing the water choice.
State+26c is preferred ride ID+1; +270 is a short-lived pending restore.
RideManager IDs: 0 Wyrdeer, 1 Sneasler, 2 Basculegion, 3 Braviary, 4 Ursaluna.
InputHandler swaps the last two; do not use its context IDs for mount memory.

"""
from nso_asm import ADRP, B, BL
from mount_qol_code import (
    REMEMBER_WORDS, REMEMBER_LABELS, DISMOUNT_WORDS, DISMOUNT_LABELS,
    RESTORE_WORDS, RESTORE_LABELS,
    HINT_TICK_WORDS, HINT_TICK_LABELS, HINT_FOOT_WORDS, HINT_FOOT_LABELS,
)

SITES = (
    (0x25bdc80, "a88600b928008052a8020239"),
    (0x25bfa2c, "9f020239c8e500d0084943f9"),
    (0x25bfae8, "091500f9e00314aa78a7b697"),
    (0x1363ed4, "bfe9ff9794da42f9880a4939"),
    (0x135dca4, "3f10007122470054f503012a"),
)

def preflight(ctx):
    for site, signature in SITES:
        ctx.site(site, signature)

def apply(ctx):
    preflight(ctx)
    hooks = (
        (SITES[0][0], REMEMBER_WORDS, REMEMBER_LABELS, "remember successful ground mount"),
        (SITES[1][0], DISMOUNT_WORDS, DISMOUNT_LABELS, "check remembered mount unlock after climb/flight"),
        (SITES[2][0], RESTORE_WORDS, RESTORE_LABELS, "restore preferred ground mount in HUD"),
        (SITES[3][0], HINT_TICK_WORDS, HINT_TICK_LABELS, "refresh only mounted Dash glyphs for sprint binding"),
        (SITES[4][0], HINT_FOOT_WORDS, HINT_FOOT_LABELS, "use configured glyph for the on-foot Dash guide"),
    )
    for site, words, labels, note in hooks:
        start=ctx.here()
        for index, word in enumerate(words):
            offset=index*4
            if offset in [labels[k] for k in ('state','state2') if k in labels]:
                word=ADRP(9,ctx.here(),ctx.state)
            elif offset == labels.get('open',-1):
                word=BL(ctx.here(),0x25b8a84)
            elif offset == labels.get('tick',-1):
                word=BL(ctx.here(),0x135e5d0)
            elif offset == labels.get('refresh',-1):
                word=BL(ctx.here(),0x135c9cc)
            elif offset == labels['back']:
                word=B(ctx.here(),site+4)
            ctx.emit(word)
        branch = BL(site,start) if site == SITES[3][0] else B(site,start)
        ctx.put(site,[branch],"definitive controls: "+note)
