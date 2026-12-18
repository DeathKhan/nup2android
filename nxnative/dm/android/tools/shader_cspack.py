#!/usr/bin/env python3
"""Two 32-thread compute workgroups in one 64-lane kernel workgroup (Adreno 830: a 32-thread workgroup leaves half of each 64-lane wave idle), for kernels without barriers.

NVIDIA-tuned compute kernels are often one warp a workgroup (LocalSize 32 1 1). On a GPU with 64-lane waves the kernel ran each workgroup in a wave whose upper half was empty.
pack() makes it LocalSize 64 1 1 holding two of the game's workgroups, with the same dispatch (the game's group counts, direct or indirect, are not touched):

  half = LocalInvocationIndex >> 5; the game's workgroup is (2 * WorkgroupId.x + half, WorkgroupId.y, WorkgroupId.z). A half whose workgroup is at or past NumWorkgroups.x
  returns at once (the kernel workgroups past the middle of the dispatch hold only such halves, and end at once). The kernel has no OpControlBarrier, so a half that left
  early leaves no one waiting, and no Workgroup memory, so the halves share nothing; each half does exactly what its workgroup did alone, atomics included.
  The built-ins the module reads become Private variables the new entry code sets: WorkgroupId (as above), LocalInvocationIndex and LocalInvocationId.x (the lane & 31, y z 0)
  and GlobalInvocationId ((workgroup.x * 32 + lane & 31), workgroup.y, workgroup.z). NumWorkgroups stays the dispatch's own.
  Subgroup operations are untouched: the translator's warp emulation already works per 32 lanes of a wider wave (lane id & 31, the ballot word of lane >> 5, broadcasts selected
  by lane >> 5, reductions clustered by 32; shader_meshpack.py packs task and mesh kernels on the same ground).

Bails (ValueError, the kernel stays as it is) on: a LocalSize other than 32 1 1 (or LocalSizeId), an OpControlBarrier, a Workgroup variable, a WorkgroupSize constant,
SubgroupId / NumSubgroups read, a built-in that is not a variable of its usual type, a module without a GLCompute entry point.

    pack(spv) → the packed module's bytes, and a dict {'builtins': [names]}
"""
import struct

OP_NAME, OP_ENTRY, OP_EXEC_MODE, OP_EXEC_MODE_ID = 5, 15, 16, 331
OP_TYPE_BOOL, OP_TYPE_INT, OP_TYPE_VECTOR, OP_TYPE_PTR = 20, 21, 23, 32
OP_CONST, OP_FUNCTION, OP_LABEL, OP_VARIABLE, OP_LOAD, OP_STORE, OP_ACCESS, OP_INBOUNDS, OP_DECORATE = 43, 54, 248, 59, 61, 62, 65, 66, 71
OP_EXTRACT, OP_CONSTRUCT, OP_IADD, OP_IMUL, OP_SHR, OP_AND, OP_ULESS, OP_PHI = 81, 80, 128, 132, 194, 199, 176, 245
OP_SEL_MERGE, OP_BRANCH_COND, OP_RETURN = 247, 250, 253
OP_CONTROL_BARRIER = 224
DEC_BUILTIN = 11
SC_INPUT, SC_WORKGROUP, SC_PRIVATE = 1, 4, 6
BI_NUM_WG, BI_WG_SIZE, BI_WG, BI_LID, BI_GID, BI_LIDX, BI_NUM_SG, BI_SG_ID = 24, 25, 26, 27, 28, 29, 38, 40
TYPE_OPS = set(range(19, 40)) | {41, 42, 43, 44, 45, 46}
TERMINATORS = {249, 250, 251, 252, 253, 254, 255, 4416, 4448}


def _words(spv):
    if len(spv) < 20 or len(spv) % 4: raise ValueError('not a SPIR-V module')
    w = struct.unpack(f'<{len(spv) // 4}I', spv)
    if w[0] != 0x07230203: raise ValueError('not a SPIR-V module')
    ins, i = [], 5
    while i < len(w):
        n = w[i] >> 16
        if not n or i + n > len(w): raise ValueError('a SPIR-V instruction runs past the module')
        ins.append([w[i] & 0xffff, list(w[i + 1:i + n])]); i += n
    return list(w[:5]), ins


def _str_words(a, at):
    n = 0
    while at + n < len(a):
        x = a[at + n]; n += 1
        if any((x >> s) & 0xff == 0 for s in (0, 8, 16, 24)): break
    return n


def wants(spv):
    """A compute module of LocalSize 32 1 1 with no barrier: what pack() is for (cheap pre-check)"""
    try: hdr, ins = _words(spv)
    except ValueError: return False
    ep = next((a for o, a in ins if o == OP_ENTRY), None)
    if not ep or ep[0] != 5: return False
    lm = [a for o, a in ins if o == OP_EXEC_MODE and a[0] == ep[1] and a[1] == 17]
    return len(lm) == 1 and lm[0][2:5] == [32, 1, 1] and not any(o == OP_CONTROL_BARRIER for o, a in ins)


def pack(spv):
    hdr, ins = _words(spv); bound = hdr[3]
    def nid():
        nonlocal bound; bound += 1; return bound - 1
    new_types, new_dec = [], []
    tfind = {}
    for o, a in ins:
        if o in (OP_TYPE_BOOL, OP_TYPE_INT, OP_TYPE_VECTOR, OP_TYPE_PTR): tfind.setdefault((o, tuple(a[1:])), a[0])
        elif o == OP_CONST and len(a) == 3: tfind.setdefault((OP_CONST, (a[0], a[2])), a[1])
    def typ(o, *ops):
        k = (o, tuple(ops))
        if k not in tfind: t = nid(); new_types.append([o, [t] + list(ops)]); tfind[k] = t
        return tfind[k]
    uint = typ(OP_TYPE_INT, 32, 0); v3 = typ(OP_TYPE_VECTOR, uint, 3); bool_ = typ(OP_TYPE_BOOL)
    def const(v):
        k = (OP_CONST, (uint, v))
        if k not in tfind: c = nid(); new_types.append([OP_CONST, [uint, c, v]]); tfind[k] = c
        return tfind[k]

    ep = next((a for o, a in ins if o == OP_ENTRY), None)
    if not ep or ep[0] != 5: raise ValueError('no GLCompute entry point')
    main = ep[1]; ifc_at = 2 + _str_words(ep, 2)
    if any(o == OP_EXEC_MODE_ID for o, a in ins): raise ValueError('LocalSizeId')
    lm = [a for o, a in ins if o == OP_EXEC_MODE and a[0] == main and a[1] == 17]
    if len(lm) != 1 or lm[0][2:5] != [32, 1, 1]: raise ValueError(f'LocalSize {lm[0][2:5] if lm else None} (32 1 1 is packed)')
    if any(o == OP_CONTROL_BARRIER for o, a in ins): raise ValueError('a barrier')
    if any(o == OP_VARIABLE and a[2] == SC_WORKGROUP for o, a in ins): raise ValueError('Workgroup memory')
    builtin = {}
    for o, a in ins:
        if o == OP_DECORATE and len(a) == 3 and a[1] == DEC_BUILTIN: builtin.setdefault(a[2], []).append(a[0])
    for b, why in ((BI_WG_SIZE, 'a WorkgroupSize constant'), (BI_NUM_SG, 'NumSubgroups'), (BI_SG_ID, 'SubgroupId')):
        if b in builtin: raise ValueError(f'{why} read')
    var_ty = {a[1]: a[0] for o, a in ins if o == OP_VARIABLE}
    ptr = {a[0]: (a[1], a[2]) for o, a in ins if o == OP_TYPE_PTR}
    want = {BI_WG: v3, BI_LID: v3, BI_GID: v3, BI_LIDX: uint, BI_NUM_WG: v3}
    old = {}
    for b, t in want.items():
        if b not in builtin: continue
        if len(builtin[b]) != 1: raise ValueError(f'built-in {b} decorated twice')
        v = builtin[b][0]
        if v not in var_ty or ptr[var_ty[v]] != (SC_INPUT, t): raise ValueError(f'built-in {b} is not an Input variable of its usual type')
        old[b] = v
    numwg = old.pop(BI_NUM_WG, None)   # stays an Input built-in: the dispatch's own counts
    oldv = set(old.values())
    # the old built-ins become Private: their variables, the access chains through them, their decorations, the interface (before SPIR-V 1.4)
    for o, a in ins:
        if o == OP_VARIABLE and a[1] in oldv: a[0] = typ(OP_TYPE_PTR, SC_PRIVATE, ptr[a[0]][1]); a[2] = SC_PRIVATE
        if o in (OP_ACCESS, OP_INBOUNDS) and a[2] in oldv: a[0] = typ(OP_TYPE_PTR, SC_PRIVATE, ptr[a[0]][1])
    ins = [x for x in ins if not (x[0] == OP_DECORATE and len(x[1]) == 3 and x[1][1] == DEC_BUILTIN and x[1][0] in oldv)]
    if hdr[1] < 0x10400: ep[ifc_at:] = [x for x in ep[ifc_at:] if x not in oldv]
    lid_in, wg_in = nid(), nid()
    new_types.append([OP_VARIABLE, [typ(OP_TYPE_PTR, SC_INPUT, uint), lid_in, SC_INPUT]]); new_types.append([OP_VARIABLE, [typ(OP_TYPE_PTR, SC_INPUT, v3), wg_in, SC_INPUT]])
    new_dec += [[OP_DECORATE, [lid_in, DEC_BUILTIN, BI_LIDX]], [OP_DECORATE, [wg_in, DEC_BUILTIN, BI_WG]]]
    ep.extend([lid_in, wg_in])
    if numwg is None:
        numwg = nid(); new_types.append([OP_VARIABLE, [typ(OP_TYPE_PTR, SC_INPUT, v3), numwg, SC_INPUT]]); new_dec.append([OP_DECORATE, [numwg, DEC_BUILTIN, BI_NUM_WG]]); ep.append(numwg)
    for x in lm: x[2] = 64
    # the entry block: the Private words, then a half past the dispatch returns; the rest of the block follows under a label of its own
    out, i, in_main, done, tail = [], 0, False, False, {}
    while i < len(ins):
        o, a = ins[i]
        if o == OP_FUNCTION: in_main = a[1] == main
        out.append([o, a]); i += 1
        if in_main and o == OP_LABEL and not done:
            entry = a[0]
            while i < len(ins) and ins[i][0] == OP_VARIABLE: out.append(ins[i]); i += 1
            done = True
            l, h, l31, w, wx0, wy, wz, w2, wx, nw, cnt, ok, ret, cont = (nid() for _ in range(14))
            out += [[OP_LOAD, [uint, l, lid_in]], [OP_SHR, [uint, h, l, const(5)]], [OP_AND, [uint, l31, l, const(31)]],
                    [OP_LOAD, [v3, w, wg_in]], [OP_EXTRACT, [uint, wx0, w, 0]], [OP_EXTRACT, [uint, wy, w, 1]], [OP_EXTRACT, [uint, wz, w, 2]],
                    [OP_IMUL, [uint, w2, wx0, const(2)]], [OP_IADD, [uint, wx, w2, h]],
                    [OP_LOAD, [v3, nw, numwg]], [OP_EXTRACT, [uint, cnt, nw, 0]], [OP_ULESS, [bool_, ok, wx, cnt]]]
            if BI_WG in old: c = nid(); out += [[OP_CONSTRUCT, [v3, c, wx, wy, wz]], [OP_STORE, [old[BI_WG], c]]]
            if BI_LIDX in old: out.append([OP_STORE, [old[BI_LIDX], l31]])
            if BI_LID in old: c = nid(); out += [[OP_CONSTRUCT, [v3, c, l31, const(0), const(0)]], [OP_STORE, [old[BI_LID], c]]]
            if BI_GID in old:
                g0, g1, c = nid(), nid(), nid()
                out += [[OP_IMUL, [uint, g0, wx, const(32)]], [OP_IADD, [uint, g1, g0, l31]], [OP_CONSTRUCT, [v3, c, g1, wy, wz]], [OP_STORE, [old[BI_GID], c]]]
            out += [[OP_SEL_MERGE, [cont, 0]], [OP_BRANCH_COND, [ok, cont, ret]], [OP_LABEL, [ret]], [OP_RETURN, []], [OP_LABEL, [cont]]]
            tail[entry] = cont
    if not done: raise ValueError('no entry block')
    for o, a in out:   # a phi naming the entry block as its parent: the block's second part branches there now
        if o == OP_PHI:
            for q in range(3, len(a), 2):
                if a[q] in tail: a[q] = tail[a[q]]
    ins = out
    first_type = next((k for k, (o, _) in enumerate(ins) if o in TYPE_OPS), len(ins))
    first_fn = next((k for k, (o, _) in enumerate(ins) if o == OP_FUNCTION), len(ins))
    moved = oldv   # (their pointer types may be new: they go after them, at the end of the globals)
    glob = [x for x in ins[first_type:first_fn] if not (x[0] == OP_VARIABLE and x[1][1] in moved)]
    mv = [x for x in ins[first_type:first_fn] if x[0] == OP_VARIABLE and x[1][1] in moved]
    ins = ins[:first_type] + new_dec + glob + new_types + mv + ins[first_fn:]
    w = hdr[:]; w[3] = bound
    for o, a in ins: w.append((len(a) + 1) << 16 | o); w.extend(a)
    names = {BI_WG: 'WorkgroupId', BI_LID: 'LocalInvocationId', BI_GID: 'GlobalInvocationId', BI_LIDX: 'LocalInvocationIndex'}
    return struct.pack(f'<{len(w)}I', *w), {'builtins': [names[b] for b in old]}
