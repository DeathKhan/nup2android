#!/usr/bin/env python3
"""patch_player_script.py <field_player_script.blua in> <out> : the player script's frame counters (field = field + 1 / - 1 once an update, written back to the same field)
add a per-function constant instead of 1. The constant is the float 1.0000000000000002 (bits 0x3ff0000000000001): the host finds those constants in the loaded script and keeps
them at the frame step in 30 fps frames (hle_luastep.c), so the counters count 30 fps frames at any rate; the sentinel is rounded down to an exact quarter before arithmetic, so before discovery it is exactly 1.
Counters that count events are left alone (m_attackCount, m_Life, m_talkMotionControlCount)."""
import re, struct, sys
import lua53io as L

SENTINEL = struct.pack("<Q", 0x3ff0000000000001)
SKIP = {"m_attackCount", "m_Life", "m_talkMotionControlCount", "length"}   # length: a Haxe array growing
OP = lambda w: w & 63
A = lambda w: (w >> 6) & 255
B = lambda w: (w >> 23) & 511
C = lambda w: (w >> 14) & 511
GETTABLE, SETTABLE, ADD, SUB = 7, 10, 13, 14
IDIV, MUL = 19, 15

def abc(op, a, b, c):
    return op | (a << 6) | (b << 23) | (c << 14)

def expand(p, replacements):
    """Replace instructions, preserving branch targets and debug boundaries."""
    offsets = []
    code = []
    lines = []
    for pc, word in enumerate(p.code):
        offsets.append(len(code))
        words = replacements.get(pc, [word])
        code.extend(words)
        if p.lineinfo:
            lines.extend([p.lineinfo[pc]] * len(words))
    offsets.append(len(code))
    for pc, word in enumerate(p.code):
        if OP(word) in (30, 39, 40, 42):
            assert pc not in replacements
            target = pc + 1 + (word >> 14) - 131071
            delta = offsets[target] - offsets[pc] - 1
            code[offsets[pc]] = (word & 0x3fff) | ((delta + 131071) << 14)
        # Conditional skips must still skip a single instruction.
        if OP(word) in (31, 32, 33, 34, 35) or (OP(word) == 3 and C(word)):
            assert len(replacements.get(pc + 1, [0])) == 1
    p.code = code
    p.lineinfo = lines
    p.locvars = [(name, offsets[start], offsets[end]) for name, start, end in p.locvars]


hdr, root = L.read(open(sys.argv[1], "rb").read())
assert L.write(hdr, root) == open(sys.argv[1], "rb").read(), "the writer does not reproduce the file"
sites = []
for path, p in L.walk(root):
    kstr = lambda i: p.k[i][1].decode() if i < len(p.k) and p.k[i][0] in (4, 0x14) else None
    one = [i for i, (t, v) in enumerate(p.k) if t == 0x13 and struct.unpack("<q", v)[0] == 1]
    if not one: continue
    newk = None
    replacements = {}
    scratch = p.stack
    for pc, w in enumerate(p.code):
        if OP(w) != GETTABLE or C(w) < 256: continue
        name = kstr(C(w) - 256); reg = A(w); obj = B(w)
        if not name or name in SKIP: continue
        for q in range(pc + 1, min(pc + 4, len(p.code))):
            u = p.code[q]
            if OP(u) in (ADD, SUB) and A(u) == reg and B(u) == reg and C(u) >= 256 and (C(u) - 256) in one:
                # written back to the same field of the same table right after
                if any(OP(p.code[z]) == SETTABLE and A(p.code[z]) == obj and B(p.code[z]) >= 256 and kstr(B(p.code[z]) - 256) == name and C(p.code[z]) == reg for z in range(q + 1, min(q + 3, len(p.code)))):
                    if newk is None:
                        newk = len(p.k); p.k.append((3, SENTINEL)); assert newk < 256, "%s: constant %d out of RK reach" % (path, newk)
                    quarter = newk + 1
                    if len(p.k) == quarter:
                        p.k.append((3, struct.pack("<d", 0.25)))
                    assert quarter < 256 and scratch < 255
                    # Never add the identifying epsilon to a timer: equality
                    # events (rock hit, collection, return) would never fire.
                    # The host supplies exact quarter steps after discovery.
                    replacements[q] = [
                        abc(IDIV, scratch, 256 + newk, 256 + quarter),
                        abc(MUL, scratch, scratch, 256 + quarter),
                        abc(OP(u), A(u), B(u), scratch),
                    ]
                    sites.append((path, q, name, "ADD" if OP(u) == ADD else "SUB"))
                break
    if replacements:
        if b"PickEventTargetLandmarkItem" in [v for t, v in p.k if t in (4, 0x14)]:
            # BallOutLandmarkState: attack, hit, item, reaction and return are
            # one-shot frame events. A 60->30 transition can move a half-frame
            # timer past an integer forever, even with exact step constants.
            # Fire when the update crosses the threshold, once, not by equality.
            expected = {79: 274, 98: 7, 122: 7, 144: 7, 206: 316}
            assert set(replacements) == {76, 203}, path
            previous = len(p.k)
            assert previous < 256
            p.k.append((4, b"nxPreviousLandmarkFrame"))
            for pc in replacements:
                replacements[pc].insert(0, abc(SETTABLE, 0, 256 + previous, 6))
            for pc, threshold in expected.items():
                assert p.code[pc] == abc(31, 0, 6, threshold), (path, pc)
                assert OP(p.code[pc + 1]) == 30
                replacements[pc] = [
                    abc(GETTABLE, scratch, 0, 256 + previous),
                    abc(32, 0, scratch, threshold),  # previous < threshold
                    30 | ((131071 + 1) << 14),       # false: original skip jump
                    abc(33, 0, threshold, 6),        # threshold <= current
                ]
        p.stack += 1
        expand(p, replacements)
open(sys.argv[2], "wb").write(L.write(hdr, root))
for s in sites: print(*s)
print(len(sites), "counters,", len({s[0] for s in sites}), "functions")
