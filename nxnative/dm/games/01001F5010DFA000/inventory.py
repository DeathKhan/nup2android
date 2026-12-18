#!/usr/bin/env python3
"""inventory.py <main image> <patches.py> <out.tsv> : every per-update timing pattern in main's code, one row a site.
  C1 int field += 1 in place      C2 int field -= 1 in place      C3 int field += 2..4 in place
  C4 float field += / -= a constant (fmov immediate or a materialised constant) in place
  C5 float field += another float field of the same object within 0x40 (rate += step)
  C6 a time constant materialised in code: 1/30, 1/60, 1/15, 30.0, 60.0 (float bits by mov/movk or fmov; ldr from a literal), with whether patches.py patches it
Columns: site, class, detail, function start (nearest preceding stp x29,x30 / sub sp), patched (the site or its next word is a patches.py site)"""
import re, struct, sys
import numpy as np
img = open(sys.argv[1], "rb").read(); TE = 0x32a5690
W = np.frombuffer(img[:TE // 4 * 4], dtype="<u4").astype(np.int64)
src = open(sys.argv[2]).read()
patched = set(int(x, 16) for x in re.findall(r"0x[0-9a-f]{5,7}", src))
N = len(W)

def ldr32(w):   # ldr wT,[xN,#imm] -> (t, n, off)
    return (w & 31, (w >> 5) & 31, ((w >> 10) & 0xfff) * 4) if (w & 0xffc00000) == 0xb9400000 else None
def str32(w):
    return (w & 31, (w >> 5) & 31, ((w >> 10) & 0xfff) * 4) if (w & 0xffc00000) == 0xb9000000 else None
def ldrs(w):
    return (w & 31, (w >> 5) & 31, ((w >> 10) & 0xfff) * 4) if (w & 0xffc00000) == 0xbd400000 else None
def strs(w):
    return (w & 31, (w >> 5) & 31, ((w >> 10) & 0xfff) * 4) if (w & 0xffc00000) == 0xbd000000 else None

# function starts: stp x29,x30,[sp,#-k]! or sub sp,sp,#k
fs = np.where(((W & 0xffc07fff) == 0xa9807bfd) | ((W & 0xff8003ff) == 0xd10003ff))[0]
def func(i):
    k = np.searchsorted(fs, i, side="right") - 1
    return int(fs[k]) * 4 if k >= 0 else 0

rows = []
def add(i, cls, detail):
    a = i * 4
    rows.append((a, cls, detail, func(i), "yes" if (a in patched or a + 4 in patched or a - 4 in patched) else ""))

TIME = {0x3d088889: "1/30", 0x3c888889: "1/60", 0x3d888889: "1/15", 0x41f00000: "30.0", 0x42700000: "60.0",
        0xbd088889: "-1/30", 0xbc888889: "-1/60", 0xbd888889: "-1/15"}
FMOV_IMM = {0x1e27d000 >> 13: None}

# C1-C3: add/sub wD,wS,#k with a load of wS from [xB,#o] before and a store of wD to the same place after (within 4 instructions, no branch between)
addi = np.where(((W & 0xffc00000) == 0x11000000) | ((W & 0xffc00000) == 0x51000000) | ((W & 0xffc00000) == 0x71000000) | ((W & 0xffc00000) == 0x31000000))[0]
for i in addi.tolist():
    w = int(W[i]); k = (w >> 10) & 0xfff; d, s = w & 31, (w >> 5) & 31
    if (w >> 22) & 1 or k == 0 or k > 4 or d == 31 or s == 31: continue
    sub = (w >> 24) in (0x51, 0x71); flags = (w >> 24) in (0x31, 0x71)
    if sub and k != 1: continue
    ld = None
    for j in range(i - 1, max(i - 5, 0), -1):
        l = ldr32(int(W[j]))
        if l and l[0] == s: ld = l; break
        x = int(W[j])
        if (x & 31) == s or (x & 0xfc000000) in (0x94000000, 0x14000000) or (x & 0xfffffc1f) in (0xd63f0000, 0xd65f0000): break
    if not ld or ld[1] in (31, 29): continue
    for j in range(i + 1, min(i + 5, N)):
        st = str32(int(W[j]))
        if st and st[0] == d and st[1:] == ld[1:]:
            add(i, "C2" if sub else ("C1" if k == 1 else "C3"), "%s%s #%d at +%#x" % ("sub" if sub else "add", "s" if flags else "", k, ld[2])); break
        x = int(W[j])
        if (x & 0xfc000000) in (0x94000000, 0x14000000) or (x & 0xfffffc1f) in (0xd63f0000, 0xd65f0000): break

# fmov sK,#imm values
def fmov_imm(w):
    if (w & 0xffe01fe0) != 0x1e201000: return None
    imm8 = (w >> 13) & 0xff
    sign = imm8 >> 7; exp = (imm8 >> 4) & 7; frac = imm8 & 15
    e = (exp ^ 4) - 3 if True else 0
    v = (1 + frac / 16) * 2.0 ** (((~exp & 4) << 0 and 0) or 0)
    # standard VFPExpandImm
    b = (imm8 >> 6) & 1
    E = ((1 - b) << 7) | ((b * 0x1f) << 2) | ((imm8 >> 4) & 3)
    bits = (sign << 31) | (E << 23) | ((imm8 & 15) << 19)
    return w & 31, struct.unpack("<f", struct.pack("<I", bits))[0]

# C4 / C5: ldr sA,[xB,#o]; ... fadd/fsub sD,sA,sX ; str sD,[xB,#o]
fad = np.where(((W & 0xffe0fc00) == 0x1e202800) | ((W & 0xffe0fc00) == 0x1e203800))[0]
for i in fad.tolist():
    w = int(W[i]); d, n, m = w & 31, (w >> 5) & 31, (w >> 16) & 31; sub = (w & 0xfc00) == 0x3800
    st = None
    for j in range(i + 1, min(i + 5, N)):
        s2 = strs(int(W[j]))
        if s2 and s2[0] == d: st = s2; break
    if not st or st[1] in (31, 29): continue
    loads = {}
    for j in range(i - 1, max(i - 9, 0), -1):
        l = ldrs(int(W[j]))
        if l and l[0] not in loads: loads[l[0]] = (l[1], l[2], j)
        fm = fmov_imm(int(W[j]))
        if fm and fm[0] not in loads: loads[fm[0]] = ("imm", fm[1], j)
        x = int(W[j])
        if (x & 0xfc000000) in (0x94000000, 0x14000000): break
    a_, b_ = loads.get(n), loads.get(m)
    for acc, oth in ((a_, b_), (b_, a_)):
        if acc and acc[0] == st[1] and acc[1] == st[2]:
            if oth and oth[0] == "imm": add(i, "C4", "%s %g at +%#x" % ("-" if sub else "+", oth[1], st[2]))
            elif oth and oth[0] == st[1] and abs(oth[1] - st[2]) <= 0x40: add(i, "C5", "+%#x %s= +%#x" % (st[2], "-" if sub else "+", oth[1]))
            break

# C6: time constants by mov/movk (wD) pairs and by literal loads
movz = np.where((W & 0xffe00000) == 0x52800000)[0]
for i in movz.tolist():
    w = int(W[i]); d = w & 31; lo = (w >> 5) & 0xffff
    for j in range(i + 1, min(i + 4, N)):
        x = int(W[j])
        if (x & 0xffe0001f) == (0x72a00000 | d):
            v = lo | (((x >> 5) & 0xffff) << 16)
            if v in TIME: add(i, "C6", TIME[v] + " (mov/movk)")
            break
movh = np.where((W & 0xffe00000) == 0x52a00000)[0]   # mov wD,#hi<<16 (low half 0)
for i in movh.tolist():
    v = ((int(W[i]) >> 5) & 0xffff) << 16
    if v in TIME: add(i, "C6", TIME[v] + " (mov)")
lit = np.where((W & 0xff000000) == 0x1c000000)[0]   # ldr sT,=literal
for i in lit.tolist():
    off = ((int(W[i]) >> 5) & 0x7ffff) << 2
    if off & (1 << 20): off -= 1 << 21
    a = i * 4 + off
    if 0 <= a < len(img) - 4:
        v = struct.unpack_from("<I", img, a)[0]
        if v in TIME: add(i, "C6", TIME[v] + " (literal)")
for i in np.where((W & 0xffe01fe0) == 0x1e201000)[0].tolist():
    fm = fmov_imm(int(W[i]))
    if fm and fm[1] in (30.0, 60.0, -30.0): add(i, "C6", "%g (fmov)" % fm[1])

rows.sort()
with open(sys.argv[3], "w") as f:
    f.write("# site\tclass\tdetail\tfunction\tpatched (inventory.py)\n")
    for r in rows: f.write("%#x\t%s\t%s\t%#x\t%s\n" % r)
from collections import Counter
c = Counter(r[1] for r in rows); p = Counter(r[1] for r in rows if r[4])
for k in sorted(c): print(k, c[k], "patched", p[k], "functions", len({r[3] for r in rows if r[1] == k}))
