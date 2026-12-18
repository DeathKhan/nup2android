#!/usr/bin/env python3
"""invreport.py <timing_inventory.tsv> <log>... : the slots the inventory audit saw running every update (the "[fcount] present N: ... started/stopped" lines), with the
present windows each ran in, grouped by function; one line a slot: slot, site, class, detail, windows"""
import re, sys
from collections import defaultdict
inv = [l.rstrip("\n").split("\t") for l in open(sys.argv[1]) if l[0] != "#"]
runs = defaultdict(list); live = {}
for fn in sys.argv[2:]:
    live = {}; last = 0
    for l in open(fn):
        m = re.search(r"present (\d+): \d+ counters run every update; started \(\d+\): ([-\d ]+); stopped \(\d+\): ([-\d ]+)", l)
        if not m: continue
        p = int(m.group(1)); last = p
        for s in m.group(2).split():
            if s != "-": live[int(s)] = p - 300
        for s in m.group(3).split():
            if s != "-" and int(s) in live: runs[int(s)].append((live.pop(int(s)), p - 300))
    for s, a in live.items(): runs[s].append((a, last))
byfn = defaultdict(list)
for s in sorted(runs):
    r = inv[s]; fnm = re.search(r"fn (0x[0-9a-f]+)", r[2]); byfn[fnm.group(1) if fnm else "?"].append(s)
for f in sorted(byfn, key=lambda f: min(byfn[f])):
    for s in byfn[f]:
        r = inv[s]; print("%5d %s %-3s %-40s %s" % (s, r[0], r[1], re.sub(r" fn 0x[0-9a-f]+", "", r[2])[:40], " ".join("%d-%d" % w for w in runs[s])), "fn", f)
print(len(runs), "slots ran every update in some window,", len(byfn), "functions")
