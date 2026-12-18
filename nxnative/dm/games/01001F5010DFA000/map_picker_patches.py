"""PLA1.1.1: align only the native map camp question and choices in open left space.

One exact map show call shifts the visible question actor root left310/up64
after the original MessageView setup, and marks its choices for the same offset.
Native width and the authored45px corner offset preserve the camp list geometry.
Question restoration follows only live MessageView arguments on completion,
generic setup, actor release or destruction; all saved pointers are identities.
State+460..467 is the choices token; +468..48f is question restoration data,
including original X/Y bits at+488/+48c. Native dimensions, spacing and Z stay.
No generic assets, travel eligibility, rows or text changes.
"""
import os
from nso_asm import ADRP, B, BL
from map_picker_code import HOOKS

ENV = "DM_PLA_MAP_PICKER_LAYOUT"
STATE_OFFSET = 0x460
STATE_SIZE = 8
QUESTION_STATE_OFFSET = 0x468
QUESTION_STATE_SIZE = 0x28
PANE_LOOKUP = 0x2b436cc
SITES = (
    ("show", 0x1238518, "00013fd6fd7b49a9f44f48a9"),
    ("reset", 0xc67f30, "f44fbea9fd7b01a9fd430091"),
    ("finished", 0x1237a04, "f80319aa48db01397fde00b9"),
    ("map_destroy", 0x1239120, "f30f1ef8fd7b01a9fd430091"),
    ("context_destroy", 0x270c524, "ff8301d1f85f02a9f65703a9"),
    ("center", 0x270b7d0, "75f240b9bf12007140200054"),
    ("setup", 0x270a9e0, "f44fbea9fd7b01a9fd430091"),
    ("actor_release", 0xc67e20, "f30f1ef8fd7b01a9fd430091"),
    ("view_destroy", 0xc6879c, "ff8301d1f85f02a9f65703a9"),
    ("small_view_destroy", 0xc68eec, "f30f1ef8fd7b01a9fd430091"),
    ("map_view_destroy", 0x10f0b68, "f30f1ef8fd7b01a9fd430091"),
)

# The setup guard reads the exact native parent frame and recognizes only its
# MessageView call site. Validate the supporting prologue/call before patching.
EXTRA_GUARDS = (
    (0x270b204, "f44fbea9fd7b01a9fd430091f303012af40300aa031005b91f041c391ffc1b3902f000b9eefdff97e00314aa"),
    (0xc482cc, "ce0b6b94600e40f9"),
    (PANE_LOOKUP, "ffc300d1f30b00f9fd7b02a9fd830091134440f90ab042f9"),
)

def apply(ctx):
    setting = os.environ.get(ENV, "1")
    if setting not in ("0", "1"):
        raise ValueError(f"{ENV} must be 0 or 1")
    if setting == "0":
        return
    for _name, address, signature in SITES:
        ctx.site(address, signature)
    for address, signature in EXTRA_GUARDS:
        ctx.site(address, signature)
    starts = {}
    cursor = ctx.here()
    for name, (words, _labels) in HOOKS.items():
        starts[name] = cursor
        cursor += 4 * len(words)
    sites = {name: address for name, address, _signature in SITES}
    for name, (words, labels) in HOOKS.items():
        start = ctx.here()
        site = sites.get(name)
        for index, word in enumerate(words):
            offset = index * 4
            if offset == labels.get("state", -1):
                word = ADRP(9, ctx.here(), ctx.state)
            elif offset == labels.get("inner", -1):
                word = ADRP(10, ctx.here(), 0x270b22c)
            elif offset == labels.get("outer", -1):
                word = ADRP(10, ctx.here(), 0xc482d0)
            elif offset == labels.get("lookup", -1):
                word = BL(ctx.here(), PANE_LOOKUP)
            elif offset == labels.get("apply", -1):
                word = BL(ctx.here(), starts["question_apply"])
            elif offset == labels.get("restore", -1):
                word = BL(ctx.here(), starts["question_restore"])
            elif offset == labels.get("back", -1):
                assert site is not None
                word = B(ctx.here(), site + 4)
            ctx.emit(word)
        if site is not None:
            branch = BL(site, start) if name == "show" else B(site, start)
            ctx.put(site, [branch], "map camp picker layout: scoped " + name)
