"""Exclusive retry loops with an ordinary store inside, as one LSE atomic (patch_nso.py, every module, every target).

An exclusive load opens a reservation that the exclusive store needs; what else may run between them is implementation defined. The Switch's Cortex-A57 keeps the
reservation over an ordinary store that misses the reserved address; the Odin 3's cores (Snapdragon 8 Elite) drop it when the store hits the same reservation granule, so
the exclusive store fails every round until timing lets one through. Pokemon Legends: Arceus 1.1.1 main+0x1e916b8 (ldaxr x9, [x8]; str x9, [sp, #0xa0];
stlxr w9, xzr, [x8]; cbnz w9 back, x8 = sp + 0xc8) held the save load's black screen for 3 to 6 minutes, 94 % of the main thread on that cbnz (2026-11-21).

A loop is taken when it is straight-line code: an exclusive load at L (optionally after head instructions H that reload its address from the stack), the body M, the
exclusive store S, and cbz / cbnz on S's status back to H or L. M may branch out only with the b.ne of a compare-and-swap. The ordinary stores in M must be stack
stores (sp or x29 based): they run after the atomic instead of before its store, which only the thread itself can see. A compiler stores to such a slot only as a spill,
so the slot is not the reserved word. The loop is replaced in place, the same number of words, by:
  exchange      S stores a register M does not write (or zr)             swpal  Rm, Rt, [Rn]; M; mov Ws, wzr; nop
  fetch-and-op  M's one write to S's register is add / orr / eor of Rt   ldaddal / ldsetal / ldeoral Ra, Rt, [Rn]; M; mov Ws, wzr; nop
                and a register M does not write
  compare-and-swap  M = ...; cmp Rt, Re; b.ne out; ...                   mov Rt, Re; casal Rt, Rm, [Rn]; M; mov Ws, wzr
                (Rt the base, Rm or Re: Ws stands in when it is dead at both exits: mov Ws, Re; casal Ws, Rm, [Rn]; mov Rt, Ws; M)
Every register then holds what the loop left after its successful round (the exchange's status 0 included), memory gets the same writes, and the ordering is
acquire and release, which patch_nso.py gives every exclusive access anyway (exclusive_order_sites). Anything else is left as it is and reported."""
import struct
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from capstone.arm64 import ARM64_OP_REG, ARM64_OP_MEM, ARM64_OP_IMM

MD = Cs(CS_ARCH_ARM64, CS_MODE_ARM); MD.detail = True

def is_ld(w): return (w & 0x3FFF7C00) == 0x085F7C00          # ldxr / ldaxr, b / h / w / x (Rs, Rt2 all ones)
def is_st(w): return (w & 0x3FE07C00) == 0x08007C00          # stxr / stlxr, b / h / w / x (Rt2 all ones)
NOP = 0xD503201F
CMP = ('cmp',)
COND_B = ('b.eq', 'b.ne', 'b.lt', 'b.le', 'b.gt', 'b.ge', 'b.hi', 'b.hs', 'b.lo', 'b.ls', 'b.mi', 'b.pl', 'b.vs', 'b.vc', 'cbz', 'cbnz', 'tbz', 'tbnz')

def _num(reg_name):
    if reg_name in ('wzr', 'xzr'): return 31
    if reg_name in ('sp', 'wsp'): return None
    return int(reg_name[1:])
def _x(name):   # one name per architectural register
    if name in ('wzr', 'xzr'): return 'zr'
    if name in ('wsp',): return 'sp'
    if name[0] == 'w' and name[1:].isdigit(): return 'x' + name[1:]
    return name

READ_ONLY = ('cmp', 'cmn', 'tst', 'ccmp', 'ccmn', 'fcmp', 'fcmpe', 'cbz', 'cbnz', 'tbz', 'tbnz', 'br', 'blr', 'ret', 'b', 'bl', 'prfm', 'dc', 'ic', 'nop',
             'dmb', 'dsb', 'isb', 'clrex', 'yield', 'hint', 'msr')
READ_DEST = ('movk', 'bfi', 'bfxil', 'bfm', 'ins', 'mla', 'mls', 'fmla', 'fmls', 'mov.')
def _rw(i):
    """(registers read, registers written), x names, from the operands: the first operand is the destination except for compares, branches and stores
    (Capstone 5's regs_access reports cmp w10, w9 as writing x10)"""
    regs, mems = [], []
    for o in i.operands:
        if o.type == ARM64_OP_REG: regs.append(_x(i.reg_name(o.reg)))
        elif o.type == ARM64_OP_MEM:
            if o.mem.base: mems.append(_x(i.reg_name(o.mem.base)))
            if o.mem.index: mems.append(_x(i.reg_name(o.mem.index)))
    m = i.mnemonic
    wb = i.op_str.endswith('!') or (mems and i.operands[-1].type == ARM64_OP_IMM and any(o.type == ARM64_OP_MEM for o in i.operands))
    if m.startswith('b.') or m in READ_ONLY: r, w = set(regs) | set(mems), set()
    elif m.startswith(('stxr', 'stlxr', 'stxp', 'stlxp')): r, w = set(regs[1:]) | set(mems), {regs[0]}
    elif m.startswith('st'): r, w = set(regs) | set(mems), set()
    elif m.startswith('ld') and mems:
        nw = 2 if m.startswith(('ldp', 'ldnp', 'ldaxp', 'ldxp')) else 1
        r, w = set(regs[nw:]) | set(mems), set(regs[:nw])
    elif regs:
        r, w = set(regs[1:]) | set(mems), {regs[0]}
        if m in READ_DEST: r |= {regs[0]}
    else: r, w = set(mems), set()
    if wb: w |= {mems[0]}
    w.discard('zr'); r.discard('zr')
    return r, w

def _target(i):
    return i.operands[-1].imm if i.operands and i.operands[-1].type == ARM64_OP_IMM else None

def mov(rd, rm, x):  return (0xAA0003E0 if x else 0x2A0003E0) | rm << 16 | rd
def swpal(rs, rt, rn, size): return (0x38E08000 | size << 30) | rs << 16 | rn << 5 | rt
def ldopal(op, rs, rt, rn, size): return (0x38E00000 | size << 30 | {'add': 0, 'eor': 2, 'orr': 3}[op] << 12) | rs << 16 | rn << 5 | rt
def casal(rs, rt, rn, size): return (0x08E0FC00 | size << 30) | rs << 16 | rn << 5 | rt

def dead(img, start, reg, limit=200):
    """reg (x name) is written before any read on every path from start (direct branches followed; a call or a return ends x9..x17), else False"""
    seen, todo, steps = set(), [start], 0
    while todo:
        pc = todo.pop()
        while True:
            if pc in seen: break
            seen.add(pc); steps += 1
            if steps > limit or pc < 0 or pc + 4 > len(img): return False
            ins = list(MD.disasm(img[pc:pc + 4], pc))
            if not ins: return False
            i = ins[0]; r, w = _rw(i)
            if reg in r: return False
            m = i.mnemonic
            if m in ('bl', 'blr', 'ret'):
                if reg in {f'x{k}' for k in range(9, 18)}: break
                return False
            if reg in w and m not in COND_B: break
            if m == 'b': pc = _target(i); continue
            if m in ('br', 'braa', 'brab', 'retaa', 'retab', 'eret'): return False
            if m in COND_B: todo.append(_target(i))
            pc += 4
    return True

def _stack_store(i):
    mem = [o for o in i.operands if o.type == ARM64_OP_MEM]
    return bool(mem) and i.reg_name(mem[0].mem.base) in ('sp', 'x29') and mem[0].mem.index == 0

def _store_like(i):
    m = i.mnemonic
    return (m.startswith('st') and not m.startswith(('stxr', 'stlxr', 'stxp', 'stlxp'))) or m in ('dc', 'ic')

def moved(x, pc):
    """The word of instruction x placed at pc: conditional branches keep their target; other PC-relative forms are refused (None)"""
    w = int.from_bytes(x.bytes, 'little')
    if pc == x.address: return w
    m = x.mnemonic
    if m.startswith('b.') or m in ('cbz', 'cbnz'):
        d = (_target(x) - pc) // 4
        if not -(1 << 18) <= d < (1 << 18): return None
        return (w & ~(0x7FFFF << 5)) | (d & 0x7FFFF) << 5
    if m in ('tbz', 'tbnz'):
        d = (_target(x) - pc) // 4
        if not -(1 << 13) <= d < (1 << 13): return None
        return (w & ~(0x3FFF << 5)) | (d & 0x3FFF) << 5
    if m in ('adr', 'adrp', 'b', 'bl') or (m.startswith('ld') and '#0x' in x.op_str and '[' not in x.op_str): return None
    return w

def examine(img, L, S, C, H):
    """(new words for [H, C], how) for one loop, or (None, why)"""
    ins = list(MD.disasm(bytes(img[H:C + 4]), H))
    if len(ins) != (C + 4 - H) // 4: return None, 'does not decode'
    pre, ld, body, st, br = ins[:(L - H) // 4], ins[(L - H) // 4], ins[(L - H) // 4 + 1:(S - H) // 4], ins[(S - H) // 4], ins[-1]
    stores = [x for x in body if _store_like(x)]
    if not stores: return None, None
    if any(r in x.op_str.replace(',', ' ').replace('[', ' ').replace(']', ' ').split() for x in ins for r in ('x18', 'w18')): return None, 'uses x18 (the rewriter copies such a window)'
    for x in body:
        if x.mnemonic in ('b', 'br', 'blr', 'bl', 'ret', 'svc', 'mrs', 'msr', 'clrex') or is_ld(int.from_bytes(x.bytes, 'little')): return None, f'{x.mnemonic} inside'
    for x in stores:
        if not _stack_store(x): return None, f'{x.mnemonic} {x.op_str}: not a stack store'
        if x.mnemonic.startswith('st') and x.op_str.endswith('!') or ']' in x.op_str and not x.op_str.rstrip().endswith(']'): return None, f'{x.mnemonic} {x.op_str}: writes back its base'
    size = int.from_bytes(ld.bytes, 'little') >> 30; X = size == 3
    rt, rn = ld.reg_name(ld.operands[0].reg), ld.reg_name(ld.operands[1].mem.base)
    ws, rm, rn2 = st.reg_name(st.operands[0].reg), st.reg_name(st.operands[1].reg), st.reg_name(st.operands[2].mem.base)
    if int.from_bytes(st.bytes, 'little') >> 30 != size: return None, 'load and store sizes differ'
    if _target(br) not in (H, L) or br.reg_name(br.operands[0].reg) != ws or br.mnemonic != 'cbnz': return None, 'not a retry on the store status'
    written = set().union(*(_rw(x)[1] for x in body)) if body else set()
    reads_pre = set().union(*(_rw(x)[0] for x in pre)) if pre else set()
    # the head: loads of the address from stack slots only, the same load again in the body when the body overwrites the base
    for x in pre:
        if not (x.mnemonic == 'ldr' and _stack_store(x) and x.op_str.endswith(']')): return None, f'head {x.mnemonic} {x.op_str}'
    if reads_pre & (written | {_x(rt), _x(ws)}): return None, 'the head reads what the loop writes'
    if rn2 != rn: return None, 'store and load use different bases'
    base_ok = _x(rn) not in written and _x(rt) != _x(rn)
    if not base_ok:   # TotK: ldr x10, [sp, #8]; ldaxr w10, [x10]; ...; ldr x10, [sp, #8]; stlxr
        hl = [x for x in pre if _rw(x)[1] == {_x(rn)}]
        bl_ = [x for x in body if _x(rn) in _rw(x)[1]]
        if not (len(hl) == 1 and len(bl_) == 1 and hl[0].bytes == bl_[0].bytes and body[-1].bytes == hl[0].bytes): return None, 'the base changes inside'
        off = hl[0].operands[1].mem.disp
        for x in stores:
            d = x.operands[-1].mem.disp; n = 16 if x.mnemonic.startswith('stp') else 8
            if not (d + n <= off or off + 8 <= d): return None, 'a store may overwrite the address slot'
    Rt, Rn, Ws, Rm = _num(rt), _num(rn), _num(ws), _num(rm)
    zero_ws = mov(Ws, 31, False)
    # exchange
    if _x(rm) not in written and _x(rm) != _x(rt) and not any(x.mnemonic in COND_B for x in body):
        if not base_ok: return None, 'exchange with a reloaded base'
        return [swpal(Rm, Rt, Rn, size)] + [int.from_bytes(x.bytes, 'little') for x in body] + [zero_ws, NOP], 'exchange → swpal'
    # fetch-and-op
    wr = [x for x in body if _x(rm) in _rw(x)[1]]
    if len(wr) == 1 and wr[0].mnemonic in ('add', 'orr', 'eor') and len(wr[0].operands) == 3 and all(o.type == ARM64_OP_REG for o in wr[0].operands) \
            and not any(x.mnemonic in COND_B for x in body) and base_ok:
        a, b = (wr[0].reg_name(o.reg) for o in wr[0].operands[1:])
        if wr[0].op_str.count(',') == 2 and {_x(a), _x(b)} >= {_x(rt)} and _x(a) != _x(b):
            ra = b if _x(a) == _x(rt) else a
            if _x(ra) not in written and (ra[0] == 'x') == X and _num(ra) is not None and int.from_bytes(wr[0].bytes, 'little') & 0xFC00 == 0:   # no shift
                return [ldopal(wr[0].mnemonic, _num(ra), Rt, Rn, size)] + [int.from_bytes(x.bytes, 'little') for x in body] + [zero_ws, NOP], f'fetch-and-{wr[0].mnemonic} → ld{ {"add": "add", "orr": "set", "eor": "eor"}[wr[0].mnemonic] }al'
    # compare-and-swap
    cbs = [k for k, x in enumerate(body) if x.mnemonic in COND_B]
    ci = cbs[0] - 1 if cbs else -1
    while ci >= 0 and body[ci].mnemonic.startswith('st') and body[ci] in stores: ci -= 1   # stores between the compare and its branch leave the flags
    if len(cbs) == 1 and body[cbs[0]].mnemonic == 'b.ne' and ci >= 0 and body[ci].mnemonic == 'cmp' and _x(rm) not in written:
        out = _target(body[cbs[0]])
        if H <= out <= C: return None, 'the compare branches inside the loop'
        c = body[ci]
        if not all(o.type == ARM64_OP_REG for o in c.operands) or len(c.operands) != 2: return None, 'compare with an immediate'
        p, q = (_x(c.reg_name(o.reg)) for o in c.operands)
        if _x(rt) not in (p, q) or p == q: return None, 'the compare does not read the loaded value'
        re_ = q if p == _x(rt) else p
        if any(re_ in _rw(x)[1] for x in body[:ci]): return None, 'the expected value changes before the compare'
        Re = int(re_[1:]) if re_ != 'zr' else 31
        prew = [int.from_bytes(x.bytes, 'little') for x in pre]
        def body_at(pc):
            ws_ = [moved(x, pc + 4 * k) for k, x in enumerate(body)]
            return None if None in ws_ else ws_
        if _x(rt) not in (_x(rn), _x(rm)) and re_ != _x(rt) and base_ok:
            bw = body_at(L + 8)
            if bw is None: return None, 'compare-and-swap: a PC-relative instruction would move'
            return prew + [mov(Rt, Re, X), casal(Rt, Rm, Rn, size)] + bw + [zero_ws], 'compare-and-swap → casal'
        # Ws stands in for Rt: dead after the success exit and at the compare's exit
        if _x(ws) in (_x(rn), _x(rm), re_): return None, 'compare-and-swap: no free register'
        if not (dead(img, C + 4, _x(ws)) and dead(img, out, _x(ws))): return None, f'compare-and-swap: {ws} live at an exit'
        # the base is reloaded by the body's last instruction (or never overwritten): the swap goes before the body
        bw = body_at(L + 12)
        if bw is None: return None, 'compare-and-swap: a PC-relative instruction would move'
        return prew + [mov(Ws, Re, X), casal(Ws, Rm, Rn, size), mov(Rt, Ws, X)] + bw, f'compare-and-swap → casal ({ws} for {rt}, dead at both exits)'
    return None, 'no single-instruction form'

def sites(img, ranges):
    """[(offset, old hex, new hex, why)], [(offset, why)] skipped (loops with a store inside that stay)"""
    cuts, skipped = [], []
    for s, e in ranges:
        n = (e - s) // 4
        words = struct.unpack_from(f'<{n}I', img, s)
        for k, w in enumerate(words):
            if not is_ld(w): continue
            for j in range(k + 1, min(k + 16, n - 1)):
                if is_ld(words[j]): break
                if is_st(words[j]):
                    L, S, C = s + 4 * k, s + 4 * j, s + 4 * j + 4
                    bi = list(MD.disasm(bytes(img[C:C + 4]), C))
                    if not bi or bi[0].mnemonic not in ('cbz', 'cbnz') or _target(bi[0]) is None: break
                    H = _target(bi[0])
                    if not (L - 32 <= H <= L): break
                    # anything that branches into the loop other than its own retry: left alone (another path would land in rewritten words)
                    mid = list(MD.disasm(bytes(img[L:S]), L))
                    if any(x.mnemonic in COND_B + ('b',) and _target(x) is not None and L < _target(x) <= S for x in mid):
                        if any(_store_like(x) for x in mid): skipped.append((L, 'a branch inside the loop (the path to the store has no store)'))
                        break
                    new, why = examine(img, L, S, C, H)
                    if new is None:
                        if why: skipped.append((L, why))
                        break
                    old = bytes(img[H:C + 4])
                    nb = struct.pack(f'<{len(new)}I', *new)
                    assert len(nb) == len(old), f'{L:#x}: {len(nb)} != {len(old)}'
                    cuts.append((H, old.hex(), nb.hex(), f'exclusive loop with a store inside at {L:#x}: {why} (excl_lse.py)'))
                    break
    return cuts, skipped

if __name__ == '__main__':   # excl_lse.py <image>...: what it would rewrite and keep, the whole file read as code
    import sys
    for f in sys.argv[1:]:
        d = bytearray(open(f, 'rb').read())
        c, sk = sites(d, [(0, len(d) // 4 * 4)])
        for off, ob, nb, why in c:
            print(f'{f}\tCUT\t{off:#x}\t{why}')
            for x in MD.disasm(bytes.fromhex(nb), off): print(f'\t\t{x.address:#x}: {x.mnemonic} {x.op_str}')
        for off, why in sk: print(f'{f}\tSKIP\t{off:#x}\t{why}')
