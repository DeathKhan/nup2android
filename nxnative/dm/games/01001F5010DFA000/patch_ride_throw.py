#!/usr/bin/env python3
"""patch_ride_throw.py <field_player_script.blua in> <out> : throwing from Wyrdeer's back (Pokémon Legends: Arceus).
The shared throw logic (state.throw_sub.ThrowControl) only runs for a state that feeds it each update: the player's own states do (ThrowControl.UpdateInput(inputInfo),
ThrowControl.PreUpdate(stateId, context)) and so does Basculegion's ride state, with the state number 8, which the throw logic accepts (kThrowStartAcceptStates = 0, 1, 8).
Wyrdeer's ride state (ride.odss) never calls it, so nothing can be thrown from its back. This rewrites Wyrdeer's pre-update wrapper (the closure that sets nothing and
dispatches on m_rideOdosisiStateId: 1 FreeMoveState, 2 AirState) to make the same two calls after its state's PreUpdate, as Basculegion's wrapper does, with 8."""
import os, struct, sys
import lua53io as L

def ABC(op, a, b, c): return op | a << 6 | c << 14 | b << 23
def ABx(op, a, bx): return op | a << 6 | bx << 14
def sBx(op, a, s): return ABx(op, a, s + 131071)
MOVE, LOADK, GETUPVAL, GETTABUP, GETTABLE, JMP, EQ, TEST, CALL, RETURN = 0, 1, 5, 6, 7, 30, 31, 34, 36, 38
K = 256

hdr, root = L.read(open(sys.argv[1], "rb").read())
def kstr(p): return [v for t, v in p.k if t in (4, 0x14)]
# the wrapper: a 0-parameter closure whose constants are exactly ride / odss / FreeMoveState / PreUpdate / AirState / _G / error / 'invalid state id' (+ 1, 2, 0)
found = []
for path, p in L.walk(root):
    s = kstr(p)
    if p.np == 0 and b"odss" in s and b"PreUpdate" in s and b"FreeMoveState" in s and b"AirState" in s and b"invalid state id" in s and b"PostUpdate" not in s and b"Enter" not in s and b"Exit" not in s:
        found.append((path, p))
assert len(found) == 1, [f[0] for f in found]
path, p = found[0]
parent = root
for i_ in path.split("/")[1:-1]: parent = parent.p[int(i_)]
assert len(p.upvalues) == 5 and len(p.code) == 30, (p.upvalues, len(p.code))   # up0 the state id, up1 the module table (ride, state), up2 the context, up3 _G's holder, up4 the fallback return
k = {v: i for i, (t, v) in enumerate(p.k) if t in (4, 0x14)}
ints = {struct.unpack("<q", v)[0]: i for i, (t, v) in enumerate(p.k) if t == 0x13}
def addk(t, v):
    p.k.append((t, v)); return len(p.k) - 1
def S(name):
    b = name.encode()
    if b not in k: k[b] = addk(4, b)
    return K + k[b]
def I(n):
    if n not in ints: ints[n] = addk(0x13, struct.pack("<q", n))
    return ints[n]
c = []
def state_call(sid, cls, skip_to_label):
    # if up0 == sid: r0 = ride.odss.<cls>.PreUpdate(up2)
    c.append(ABC(GETUPVAL, 0, 0, 0)); c.append(ABC(EQ, 0, 0, K + I(sid))); c.append(("jmp", skip_to_label))
    c.extend([ABC(GETTABUP, 0, 1, S("ride")), ABC(GETTABLE, 0, 0, S("odss")), ABC(GETTABLE, 0, 0, S(cls)), ABC(GETTABLE, 0, 0, S("PreUpdate")), ABC(GETUPVAL, 1, 2, 0), ABC(CALL, 0, 2, 2)])
    c.append(("jmp", "throw"))
state_call(1, "FreeMoveState", "air")
c.append(("label", "air")); state_call(2, "AirState", "bad")
c.append(("label", "bad"))
c.extend([ABC(GETTABUP, 0, 3, S("_G")), ABC(GETTABLE, 0, 0, S("error")), ABx(LOADK, 1, k[b"invalid state id"]), ABx(LOADK, 2, I(0)), ABC(CALL, 0, 3, 1), ABC(GETUPVAL, 0, 4, 0), ABC(RETURN, 0, 2, 0)])
c.append(("label", "throw"))
tc = lambda r: [ABC(GETTABUP, r, 1, S("state")), ABC(GETTABLE, r, r, S("throw_sub")), ABC(GETTABLE, r, r, S("ThrowControl"))]
def mark(v):
    if os.environ.get("RT_DEBUG") != "2": return []
    p.k.append((3, struct.pack("<d", 123456789000.0 + v))); return [ABx(LOADK, 1, len(p.k) - 1), ABC(8, 1, S("dbgThrow"), 1)]
c.extend(mark(1))
c.extend(tc(1) + [ABC(GETTABLE, 1, 1, S("UpdateInput")), ABC(GETTABUP, 2, 2, S("inputInfo")), ABC(CALL, 1, 2, 1)])
c.extend(mark(2))
if os.environ.get("RT_PROBE"):   # which of the context's methods exist: a mark after each call that returns (an error ends the wrapper, the caller's pcall takes it)
    os.environ["RT_DEBUG"] = "2"; p.stack = 6
    m5 = mark(5); c.extend([ABC(GETTABUP, 3, 2, S("playerStateContext")), ABC(TEST, 3, 0, 0), sBx(JMP, 0, len(m5))] + m5)
    for n, name in enumerate(os.environ["RT_PROBE"].split(","), 6):
        c.extend([ABC(GETUPVAL, 3, 2, 0), ABC(12, 3, 3, S(name)), ABC(CALL, 3, 2, 2)] + mark(n))
# the player's own state context: Wyrdeer's ride context is another class (no GetAudioComponent, GetPlayerStatus, GetThrowerComponent: probed on the device) and has no
# playerStateContext field as Basculegion's has. The throw control keeps the context of the player's last update on foot (ThrowControl.m_Impl.m_StateContext); that one is used.
# None yet (no update on foot since the game started): no throwing until there was one
# Fed only while a throw is wanted or under way (the throw button held or pressed, the aim camera up, or the control's phase not idle): fed every update, the idle control sets the rider's
# stance and look each frame, and the rider looked down while Wyrdeer walked (James, 2026-11-16)
p.stack = max(p.stack, 9)
c.extend(tc(3) + [ABC(GETTABLE, 3, 3, S("m_Impl")), ABC(TEST, 3, 0, 0), ("jmp", "end"),
                  ABC(GETTABUP, 4, 2, S("inputInfo")),
                  ABC(GETTABLE, 5, 4, S("throwButtonHold")), ABC(TEST, 5, 0, 1), ("jmp", "cause"),
                  ABC(GETTABLE, 5, 4, S("throwButtonTrigger")), ABC(TEST, 5, 0, 1), ("jmp", "cause"),
                  # the lock-on (ZL) is the control's too (its camera part takes lockOnButtonTrigger / Release): without these the lock did nothing from the saddle
                  ABC(GETTABLE, 5, 4, S("lockOnButtonTrigger")), ABC(TEST, 5, 0, 1), ("jmp", "cause"),
                  ABC(GETTABLE, 5, 4, S("lockOnButtonRelease")), ABC(TEST, 5, 0, 1), ("jmp", "cause"),
                  ABC(GETTABLE, 5, 4, S("rotateLockOnTargetTrigger")), ABC(TEST, 5, 0, 1), ("jmp", "cause"),
                  ABC(GETTABLE, 5, 4, S("quickThrowMyPokeButtonTrigger")), ABC(TEST, 5, 0, 1), ("jmp", "cause"),
                  ABC(GETTABLE, 5, 3, S("m_LockOnSensor")), ABC(TEST, 5, 0, 0), ("jmp", "nolock"),
                  ABC(12, 5, 5, S("__haxe_export_IsLockOn")), ABC(CALL, 5, 2, 2), ABC(TEST, 5, 0, 1), ("jmp", "cause"),   # locked on: fed while the lock lasts
                  ("label", "nolock"),
                  ] + tc(5) + [ABC(GETTABLE, 5, 5, S("IsAim")), ABC(CALL, 5, 1, 2), ABC(TEST, 5, 0, 1), ("jmp", "cause"),   # the aim camera still up: fed until the control has let it go
                  ABC(GETTABLE, 5, 3, S("m_Phase")), ABC(GETTABLE, 5, 5, K + I(1)),
                  ABC(GETTABUP, 6, 1, S("state")), ABC(GETTABLE, 6, 6, S("throw_sub")), ABC(GETTABLE, 6, 6, S("ThrowControlPhase")), ABC(GETTABLE, 6, 6, S("kIdle")), ABC(GETTABLE, 6, 6, K + I(1)),
                  ABC(EQ, 1, 5, 6), ("jmp", "keep"),
                  ("label", "cause"), ABC(8, 1, S("rtKeep"), K + I(90)), ("jmp", "feed"),      # SETTABUP: fed for 90 more updates after the last cause, so the control lets the
                  ("label", "keep"), ABC(GETTABUP, 5, 1, S("rtKeep")), ABC(TEST, 5, 0, 0), ("jmp", "end"),   # aim camera go (without them it stayed at the rider's shoulder until Wyrdeer moved)
                  ABC(32, 0, K + I(0), 5), ("jmp", "end"), ABC(14, 5, 5, K + I(1)), ABC(8, 1, S("rtKeep"), 5),   # LT 0 < keep; SUB; SETTABUP
                  ("label", "feed"),
                  ABC(MOVE, 1, 3, 0),
                  ABC(GETTABLE, 2, 1, S("m_ThrowAnim")),
                  ABC(GETTABLE, 3, 1, S("m_StateContext")), ABC(TEST, 3, 0, 0), ("jmp", "end"),
])
# The Wyrdeer-only mark belongs to this call, including its release phase. Keep
# control and ThrowAnim in r1/r2 BELOW pcall at r4: Lua callees overwrite slots
# above their call base. Always clear both marks, then propagate any error to
# the game's outer pcall. A failed update must not suppress walking on foot.
c.extend([
    ABC(3, 4, 1, 0), ABC(10, 1, S("rtRide"), 4), ABC(10, 2, S("rtRide"), 4),
    ABC(GETTABUP, 4, 3, S("_G")), ABC(GETTABLE, 4, 4, S("pcall")),
] + tc(5) + [
    ABC(GETTABLE, 5, 5, S("PreUpdate")), ABx(LOADK, 6, I(8)), ABC(MOVE, 7, 3, 0),
    ABC(CALL, 4, 4, 3),
    ABC(3, 6, 0, 0), ABC(10, 1, S("rtRide"), 6), ABC(10, 2, S("rtRide"), 6),
    ABC(TEST, 4, 0, 1), ("jmp", "updated"),
    ABC(GETTABUP, 6, 3, S("_G")), ABC(GETTABLE, 6, 6, S("error")),
    ABC(MOVE, 7, 5, 0), ABx(LOADK, 8, I(0)), ABC(CALL, 6, 3, 1),
    ("label", "updated"),
])
c.extend(mark(3))
if os.environ.get("RT_DEBUG") == "1":   # a value a memory scan can find (dbgscan): 123456789000 + 1 (throw button held) + 2 (ThrowControl.IsAim()) + 4 (throw button trigger), in <module>.dbgThrow
    def F(x):
        p.k.append((3, struct.pack("<d", x))); return K + len(p.k) - 1
    ADD, SETTABUP = 13, 8
    c.extend([ABx(LOADK, 1, F(123456789000.0) - K),
              ABC(GETTABUP, 2, 2, S("inputInfo")), ABC(GETTABLE, 2, 2, S("throwButtonHold")), ABC(TEST, 2, 0, 0), sBx(JMP, 0, 1), ABC(ADD, 1, 1, F(1.0)),
              ABC(GETTABUP, 2, 2, S("inputInfo")), ABC(GETTABLE, 2, 2, S("throwButtonTrigger")), ABC(TEST, 2, 0, 0), sBx(JMP, 0, 1), ABC(ADD, 1, 1, F(4.0))]
             + tc(2) + [ABC(GETTABLE, 2, 2, S("IsAim")), ABC(CALL, 2, 1, 2), ABC(TEST, 2, 0, 0), sBx(JMP, 0, 1), ABC(ADD, 1, 1, F(2.0)),
              ABC(SETTABUP, 1, S("dbgThrow"), 1)])
c.append(("label", "end"))
# Match Basculegion's aim-relative upper-body yaw and pitch, using APIs that
# actually exist on Wyrdeer's context and the cached player's ThrowAnim/camera.
# Every persistent value is below the lowest subsequent CALL base.
# r0 state return; r1 ride context; r2 player animator; r3 mount controller;
# r4 forward; r5 left; r6 up; r7 aim; r8 level aim; r9 yaw; r10 pitch.
# Helpers use r7+ before aim exists, then r8+, then r9+; setter r11.
if not os.environ.get("RT_NOUPPER"):
    assert len(parent.upvalues) == 4 and len(p.upvalues) == 5
    parent.upvalues.append((1, 14)); p.upvalues.append((0, 4)); UM = 5
    p.stack = max(p.stack, 15)
    SELF, SUB, UNM, LT = 12, 14, 25, 32
    def F(x):
        p.k.append((3, struct.pack("<d", x))); return len(p.k) - 1
    kneg, kone = F(-1.0), F(1.0)
    VE = lambda r: [ABC(GETTABUP, r, UM, S("math")), ABC(GETTABLE, r, r, S("_Vector3Extention")), ABC(GETTABLE, r, r, S("Vector3Extention_Impl_"))]
    setter = os.environ.get("RT_UPPER_METHOD", "UpdateUpperbodyYawPicth")
    assert setter in ("UpdateUpperbodyYawPicth", "SetUpperbodyYawPitch")
    c.extend([
        ABC(GETUPVAL, 1, 2, 0),
        ABC(SELF, 2, 1, S("__haxe_export_IsCameraEnable")), ABC(CALL, 2, 2, 2),
        ABC(TEST, 2, 0, 0), ("jmp", "ret"),
        # The cached ThrowAnim gets this animator from the PLAYER context (main/616).
        # __haxe_export_GetPlayerAnimation exists only on RideBasuraoStateContext.
    ] + tc(2) + [
        ABC(GETTABLE, 2, 2, S("m_Impl")), ABC(TEST, 2, 0, 0), ("jmp", "ret"),
        ABC(GETTABLE, 2, 2, S("m_ThrowAnim")), ABC(TEST, 2, 0, 0), ("jmp", "ret"),
        ABC(GETTABLE, 2, 2, S("m_Anicon")), ABC(TEST, 2, 0, 0), ("jmp", "ret"),
        ABC(SELF, 3, 2, S("IsThrowDirectionEnable")), ABC(CALL, 3, 2, 2),
        ABC(TEST, 3, 0, 0), ("jmp", "reset"),
        ABC(SELF, 3, 1, S("__haxe_export_GetCharaController")), ABC(CALL, 3, 2, 2),
        ABC(SELF, 4, 3, S("GetForward")), ABC(CALL, 4, 2, 2),
        ABC(SELF, 5, 3, S("GetLeft")), ABC(CALL, 5, 2, 2),
        ABC(GETTABUP, 6, 3, S("Vector3")), ABC(GETTABLE, 6, 6, S("UnitY")), ABC(CALL, 6, 1, 2),
    ] + VE(7) + [
        ABC(GETTABLE, 7, 7, S("Create")),
        # Full (unlevelled) camera forward from the same chain main/649 uses:
        # ThrowCamera.m_Context:GetCameraTransformObject():GetLocalRotation():Rotate(UnitZ).
        # Keep Create in r7 pending; camera calls r8+, no persistent values above them.
    ] + tc(8) + [
        ABC(GETTABLE, 8, 8, S("m_Impl")), ABC(GETTABLE, 8, 8, S("m_ThrowCamera")),
        ABC(GETTABLE, 8, 8, S("m_Context")),
        ABC(SELF, 8, 8, S("__haxe_export_GetCameraTransformObject")), ABC(CALL, 8, 2, 2),
        ABC(SELF, 8, 8, S("GetLocalRotation")), ABC(CALL, 8, 2, 2),
        ABC(SELF, 8, 8, S("Rotate")),
        ABC(GETTABUP, 10, 3, S("Vector3")), ABC(GETTABLE, 10, 10, S("UnitZ")),
        ABC(CALL, 10, 1, 0), ABC(CALL, 8, 0, 0), ABC(CALL, 7, 0, 2),
    ] + VE(8) + [
        ABC(GETTABLE, 8, 8, S("mulf")), ABC(MOVE, 9, 7, 0), ABx(LOADK, 10, kneg),
        ABC(CALL, 8, 3, 2), ABC(MOVE, 7, 8, 0),
    ] + VE(8) + [
        ABC(GETTABLE, 8, 8, S("Create")), ABC(MOVE, 9, 7, 0), ABC(CALL, 8, 2, 2),
    ] + VE(9) + [
        ABC(GETTABLE, 9, 9, S("SetY")), ABC(MOVE, 10, 8, 0), ABx(LOADK, 11, I(0)), ABC(CALL, 9, 3, 1),
    ] + VE(9) + [
        ABC(GETTABLE, 9, 9, S("Normalize")), ABC(MOVE, 10, 8, 0), ABC(CALL, 9, 2, 1),
        ABC(SELF, 9, 4, S("Dot")), ABC(MOVE, 11, 8, 0), ABC(CALL, 9, 3, 2),
        # max(0, forward dot level-aim). LT A=0: negative skips JMP and loads 0.
        ABC(LT, 0, 9, K + I(0)), sBx(JMP, 0, 1), ABx(LOADK, 9, I(0)),
        ABC(SUB, 9, K + kone, 9),
        ABC(SELF, 10, 5, S("Dot")), ABC(MOVE, 12, 8, 0), ABC(CALL, 10, 3, 2),
        # sign = +1 for left dot level-aim > 0, -1 otherwise.
        ABC(LT, 1, K + I(0), 10), sBx(JMP, 0, 1), ABC(UNM, 9, 9, 0),
        ABC(SELF, 10, 6, S("Dot")), ABC(MOVE, 12, 7, 0), ABC(CALL, 10, 3, 2),
        ABC(SELF, 11, 2, S(setter)), ABC(MOVE, 13, 9, 0), ABC(MOVE, 14, 10, 0), ABC(CALL, 11, 4, 1),
    ] + ([ABx(LOADK, 11, F(123456789007.0)), ABC(8, 1, S("dbgThrow"), 11)] if os.environ.get("RT_UBMARK") else []) + [
        ("jmp", "ret"), ("label", "reset"),
        ABC(SELF, 3, 2, S("ResetUpperBodyYawPitch")), ABC(CALL, 3, 2, 1),
    ] + ([ABx(LOADK, 3, F(123456789008.0)), ABC(8, 1, S("dbgThrow"), 3)] if os.environ.get("RT_UBMARK") else []) + [
        ("label", "ret"),
    ])

c.extend([ABC(RETURN, 0, 2, 0), ABC(RETURN, 0, 1, 0)])
# labels
pos = {}; n = 0
for x in c:
    if isinstance(x, tuple) and x[0] == "label": pos[x[1]] = n
    else: n += 1
code = []
for x in c:
    if isinstance(x, tuple) and x[0] == "label": continue
    if isinstance(x, tuple): code.append(sBx(JMP, 0, pos[x[1]] - (len(code) + 1)))
    else: code.append(x)
assert max(i for i in ints.values()) < 256 and len(p.k) < 256
if p.lineinfo: p.lineinfo = (p.lineinfo + [p.lineinfo[-1]] * len(code))[:len(code)]
p.code = code; p.stack = max(p.stack, 4)
def insert(p, at, ins):   # ins before the instruction at `at`; jumps over the place keep their targets (a jump to `at` lands on ins)
    n = len(ins)
    for i, w in enumerate(p.code):
        if (w & 63) in (30, 39, 40, 42):   # JMP, FORLOOP, FORPREP, TFORLOOP
            t = i + 1 + ((w >> 14) - 131071); ni = i + (n if i >= at else 0); nt = t + (n if t > at else 0)
            p.code[i] = (w & 0x3fff) | ((nt - ni - 1 + 131071) << 14)
    p.code[at:at] = ins
    if p.lineinfo: p.lineinfo[at:at] = [p.lineinfo[min(at, len(p.lineinfo) - 1)]] * n
# The on-foot throw stance selects a strafe blend when move_front/move_left
# contain the mount's velocity. Clear those PLAYER animator parameters on entry
# to every scoped Wyrdeer throwing stance, without clearing the stance itself:
# the raised arm and release events remain active. Native rider-copy hooks in
# patches.py keep later locomotion updates from putting the strafe inputs back.
st = [(path, q) for path, q in L.walk(root) if q.np == 2 and len(q.code) == 5 and b"set_throwing_stance" in kstr(q)]
assert len(st) == 1
q = st[0][1]
def QK(t, value):
    q.k.append((t, value)); return len(q.k) - 1
qride = K + QK(4, b"rtRide")
qsetf = K + QK(4, b"SetF")
qfront = QK(4, b"move_front")
qleft = QK(4, b"move_left")
qzero = QK(3, struct.pack("<d", 0.0))
q.stack = max(q.stack, 6)
ins = [
    ABC(GETTABLE, 2, 0, qride), ABC(TEST, 2, 0, 0), 0,
    ABC(TEST, 1, 0, 0), 0,
    ABC(12, 2, 0, qsetf), ABx(LOADK, 4, qfront), ABx(LOADK, 5, qzero), ABC(CALL, 2, 4, 1),
    ABC(12, 2, 0, qsetf), ABx(LOADK, 4, qleft), ABx(LOADK, 5, qzero), ABC(CALL, 2, 4, 1),
]
ins[2] = sBx(JMP, 0, len(ins) - 3)
ins[4] = sBx(JMP, 0, len(ins) - 5)
insert(q, 0, ins)
print("SetThrowStance (%s): clears rider move_front/move_left only while scoped Wyrdeer throw stance is true" % st[0][0])
if os.environ.get("RT_ERRORS") or os.environ.get("RT_DEBUG") == "3":
    def PK(name):
        parent.k.append((4, name.encode())); return len(parent.k) - 1
    kt, kg, ke, kp = PK("tostring"), PK("_G"), PK("dbgErr"), PK("RTERR:")
    ins = [ABC(GETTABUP, 5, 0, K + kg), ABC(GETTABLE, 5, 5, K + kt), ABC(MOVE, 6, 4, 0), ABC(CALL, 5, 2, 2), ABx(LOADK, 6, kp), ABC(MOVE, 7, 5, 0), ABC(29, 6, 6, 7), ABC(8, 1, K + ke, 6)]
    parent.stack = max(parent.stack, 8)
    insert(parent, 4, [ABC(TEST, 3, 0, 1), sBx(JMP, 0, len(ins))] + ins)
open(sys.argv[2], "wb").write(L.write(hdr, root))
print("Wyrdeer pre-update wrapper %s: %d instructions, %d constants; feeds the throw control as state 8" % (path, len(code), len(p.k)))
