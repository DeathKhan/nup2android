"""PLA1.1.1 private departure flow, camp eligibility and confirmed field snapshot.

Only the exact PLA_DE_FieldTravel command argument authorizes the added flow.
The capability follows a freshly created MapAction through its UI request and
one initialized map model. Map+88 changes from source to cursor-selected region;
it is not used as persistent source provenance. Every close/reinit/failure clears
the capability. State+440..45f is transient and never written to a game save.

The two world-map camp-list calls keep original region/camp unlock predicates;
only a marked field-to-field departure enumerates the selected field's camps as
if already there. Ordinary maps, Village/retreat and unrelated scripted maps keep
their original origin argument and event dispatch.
"""
import os
from nso_asm import ADRP, B, BL
from direct_travel_code import HOOKS

ENV = "DM_PLA_DIRECT_TRAVEL"
EVENT_HASH = 0x4e796551d9721223
MARKER = b"PLA_DE_FieldTravel"
MARKER_HASH = 0x52cb969c3dd02e5d
STATE_OFFSET = 0x440
SITE = 0x1228eb4
SIGNATURE = "080000f9d0c80c94e82e40f9"
SITES = (
    ("marker", 0x158d05c, "ff8302d1f34300f9fd7b09a9"),
    ("created", 0x107e438, "e80314aae00315aaf1010094"),
    ("returned", 0x158d0b4, "40008052f34340f9ff830291"),
    ("request", 0x107e614, "61008052e3031f2af4030091"),
    ("opened", 0x1221324, "bf420d39fd7b45a9f44f44a9"),
    ("finished", 0x107e82c, "e803202a00010012ff430991"),
    ("departure", SITE, SIGNATURE),
    ("query", 0x124a5b4, "c148ff97c000003468e242f9"),
    ("query", 0x124ccdc, "f73eff976003003468e242f9"),
)

def apply(ctx):
    setting = os.environ.get(ENV, "1")
    if setting not in ("0", "1"):
        raise ValueError(f"{ENV} must be 0 or 1")
    if setting == "0":
        return
    for _name, address, signature in SITES:
        ctx.site(address, signature)
    query_start = None
    for name, site, _signature in SITES:
        if name == "query" and query_start is not None:
            ctx.put(site, [BL(site, query_start)], "definitive travel: private world-map camp eligibility")
            continue
        start = ctx.here()
        words, labels = HOOKS[name]
        for index, word in enumerate(words):
            offset = index * 4
            if offset == labels["state"]:
                word = ADRP(9, ctx.here(), ctx.state)
            elif offset == labels.get("back", -1):
                word = B(ctx.here(), site + 4)
            elif offset == labels.get("call", -1):
                word = B(ctx.here(), 0x121c8b8)
            ctx.emit(word)
        if name == "query":
            query_start = start
        branch = BL(site, start) if name == "query" else B(site, start)
        ctx.put(site, [branch], "definitive travel: scoped "+name)
