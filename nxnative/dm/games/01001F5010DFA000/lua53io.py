#!/usr/bin/env python3
"""Lua 5.3 bytecode (luac) read and write, for patching precompiled scripts. read(bytes) -> (header bytes, root Proto); write(header, root) -> bytes.
A Proto keeps everything as read: source, lines, params, vararg, stack, code (list of u32), k (list of (tag, value)), upvalues (list of (instack, idx)), p (children),
lineinfo, locvars (list of (name, start, end)), upnames."""
import struct

class Proto:
    # Values remain assigned by the reader or patch author. Declarations do not
    # add defaults, coerce raw constants, or change the bytecode representation.
    source: bytes | None
    line: int
    last: int
    np: int
    va: int
    stack: int
    code: list[int]
    k: list[tuple[int, bytes | int | None]]
    upvalues: list[tuple[int, int]]
    p: list["Proto"]
    lineinfo: list[int]
    locvars: list[tuple[bytes | None, int, int]]
    upnames: list[bytes | None]

class _R:
    def __init__(s, d, o): s.d, s.o = d, o
    def b(s): s.o += 1; return s.d[s.o - 1]
    def i(s): v = struct.unpack_from("<i", s.d, s.o)[0]; s.o += 4; return v
    def raw(s, n): v = s.d[s.o:s.o + n]; s.o += n; return v
    def str(s):
        n = s.b()
        if n == 0: return None
        if n == 0xff: n = struct.unpack_from("<Q", s.d, s.o)[0]; s.o += 8
        return s.raw(n - 1)

def _proto(r):
    p = Proto()
    p.source = r.str(); p.line = r.i(); p.last = r.i(); p.np = r.b(); p.va = r.b(); p.stack = r.b()
    n = r.i(); p.code = list(struct.unpack_from("<%dI" % n, r.d, r.o)); r.o += 4 * n
    p.k = []
    for _ in range(r.i()):
        t = r.b()
        if t == 0: v = None
        elif t == 1: v = r.b()
        elif t == 3 or t == 0x13: v = r.raw(8)          # float / integer: kept as raw bytes
        elif t in (4, 0x14): v = r.str()
        else: raise ValueError("constant tag %#x" % t)
        p.k.append((t, v))
    p.upvalues = [(r.b(), r.b()) for _ in range(r.i())]
    p.p = [_proto(r) for _ in range(r.i())]
    p.lineinfo = [r.i() for _ in range(r.i())]
    p.locvars = [(r.str(), r.i(), r.i()) for _ in range(r.i())]
    p.upnames = [r.str() for _ in range(r.i())]
    return p

HEADER = 4 + 1 + 1 + 6 + 5 + 8 + 8 + 1   # signature, version, format, LUAC_DATA, five sizes, LUAC_INT, LUAC_NUM, the main closure's upvalue count

def read(d):
    assert d[:4] == b"\x1bLua" and d[4] == 0x53, "not Lua 5.3 bytecode"
    r = _R(d, HEADER); root = _proto(r)
    assert r.o == len(d), "trailing bytes: %d" % (len(d) - r.o)
    return d[:HEADER], root

def _wstr(out, s):
    if s is None: out.append(b"\0"); return
    n = len(s) + 1
    out.append(bytes([n]) if n < 0xff else b"\xff" + struct.pack("<Q", n)); out.append(s)

def _wproto(out, p):
    _wstr(out, p.source); out.append(struct.pack("<iiBBB", p.line, p.last, p.np, p.va, p.stack))
    out.append(struct.pack("<i", len(p.code))); out.append(struct.pack("<%dI" % len(p.code), *p.code))
    out.append(struct.pack("<i", len(p.k)))
    for t, v in p.k:
        out.append(bytes([t]))
        if t == 1: out.append(bytes([v]))
        elif t in (3, 0x13): out.append(v)
        elif t in (4, 0x14): _wstr(out, v)
    out.append(struct.pack("<i", len(p.upvalues)))
    for a, b in p.upvalues: out.append(bytes([a, b]))
    out.append(struct.pack("<i", len(p.p)))
    for c in p.p: _wproto(out, c)
    out.append(struct.pack("<i", len(p.lineinfo)))
    if p.lineinfo: out.append(struct.pack("<%di" % len(p.lineinfo), *p.lineinfo))
    out.append(struct.pack("<i", len(p.locvars)))
    for n, a, b in p.locvars: _wstr(out, n); out.append(struct.pack("<ii", a, b))
    out.append(struct.pack("<i", len(p.upnames)))
    for n in p.upnames: _wstr(out, n)

def write(header, root):
    out = [header]; _wproto(out, root); return b"".join(out)

def walk(p, path="main"):
    yield path, p
    for i, c in enumerate(p.p): yield from walk(c, "%s/%d" % (path, i))
