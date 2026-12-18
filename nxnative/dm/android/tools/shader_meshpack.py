#!/usr/bin/env python3
"""Two NVN2 task / mesh workgroups in one 64-lane kernel workgroup (Adreno 830: a 32-thread workgroup leaves half of each 64-lane wave idle).

NVN2's task and mesh shaders are 32 threads a workgroup (all 501 of Ocarina of Time's). shader_meshwrap.wrap() makes each a compute kernel of LocalSize 32; on the Adreno 830
a wave is 64 (or 128) lanes, so the emulation ran every kernel with half of each wave empty. pack(), on wrap()'s output, makes it LocalSize 64 holding two workgroups:

  half = LocalInvocationIndex >> 5. The kernel's WorkgroupId.x is 2 * id + half, clamped to count - 1 (count: dm_mesh_ctl word 1 for a task kernel and a mesh kernel without
  a task, dm_mesh_launch word 3 for a launched mesh kernel; meshprep.comp / meshlaunch.comp / gfx_vk_exec.c mesh_draw write them). The host dispatches ceil(count / 2)
  workgroups, so with an odd count the last workgroup's upper half repeats the lower half's workgroup: the same inputs, the same values stored to the same places, ordered
  by the workgroup's barriers. An atomic outside shared memory would be applied twice by the repeat: an add, subtract, or, xor, and, min or max whose result the kernel
  never reads (stored at most into function variables nothing loads; Ocarina of Time's foliage kernels count into a game buffer this way) takes its operation's identity
  operand in the repeating half (0 for an add, all ones for an and, ...), so that half leaves memory as it was. When the kernel reads such an atomic's result (the foliage
  kernels' warp-aggregated appends), the repeating half's values can differ from the real one's from there on: its stores outside shared memory are skipped as well (each
  run of them in a selection on the half's flag), and it keeps to its own half of each Workgroup array as before; no barrier is inside a branch, so both halves still reach
  each one. Any other atomic outside shared memory (an exchange, a float add) leaves the kernel unpacked. DMSH_MESH_PACK_ATOMIC=0 (port time): no kernel with an atomic
  outside shared memory is packed, as before.
  LocalInvocationIndex reads lid & 31. Every Workgroup array doubles and an access to element i of it goes to i + half * its length.
  Subgroup operations are untouched: the translator's warp emulation (shader_vk.py SUBGROUP, Program.cs QueryHostSubgroupSize) already works per 32 lanes of a wider wave
  (lane id & 31, the ballot word of lane >> 5, shuffles inside the lane's 32), and both halves sit in one wave. No barrier of these kernels is inside a branch or a loop
  (scanned 2026-11-14), so both halves reach each one.

The built-in variables the module reads (WorkgroupId, LocalInvocationIndex) become Private ones the new entry code sets, and fresh built-ins feed it.
Bails (ValueError, the kernel stays unpacked) on: a LocalSize other than 32 1 1, LocalSizeId, a WorkgroupSize constant, NumWorkgroups / LocalInvocationId /
GlobalInvocationId / SubgroupId / NumSubgroups read, a Workgroup variable that is not an array of scalars or is used other than through an access chain, an atomic outside
Workgroup memory other than the never-read ones above.

    pack(spv, launched) → the packed module's bytes, and a dict {'arrays': n, 'chains': n}
"""
import os
import struct

OP_NAME, OP_ENTRY, OP_EXEC_MODE, OP_EXEC_MODE_ID = 5, 15, 16, 331
OP_TYPE_INT, OP_TYPE_FLOAT, OP_TYPE_VECTOR, OP_TYPE_ARRAY, OP_TYPE_PTR = 21, 22, 23, 28, 32
OP_CONST, OP_FUNCTION, OP_LABEL, OP_VARIABLE, OP_LOAD, OP_STORE, OP_ACCESS, OP_INBOUNDS, OP_DECORATE = 43, 54, 248, 59, 61, 62, 65, 66, 71
OP_EXTRACT, OP_CONSTRUCT, OP_IADD, OP_ISUB, OP_IMUL, OP_SHR, OP_SHL, OP_AND, OP_SELECT, OP_ULESS = 81, 80, 128, 130, 132, 194, 196, 199, 169, 176
DEC_BUILTIN, DEC_ARRAY_STRIDE = 11, 6
SC_INPUT, SC_UNIFORM, SC_WORKGROUP, SC_PRIVATE = 1, 2, 4, 6
BI_NUM_WG, BI_WG, BI_LID, BI_LIDX, BI_GID, BI_WG_SIZE, BI_NUM_SG, BI_SG_ID = 24, 26, 27, 29, 28, 25, 38, 40
ATOMICS = set(range(227, 243)) | {5005, 5006, 5614, 5615, 5616}   # OpAtomicLoad .. OpAtomicXor, OpAtomicFAddEXT / FMinEXT / FMaxEXT and their neighbours
TYPE_OPS = set(range(19, 40)) | {41, 42, 43, 44, 45, 46}
# the identity operand of an atomic outside shared memory (by opcode) that the repeating half of a packed kernel applies instead of its own (pack)
IDENTITY = {234: 0, 235: 0, 241: 0, 242: 0, 240: 0xffffffff, 237: 0xffffffff, 239: 0, 236: 0x7fffffff, 238: 0x80000000}   # IAdd ISub Or Xor And UMin UMax SMin SMax
ATOMIC_OK = os.environ.get('DMSH_MESH_PACK_ATOMIC', '1') != '0'
OP_FN_PARAM, OP_COPY_OBJ, OP_PHI_ = 55, 83, 245
OP_SEL_MERGE_, OP_BRANCH_COND_, OP_BRANCH_ = 247, 250, 249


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


def _str_words(a, at):   # the number of words of the literal string starting at a[at]
    n = 0
    while at + n < len(a):
        x = a[at + n]; n += 1
        if any((x >> s) & 0xff == 0 for s in (0, 8, 16, 24)): break
    return n


def pack(spv, launched):
    hdr, ins = _words(spv); bound = hdr[3]
    def nid():
        nonlocal bound; bound += 1; return bound - 1
    new_types, new_dec = [], []
    tfind = {}
    for o, a in ins:
        if o in (OP_TYPE_INT, OP_TYPE_FLOAT, OP_TYPE_VECTOR, OP_TYPE_PTR) or (o == OP_CONST and len(a) == 3): tfind.setdefault((o, tuple(a[1:]) if o != OP_CONST else (a[0], a[2])), a[0] if o != OP_CONST else a[1])
    def typ(o, *ops):
        k = (o, tuple(ops))
        if k not in tfind: t = nid(); new_types.append([o, [t] + list(ops)]); tfind[k] = t
        return tfind[k]
    uint = typ(OP_TYPE_INT, 32, 0); v3 = typ(OP_TYPE_VECTOR, uint, 3)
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
    builtin = {}
    for o, a in ins:
        if o == OP_DECORATE and len(a) == 3 and a[1] == DEC_BUILTIN: builtin.setdefault(a[2], []).append(a[0])
    for b, why in ((BI_NUM_WG, 'NumWorkgroups'), (BI_LID, 'LocalInvocationId'), (BI_GID, 'GlobalInvocationId'), (BI_WG_SIZE, 'a WorkgroupSize constant'), (BI_NUM_SG, 'NumSubgroups'), (BI_SG_ID, 'SubgroupId')):
        if b in builtin: raise ValueError(f'{why} read')
    var_ty = {a[1]: a[0] for o, a in ins if o == OP_VARIABLE}; var_sc = {a[1]: a[2] for o, a in ins if o == OP_VARIABLE}
    ptr = {a[0]: (a[1], a[2]) for o, a in ins if o == OP_TYPE_PTR}
    arr = {a[0]: (a[1], a[2]) for o, a in ins if o == OP_TYPE_ARRAY}
    scal = {a[0] for o, a in ins if o in (OP_TYPE_INT, OP_TYPE_FLOAT)}
    cval = {a[1]: a[2] for o, a in ins if o == OP_CONST and len(a) == 3}
    old = {b: builtin[b][0] for b in (BI_WG, BI_LIDX) if b in builtin}
    if BI_WG not in old: raise ValueError('no WorkgroupId')
    if old[BI_WG] not in var_ty or ptr[var_ty[old[BI_WG]]][1] != v3: raise ValueError('WorkgroupId is not a uvec3 variable')
    if BI_LIDX in old and (old[BI_LIDX] not in var_ty or ptr[var_ty[old[BI_LIDX]]][1] != uint): raise ValueError('LocalInvocationIndex is not a uint variable')
    # the atomics: shared memory only
    res_sc = {}
    for o, a in ins:
        if o in (OP_ACCESS, OP_INBOUNDS) and a[0] in ptr: res_sc[a[1]] = ptr[a[0]][0]
    for v, sc in var_sc.items(): res_sc[v] = sc
    ty_of = {a[1]: a[0] for o, a in ins if o in (OP_VARIABLE, OP_ACCESS, OP_INBOUNDS, OP_LOAD, OP_FN_PARAM, OP_COPY_OBJ, OP_PHI_)}
    def sc_of(p): return res_sc[p] if p in res_sc else ptr.get(ty_of.get(p), (None,))[0]
    glob_atomics = [(k, o, a) for k, (o, a) in enumerate(ins) if o in ATOMICS and sc_of(a[0] if o == 228 else a[2]) != SC_WORKGROUP]
    neutral = set()   # ids of the atomics whose operand the repeating half replaces by the identity
    skip_stores = False   # the repeating half skips its stores outside shared memory (pack: an atomic's result is read)
    if glob_atomics:
        if not ATOMIC_OK: raise ValueError('an atomic outside shared memory (the repeated half would apply it twice; DMSH_MESH_PACK_ATOMIC=0)')
        uses = {}
        for k, (o, a) in enumerate(ins):
            if o in (OP_NAME, 6, OP_DECORATE, 72): continue   # names and decorations
            for j, x in enumerate(a): uses.setdefault(x, []).append((k, j))
        fn_vars = {a[1] for o, a in ins if o == OP_VARIABLE and a[2] == 7}
        def only_stored(v):   # a function variable that nothing loads, copies or passes on: every use stores to it
            return all((ins[k][0] == OP_VARIABLE and j == 1) or (ins[k][0] == OP_STORE and j == 0) for k, j in uses.get(v, []))
        def unread(r, k0):   # the result r of ins[k0] is never read: at most stored, as the value, into such variables
            for k, j in uses.get(r, []):
                if k == k0 and j == 1: continue
                o, a = ins[k]
                if o != OP_STORE or j != 1 or a[0] not in fn_vars or not only_stored(a[0]): return False
            return True
        ints = {a[0]: a[1] for o, a in ins if o == OP_TYPE_INT}
        for k, o, a in glob_atomics:
            if o == 227: continue   # a load changes nothing
            if o not in IDENTITY or ints.get(a[0]) != 32: raise ValueError(f'an atomic outside shared memory (op {o}) without an identity operand: the repeated half would apply it twice')
            neutral.add(a[1])
            if not unread(a[1], k): skip_stores = True   # its result is read: the repeating half's values may differ, so its stores outside shared memory are skipped
        if skip_stores and any(o in (63, 99, 4450) for o, a in ins): raise ValueError('an atomic outside shared memory whose result is read, and a copy or image write to predicate')
    # the Workgroup arrays: doubled, their length for the offset
    wgv = {}
    for v, sc in var_sc.items():
        if sc != SC_WORKGROUP: continue
        pt = var_ty[v]; t = ptr[pt][1]
        if t not in arr or arr[t][0] not in scal or arr[t][1] not in cval: raise ValueError('a Workgroup variable that is not an array of scalars')
        wgv[v] = cval[arr[t][1]]
    # every use of an array in a function as a pointer operand (literals that happen to equal its id do not count): an access chain's base only
    PTR_OPERANDS = {61: (2,), 62: (0,), 63: (0, 1), 70: (2,), 83: (2,), 117: (2,), 124: (2,), 169: (3, 4), 245: None, 57: None}
    in_fn = False
    for o, a in ins:
        if o == OP_FUNCTION: in_fn = True
        if not in_fn: continue
        if o in PTR_OPERANDS: at = range(len(a)) if PTR_OPERANDS[o] is None else PTR_OPERANDS[o]
        elif o in ATOMICS: at = (0,) if o == 228 else (2,)
        elif o in (OP_ACCESS, OP_INBOUNDS): at = range(3, len(a))
        else: continue
        for j in at:
            if j < len(a) and a[j] in wgv: raise ValueError(f'a Workgroup array used by op {o} (not an access chain)')
    for v, n in wgv.items():
        t = ptr[var_ty[v]][1]; elem = arr[t][0]
        na = nid(); new_types.append([OP_TYPE_ARRAY, [na, elem, const(2 * n)]])
        for o, a in ins:
            if o == OP_DECORATE and len(a) == 3 and a[0] == t and a[1] == DEC_ARRAY_STRIDE: new_dec.append([OP_DECORATE, [na, DEC_ARRAY_STRIDE, a[2]]])
        np_ = typ(OP_TYPE_PTR, SC_WORKGROUP, na)
        for o, a in ins:
            if o == OP_VARIABLE and a[1] == v: a[0] = np_
    # the old built-ins become Private: their variables, their decorations, the access chains through them, the interface
    oldv = set(old.values())
    for o, a in ins:
        if o == OP_VARIABLE and a[1] in oldv: a[0] = typ(OP_TYPE_PTR, SC_PRIVATE, ptr[a[0]][1]); a[2] = SC_PRIVATE
        if o in (OP_ACCESS, OP_INBOUNDS) and a[2] in oldv: a[0] = typ(OP_TYPE_PTR, SC_PRIVATE, ptr[a[0]][1])
    ins = [x for x in ins if not (x[0] == OP_DECORATE and len(x[1]) == 3 and x[1][1] == DEC_BUILTIN and x[1][0] in oldv)]
    if hdr[1] < 0x10400: ep[ifc_at:] = [x for x in ep[ifc_at:] if x not in oldv]
    lid_in = nid(); wg_in = nid()
    new_types.append([OP_VARIABLE, [typ(OP_TYPE_PTR, SC_INPUT, uint), lid_in, SC_INPUT]]); new_types.append([OP_VARIABLE, [typ(OP_TYPE_PTR, SC_INPUT, v3), wg_in, SC_INPUT]])
    new_dec += [[OP_DECORATE, [lid_in, DEC_BUILTIN, BI_LIDX]], [OP_DECORATE, [wg_in, DEC_BUILTIN, BI_WG]]]
    ep.extend([lid_in, wg_in])
    for x in lm: x[2] = 64
    # the count of workgroups
    names = {}
    for o, a in ins:
        if o == OP_NAME: names[a[0]] = struct.pack(f'<{len(a) - 1}I', *a[1:]).split(b'\0')[0].decode(errors='replace')
    byname = {n: v for v, n in names.items()}
    src, word = (byname.get('dm_mesh_launch'), 3) if launched else (byname.get('dm_mesh_ctl'), 1)
    if src is None: raise ValueError('no dm_mesh_ctl / dm_mesh_launch buffer to read the workgroup count from')
    p_u = typ(OP_TYPE_PTR, SC_UNIFORM, uint); bool_ = next((a[0] for o, a in ins + new_types if o == 20), None)
    if bool_ is None: bool_ = nid(); new_types.append([20, [bool_]])
    own = None   # the Private flag: this lane's half is a workgroup of its own (not the repeat of the last one)
    if neutral:
        own = nid(); new_types.append([OP_VARIABLE, [typ(OP_TYPE_PTR, SC_PRIVATE, bool_), own, SC_PRIVATE]])
        if hdr[1] >= 0x10400: ep.append(own)
        idc = {}
        def ident(t, v):
            if (t, v) not in idc:
                c = next((a[1] for o, a in ins + new_types if o == OP_CONST and len(a) == 3 and a[0] == t and a[2] == v), None)
                if c is None: c = nid(); new_types.append([OP_CONST, [t, c, v]])
                idc[(t, v)] = c
            return idc[(t, v)]
    if skip_stores:
        GLOBAL_SC = (SC_UNIFORM, 12, 5349)   # Uniform (BufferBlock), StorageBuffer, PhysicalStorageBuffer
        def gstore(x): return x[0] == OP_STORE and sc_of(x[1][0]) in GLOBAL_SC
        out, k, orig, tail, in_fn = [], 0, None, {}, False
        while k < len(ins):
            o, a = ins[k]
            if o == OP_FUNCTION: in_fn = True
            if o == 56: in_fn = False   # OpFunctionEnd
            if o == OP_LABEL: orig = a[0]
            if in_fn and gstore(ins[k]):
                j = k
                while j < len(ins) and gstore(ins[j]): j += 1
                b = k   # the store's block must not be a loop header (its OpLoopMerge would move to the new merge block)
                e = k
                while e < len(ins) and ins[e][0] not in (249, 250, 251, 252, 253, 254, 255): e += 1
                if any(ins[q][0] == 246 for q in range(k, e)): raise ValueError('a store outside shared memory in a loop header block')
                fl, sl, ml = nid(), nid(), nid()
                out += [[OP_LOAD, [bool_, fl, own]], [OP_SEL_MERGE_, [ml, 0]], [OP_BRANCH_COND_, [fl, sl, ml]], [OP_LABEL, [sl]]] + [list(x) for x in ins[k:j]] + [[OP_BRANCH_, [ml]], [OP_LABEL, [ml]]]
                tail[orig] = ml; k = j; continue
            out.append([o, a]); k += 1
        for o, a in out:   # a phi naming a split block as its parent: the block's last part branches there now
            if o == OP_PHI_:
                for q in range(3, len(a), 2):
                    if a[q] in tail: a[q] = tail[a[q]]
        ins = out
    # the code: the entry's start sets the Private words; each Workgroup access chain gets its half's offset
    out, chains = [], 0; in_main = False; entry_done = False; i = 0
    while i < len(ins):
        o, a = ins[i]
        if o == OP_FUNCTION: in_main = a[1] == main
        if o in ATOMICS and own is not None and len(a) > 1 and a[1] in neutral:   # the repeating half applies the identity: OpAtomic* type id ptr scope semantics value
            fl, sv = nid(), nid()
            out += [[OP_LOAD, [bool_, fl, own]], [OP_SELECT, [a[0], sv, fl, a[5], ident(a[0], IDENTITY[o])]]]
            a[5] = sv
        if o in (OP_ACCESS, OP_INBOUNDS) and a[2] in wgv:
            l, h, off, ni = nid(), nid(), nid(), nid()
            out += [[OP_LOAD, [uint, l, lid_in]], [OP_SHR, [uint, h, l, const(5)]], [OP_IMUL, [uint, off, h, const(wgv[a[2]])]], [OP_IADD, [uint, ni, a[3], off]]]
            a[3] = ni; chains += 1
        out.append([o, a]); i += 1
        if in_main and o == OP_LABEL and not entry_done:
            while i < len(ins) and ins[i][0] == OP_VARIABLE: out.append(ins[i]); i += 1
            entry_done = True
            l, h, l31, w, wx0, wy, wz, w2, wx, cp, cnt, nm1, lt, wc, nw = (nid() for _ in range(15))
            out += [[OP_LOAD, [uint, l, lid_in]], [OP_SHR, [uint, h, l, const(5)]], [OP_AND, [uint, l31, l, const(31)]],
                    [OP_LOAD, [v3, w, wg_in]], [OP_EXTRACT, [uint, wx0, w, 0]], [OP_EXTRACT, [uint, wy, w, 1]], [OP_EXTRACT, [uint, wz, w, 2]],
                    [OP_SHL, [uint, w2, wx0, const(1)]], [OP_IADD, [uint, wx, w2, h]],
                    [OP_ACCESS, [p_u, cp, src, const(0), const(word)]], [OP_LOAD, [uint, cnt, cp]], [OP_ISUB, [uint, nm1, cnt, const(1)]],
                    [OP_ULESS, [bool_, lt, wx, cnt]], [OP_SELECT, [uint, wc, lt, wx, nm1]], [OP_CONSTRUCT, [v3, nw, wc, wy, wz]],
                    [OP_STORE, [old[BI_WG], nw]]]
            if own is not None: out.append([OP_STORE, [own, lt]])
            if BI_LIDX in old: out.append([OP_STORE, [old[BI_LIDX], l31]])
    if not entry_done: raise ValueError('no entry block')
    ins = out
    first_type = next((k for k, (o, _) in enumerate(ins) if o in TYPE_OPS), len(ins))
    first_fn = next((k for k, (o, _) in enumerate(ins) if o == OP_FUNCTION), len(ins))
    moved = set(wgv) | oldv   # (their types are new: they go after them, at the end of the globals; nothing global refers to a variable)
    glob = [x for x in ins[first_type:first_fn] if not (x[0] == OP_VARIABLE and x[1][1] in moved)]
    mv = [x for x in ins[first_type:first_fn] if x[0] == OP_VARIABLE and x[1][1] in moved]
    ins = ins[:first_type] + new_dec + glob + new_types + mv + ins[first_fn:]
    w = hdr[:]; w[3] = bound
    for o, a in ins: w.append((len(a) + 1) << 16 | o); w.extend(a)
    return struct.pack(f'<{len(w)}I', *w), {'arrays': len(wgv), 'chains': chains, 'neutral_atomics': len(neutral), 'skipped_stores': skip_stores}
