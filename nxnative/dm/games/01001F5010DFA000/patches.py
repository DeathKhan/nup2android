# Pokémon Legends: Arceus (01001F5010DFA000): the rewriter's patches of this game's own builds. dm/tools/patch_nso.py loads every profile's patches.py; MATCH_CUTS as described there
# ("Registered patches"). Patches of Nintendo SDK module builds are in dm/tools/sdk_patches.py
import struct
from nso_asm import ADRP, B, BL

# 60 fps (30 on the Switch) on 1.1.1 (v262144) main, with game time at real time. Two things hold the game at 30, and the stubs move both to the host's frame step:
# - The present interval. The start-up code builds the display's settings on the stack (main+0x277d7xx) and hands them to the display setup (main+0x29d6a64 → main+0x2aa24c4),
#   which sets the window's present interval to that word + 1 (main+0x2aa2788). The word is 1: interval 2. The first stub makes it 0 (interval 1) when the state page's target is
#   not 0, read once at start-up (the loader writes the target before the game runs); at target 0 it stays 1, the Switch's 30
# - The frame period. The game steps its time by a stored period, not by the clock: the frame-time object's constructor (main+0x277bda4) stores 33,333,334 ns in four {0, ns} pairs
#   (object +0x78 to +0xb0), and its interface at +0x70 (vtable main+0x4171538) reads and sets them: [0] main+0x278303c returns the address of pair idx, [1] main+0x2783048 sets
#   a pair from the table {16,666,667, 33,333,334} at main+0x397e8d0, [2] main+0x277bef4 sets a pair's ns. With interval 1 alone a frame shown every vsync still stepped 1/30 s and
#   the game ran at double speed (Odin 3, Adreno 830, 2026-11-10; with the period at 16,666,667 ns, 60 fps ran at normal speed and 30 fps at half). The stub in the getter stores
#   the host's step (the vsyncs the frame stays on screen, state page +0x20) times 16,666,667 ns in the pair asked for, before the caller reads it: 60 fps steps 1/60 s, 30 fps
#   (target 30, heat, a movie, late frames) 1/30 s. The getter is in this vtable only (no other reference in main). Before the host has decided a step, and at target 0, the
#   stored period stays
# The third stub counts the vsyncs stepped where the scene update reads the period (main+0x279a6f4), for the host's game time log. x16 and x17: unused from main+0x277d838 to the
# bl at main+0x277d84c; dead in a function entered through blr (the getter); x8 at main+0x279a6f4 is set by the next instruction
def frame_step(ctx):
    here, emit, fs_site, fs_put, FS_STATE_OFF = ctx.here, ctx.emit, ctx.site, ctx.put, ctx.state
    fs_site(0x277d838, '280080d2')
    start = here(); emit(ADRP(16, here(), FS_STATE_OFF))
    for w in (0xb9400211,   # ldr w17,[x16]          target fps (float bits; 0 = off)
              0xd2800028,   # mov x8,#1              (original) interval 2
              0x34000051,   # cbz w17,back (+2)
              0xd2800008):  # mov x8,#0              interval 1
        emit(w)
    emit(B(here(), 0x277d83c))                                       # back: movk x8,#2,lsl #48
    fs_put(0x277d838, [B(0x277d838, start)], 'frame step: display settings, present interval 1 with a target fps (state page; 0 = the game\'s interval 2)')
    fs_site(0x278303c, '08d0218b00210091c0035fd6')
    start = here(); emit(0x8b21d008)                                 # add x8,x0,w1,sxtw #4   (original)
    emit(ADRP(16, here(), FS_STATE_OFF))
    for w in (0xb9400211,   # ldr w17,[x16]          target fps
              0x340000f1,   # cbz w17,back (+7)
              0xb9402211,   # ldr w17,[x16,#0x20]    step in vsyncs
              0x340000b1,   # cbz w17,back (+5)      not decided yet
              0x528a0570,   # mov w16,#0x502b
              0x72a01fd0,   # movk w16,#0xfe,lsl #16 16,666,667 ns
              0x9bb07e31,   # umull x17,w17,w16
              0xf9000911):  # str x17,[x8,#0x10]     the pair's ns
        emit(w)
    emit(B(here(), 0x2783040))                                       # back: add x0,x8,#8; ret
    fs_put(0x278303c, [B(0x278303c, start)], 'frame step: the frame period read is the host\'s vsyncs × 16,666,667 ns (state page target fps; 0 = the stored period)')
    fs_site(0x279a6f4, '000440fd')
    start = here(); emit(ADRP(16, here(), FS_STATE_OFF))
    # A satchel the host asks the field to place now (state page +0x238: its item id; hle_satchel.c, after the player faints): the field's satchel spawner (main+0x1e787cc, run by
    # the field's setup at main+0x18791d0, whose object the capture stub keeps at +0x230) runs here once with +0x23c set, and the filter stub in it keeps that satchel only
    stub_words(TRIGGER_WORDS)
    # The save's lost-and-found block and player status block for the host (state page +0x200, +0x208; hle_satchel.c: the player's own lost satchel, found again offline).
    # The save data object is the static the game's own accessors read (main+0x2688704: [[main+0x4279560]] then +0x2a8; main+0x1048cdc: +0x268); 0 until it is constructed
    emit(ADRP(17, here(), 0x4279000))
    for w in (0xf942b231,   # ldr x17,[x17,#0x560]   the static's address
              0xf9400231,   # ldr x17,[x17]          the save data object
              0xb40000b1,   # cbz x17,none (+5)
              0xf9415628,   # ldr x8,[x17,#0x2a8]    lost-and-found block
              0xf9010208,   # str x8,[x16,#0x200]
              0xf9413628,   # ldr x8,[x17,#0x268]    player status block
              0xf9010608):  # str x8,[x16,#0x208]
        emit(w)
    for w in (0xb9400211,   # none: ldr w17,[x16]
              0x340000d1,   # cbz w17,orig (+6)
              0xb9402211,   # ldr w17,[x16,#0x20]
              0x34000091,   # cbz w17,orig (+4)
              0xf9401a08,   # ldr x8,[x16,#0x30]
              0x8b110108,   # add x8,x8,x17
              0xf9001a08):  # str x8,[x16,#0x30]     vsyncs stepped
        emit(w)
    emit(0xfd400400); emit(B(here(), 0x279a6f8))                     # orig: ldr d0,[x0,#8]; back
    fs_put(0x279a6f4, [B(0x279a6f4, start)], 'frame step: counts the vsyncs the scene update steps; hands the host the save\'s lost-and-found and player status blocks (state page +0x200, +0x208)')
    # Code that does not read the frame period: it builds 1/30 s in a register (mov wN,#0x8889; movk wN,#0x3d08,lsl #16) and steps by it once a frame. At 60 fps that code ran at
    # double speed while the rest of the game ran at real time: the Poké Ball's throw and the capture sequence played too fast (Odin 3, 2026-11-13). Each site listed loads the host's
    # step in seconds instead (state page +0x2c, hle.h), and the game's 1/30 while that is 0. The stub uses the site's own register only (no flags: main+0x2795230 sits between a cmp
    # and its fcsel). Sites: timers that add 1/30 a frame; velocity × 1/30 and the step handed to update functions in the thrown-object code (main+0x198xxxx to main+0x1a1xxxx,
    # main+0x1b4xxxx, main+0x257xxxx) and its helpers (main+0x17177b4, main+0x1728054); the function that returns 1/30 (main+0x1983760); the update that takes 1/30 unless its
    # object's flag at +0x150 is set (main+0x2795230). Left alone: frames ↔ seconds conversions (main+0x8eedb4, main+0x191d2b8) and the defaults stored into objects
    # (main+0x2f3e8c4, main+0x3002a04, main+0x301439c, main+0x3014d24), which are not known to be a frame's step. The 1/60 constants (4 sites) are not a frame's step on the Switch
    for off in STEP_30:
        d = 22 if off == 0x1a0f498 else 8; mov, movk = 0x52911120 | d, 0x72a7a100 | d   # mov wD,#0x8889; movk wD,#0x3d08,lsl #16
        fs_site(off, struct.pack('<II', mov, movk).hex())
        start = here(); emit(ADRP(d, here(), FS_STATE_OFF))
        for w in (0xb9402c00 | d << 5 | d,   # ldr wD,[xD,#0x2c]    the host's step in seconds (float bits)
                  0x35000060 | d,            # cbnz wD,back (+3)
                  mov, movk):                # none: the game's 1/30
            emit(w)
        emit(B(here(), off + 8))
        fs_put(off, [B(off, start)], 'frame step: a constant 1/30 s step is the host\'s step in seconds (state page +0x2c; 0 = the constant)')
    # The same step with a sign or a factor (found 2026-11-13 after the throw and the evolution still ran at double speed with the sites above): −1/30 (movk #0xbd08: gravity × −1/30
    # added to a thrown object's vertical speed at main+0x1984a70, main+0x198da8c, main+0x1a158c8, main+0xafbbc4 and main+0x25ac3d8; count-down timers at the others), ±1/15
    # (#0x3d88, #0xbd88: a value moved towards its goal by k/15 a frame, main+0x1e5c5xx) and 1/60 (#0x3c88: a timer that adds 1/60 a frame at main+0x1d49838). The host's step's
    # float bits get the sign bit (eor) or one exponent step (add / sub 0x00800000: × 2, × 0.5); no flags
    for off, d, hi in STEP_30K:
        mov, movk = 0x52911120 | d, 0x72a00000 | hi << 5 | d
        ops = ([0x11600000 | d << 5 | d] if hi & 0x7fff == 0x3d88 else [0x51600000 | d << 5 | d] if hi & 0x7fff == 0x3c88 else []) + ([0x52010000 | d << 5 | d] if hi & 0x8000 else [])
        fs_site(off, struct.pack('<II', mov, movk).hex())
        start = here(); emit(ADRP(d, here(), FS_STATE_OFF))
        emit(0xb9402c00 | d << 5 | d)                # ldr wD,[xD,#0x2c]
        emit(0x34000000 | (len(ops) + 2) << 5 | d)   # cbz wD,const
        for w in ops: emit(w)                        # add / sub wD,wD,#0x800,lsl #12; eor wD,wD,#0x80000000
        emit(B(here(), off + 8))
        emit(mov); emit(movk); emit(B(here(), off + 8))   # const: the game's value
        fs_put(off, [B(off, start)], 'frame step: a constant %s1/%d s step is the host\'s step in seconds with that sign and factor (state page +0x2c; 0 = the constant)'
               % ('−' if hi & 0x8000 else '', {0x3d08: 30, 0x3d88: 15, 0x3c88: 60}[hi & 0x7fff]))
    # Sequences that count frames. The game counts 30 fps frames in thousands of places (4,881 integer counters and 415 float ones in 1.1.1's main), and two players of authored
    # sequences step one frame an update whatever the period (the battle effect player now steps in real time, above): the battle effect sequence player (vtable main+0x40d3340; its advance at main+0x9dc3e0 adds the step at +0xf0, a
    # constant 1.0, to the frame at +0xe8, and its commands compare whole frames) and the demo system (evolution, capture and event demos). Both ran at
    # double speed at 60 fps; both now step in real time (the battle effect player above, the demo timeline below), and nothing asks the host for 30 fps any more. While one plays, its stub writes 1 to the state page +0x38 every update, and the host holds 30 fps while marks keep arriving (hle_nvn.c
    # guest_hold30), the rate the sequences were authored for. The demo mark is in the demo manager's "finished?" poll (main+0x148ff9c, called every update by the five tasks
    # that wait for a demo: main+0x115e138, 0x1290820, 0x13cf5c4, 0x13e0ec8, 0x148d854) while the manager's state at +0x6d8 is 5 or more (started).
    # The battle effect player now steps in real time: its step (+0xf0, 1.0 a 30 fps frame) times the host's step in 30 fps frames (state page +0x2c × 30, rounded to quarters so
    # the frame passes every whole value: 0.5 at 60 fps, 1 at 30); with no host step the game's 1.0. Its commands compare the frame with whole frames, which half steps still meet.
    # (Before: a mark at +0x38 held the whole game at 30 fps while an effect played.) s16, s17 and x8 are free there
    fs_site(0x9dc3e0, '62f240bd')
    start = here(); stub_words(BATTLE_WORDS)
    fs_put(0x9dc3e0, [B(0x9dc3e0, start)], 'frame step: a battle effect sequence steps by the host\'s step in 30 fps frames (state page +0x2c)')
    # Camera interpolations (the event cameras' moves, EventCameraMove's CameraInterpolationParameter: the scripts set addRate = 1 / frames, rate 0): the update at main+0x18e04f4
    # adds the step at +0x3b8 to the progress at +0x3b0 once an update (divided by the length at +0x3b4 when it has one) and eases the camera between the two positions at +0x390.
    # At 60 fps every scripted camera move took half its time. The step now is times the host's step in 30 fps frames, rounded to quarters as for the battle effects (0.5 at
    # 60 fps, 1 at 30); with no host step the game's. x8 (loaded again at main+0x18e051c), s3 and s4 (first written after) are free there; s0 is overwritten at main+0x18e050c
    fs_site(0x18e0500, '0228221e')
    start = here(); emit(ADRP(8, here(), FS_STATE_OFF))
    for w in (0xbd402d03,   # ldr s3,[x8,#0x2c]      the host's step in seconds
              0x1e202068,   # fcmp s3,#0.0
              0x54000100,   # b.eq game (+8)
              0x52a85e08,   # mov w8,#0x42f00000     120
              0x1e270104,   # fmov s4,w8
              0x1e240863,   # fmul s3,s3,s4
              0x1e264063,   # frinta s3,s3
              0x1e2a1004,   # fmov s4,#0.25          quarters of a 30 fps frame
              0x1e240863,   # fmul s3,s3,s4
              0x1e230800,   # fmul s0,s0,s3
              0x1e222802):  # game: fadd s2,s0,s2
        emit(w)
    emit(B(here(), 0x18e0504))
    fs_put(0x18e0500, [B(0x18e0500, start)], 'frame step: a camera interpolation steps by the host\'s step in 30 fps frames (state page +0x2c)')
    # The event camera's moves (the scripts' Global.GetCameraManager():EventCameraMove(parameter), 680 event scripts: CameraInterpolationParameter, type +0xc0, addRate +0xc4
    # = 1 / frames, frame +0xc8, rate +0xcc; the binding main+0x17fb774 hands it to main+0x19b24ec, which keeps it at the camera component's +0x3f0). The component's update
    # (main+0x19b2174) adds addRate (+0x4b4) to rate (+0x4bc) once an update and ends the move at 1: at 60 fps every scripted event camera move took half its time. addRate now is
    # times the host's step in 30 fps frames, rounded to quarters (0.5 at 60 fps, 1 at 30); with no host step the game's. x10, s16 and s17 are free there (x8 is set at
    # main+0x19b218c; nothing reads x10, s16 or s17 before a write or a call)
    fs_site(0x19b2184, '0028211e')
    start = here(); emit(ADRP(10, here(), FS_STATE_OFF))
    for w in (0xbd402d50,   # ldr s16,[x10,#0x2c]    the host's step in seconds
              0x1e202208,   # fcmp s16,#0.0
              0x54000100,   # b.eq game (+8)
              0x52a85e0a,   # mov w10,#0x42f00000    120
              0x1e270151,   # fmov s17,w10
              0x1e310a10,   # fmul s16,s16,s17
              0x1e264210,   # frinta s16,s16
              0x1e2a1011,   # fmov s17,#0.25         quarters of a 30 fps frame
              0x1e310a10,   # fmul s16,s16,s17
              0x1e300800,   # fmul s0,s0,s16
              0x1e212800):  # game: fadd s0,s0,s1
        emit(w)
    emit(B(here(), 0x19b2188))
    fs_put(0x19b2184, [B(0x19b2184, start)], 'frame step: an event camera move steps by the host\'s step in 30 fps frames (state page +0x2c)')
    # The map's cursor (the map screen's update at main+0x120f41c, the object's position at +0xd60/+0xd64): every update it adds the stick times the speed at +0xd70 to the
    # position, and two counters of updates held (+0xd7c, then +0xd78 in the faster states at +0xd74) switch to a faster speed after 9 each. At 60 fps the cursor went
    # twice as far in a hold and sped up twice as soon (Odin 3, 2026-11-16: 238 px in a 0.2 s hold at 60 fps, 110 at 30). The speed now is times the host's step in 30 fps
    # frames (rounded to quarters: 0.5 at 60 fps, 1 at 30) and the counters add the host's tick (state page +0x214: 1 once per 1/30 s stepped) instead of 1. x9 is free at
    # all three (loaded again at main+0x120f444; not read after main+0x120f504 and main+0x120f464 before a write); s3 and s16 are free at main+0x120f464 (s3 is loaded
    # before its next read)
    for off in (0x120f440, 0x120f504):
        fs_site(off, '08050011')
        start = here(); emit(ADRP(9, here(), FS_STATE_OFF))
        emit(0xb9421529)   # ldr w9,[x9,#0x214]    the tick
        emit(0x0b090108)   # add w8,w8,w9
        emit(B(here(), off + 4))
        fs_put(off, [B(off, start)], 'frame step: a map cursor hold counter counts 30 fps frames (state page +0x214)')
    fs_site(0x120f464, '62724dbd')
    start = here(); emit(ADRP(9, here(), FS_STATE_OFF))
    for w in (0xbd4d7262,   # ldr s2,[x19,#0xd70]    the game's speed
              0xbd402d30,   # ldr s16,[x9,#0x2c]     the host's step in seconds
              0x1e202208,   # fcmp s16,#0.0
              0x54000100,   # b.eq done (+8)
              0x52a85e09,   # mov w9,#0x42f00000     120
              0x1e270123,   # fmov s3,w9
              0x1e230a10,   # fmul s16,s16,s3
              0x1e264210,   # frinta s16,s16
              0x1e2a1003,   # fmov s3,#0.25          quarters of a 30 fps frame
              0x1e230a10,   # fmul s16,s16,s3
              0x1e300842):  # fmul s2,s2,s16
        emit(w)
    emit(B(here(), 0x120f468))   # done
    fs_put(0x120f464, [B(0x120f464, start)], 'frame step: the map cursor moves by the host\'s step in 30 fps frames (state page +0x2c)')
    # Throwing from Wyrdeer's back (with the script's part, patch_ride_throw.py). When a ride starts, main+0x25bddfc compares the ride's type with 2 (Basculegion) and
    # sets bit 0 of the item bar's disable flags (ItemChangeView +0x708) for every other ride: the bar greys, the view reports no throwable selected (main+0x247cf08), and
    # the thrower component drops what it holds every update (main+0x1a8c4d4). Wyrdeer (type 0, read on the device at a mount) now counts as Basculegion does there.
    # The flags the compare sets feed the csel at main+0x25bde0c; nothing between reads or writes them
    fs_site(0x25bddfc, '1f090071')
    start = here()
    emit(0x7100091f)   # cmp w8,#2
    emit(0x7a401904)   # ccmp w8,#0,#4,ne    equal for 2 or 0
    emit(B(here(), 0x25bde00))
    fs_put(0x25bddfc, [B(0x25bddfc, start)], 'ride throw: Wyrdeer keeps the item bar and the held throwable, as Basculegion does')
    # Wyrdeer seated throws keep the stationary throw blend. Ride locomotion normally
    # copies move_front/move_left from mount to rider, selecting the on-foot strafe pose
    # when the port enables set_throwing_stance. Query the real graph bool (Lua writes it
    # directly), and change only the rider's copied blend inputs while Wyrdeer is ridden.
    for off, signature, original, parameter in (
        (0x251a668, '0180089108f801b90001271e', 0x91088001, 'move_front'),
        (0x251a770, '01600d91083003b90001271e', 0x910d6001, 'move_left'),
    ):
        fs_site(off, signature)
        start = here()
        for word in (
            0x91400409,   # add x9,x0,#0x1000
            0x3948c129,   # ldrb w9,[x9,#0x230]  player mounted
            0x34000169,   # cbz w9,original (+11)
            0xb9523409,   # ldr w9,[x0,#0x1234]  ride type
            0x35000129,   # cbnz w9,original (+9); Wyrdeer = 0
            0xa9be23e0,   # stp x0,x8,[sp,#-0x20]!
            0xf9000bfe,   # str x30,[sp,#0x10]
            0x913a8001,   # add x1,x0,#0xea0     set_throwing_stance key
        ):
            emit(word)
        emit(BL(here(), 0x195c060))
        for word in (
            0x36400040,   # tbz w0,#8,restore (+2)
            0xb9000bff,   # str wzr,[sp,#8]      copied float = 0
            0xf9400bfe,   # restore: ldr x30,[sp,#0x10]
            0xa8c223e0,   # ldp x0,x8,[sp],#0x20
            original,    # original: add x1,x0,#0x220 or #0x358
        ):
            emit(word)
        emit(B(here(), off + 4))
        fs_put(off, [B(off, start)],
               'ride throw: Wyrdeer rider uses stationary ' + parameter + ' while the real throwing stance is enabled')

    # The minigames' script (balloon races, throwing and the other timed challenges). bin/haxe/release/field/field_regident_script.blua runs each one as a Lua coroutine
    # (minigame.Update → CountDown, GameLoop, TimerUpdate) that the minigame object resumes once an update (main+0x1e3e034: the coroutine at +0x160, resumed at
    # main+0x1e3e074), and its clock is a script constant: MiniGameMain.DELTA_TIME = 1/30, taken off the start countdown and off the time limit once a resume. At 60 fps the
    # countdown and the limit ran out twice as fast (Odin 3, 2026-11-15: a race's timer at double speed). The stub resumes the coroutine once per 1/30 s of the host's steps
    # instead: it adds the step in seconds (state page +0x2c) to a sum at +0x210 and resumes when the sum reaches 1/32 s (a little under 1/30, for rounding), taking 1/30
    # off; a frame that owes more than one resume (20 fps) gets one and the rest is dropped. A skipped resume returns 0 (the caller only tests for 2, finished). With no
    # host step (+0x2c is 0) every update resumes, as on the Switch. x16, x17 and v16 to v19 are free at a call
    fs_site(0x1e3e074, '1b6cfe97')
    start = here(); emit(ADRP(16, here(), FS_STATE_OFF))
    for w in (0xbd402e10,   # ldr s16,[x16,#0x2c]    the host's step in seconds
              0x1e202208,   # fcmp s16,#0.0
              0x540001e0,   # b.eq resume (+15)      none: every update
              0xbd421211,   # ldr s17,[x16,#0x210]   the sum
              0x1e302a31,   # fadd s17,s17,s16
              0x52911131,   # mov w17,#0x8889
              0x72a7a111,   # movk w17,#0x3d08,lsl #16
              0x1e270232,   # fmov s18,w17           1/30
              0x52a7a011,   # mov w17,#0x3d000000
              0x1e270233,   # fmov s19,w17           1/32
              0x1e332220,   # fcmp s17,s19
              0x540000eb,   # b.lt skip (+7)
              0x1e323a31,   # fsub s17,s17,s18
              0x1e322220,   # fcmp s17,s18
              0x5400004b,   # b.lt store (+2)
              0x1e2703f1,   # fmov s17,wzr           more than one resume owed: dropped
              0xbd021211):  # store: str s17,[x16,#0x210]
        emit(w)
    emit(B(here(), 0x1dd90e0))                                       # resume: the coroutine's resume returns to main+0x1e3e078
    for w in (0xbd021211,   # skip: str s17,[x16,#0x210]
              0x52800000,   # mov w0,#0
              0xd65f03c0):  # ret
        emit(w)
    fs_put(0x1e3e074, [BL(0x1e3e074, start)], 'frame step: the minigame script is resumed once per 1/30 s of the host\'s steps (its clock is a script constant of 1/30 s a resume; state page +0x2c, +0x210)')
    # Frame counters (hle_fcount.c). The game also counts 30 fps frames in members it increments by one an update: frame_counters.tsv lists every in-place increment of a
    # 32-bit member in main (ldr wS,[xB,#o]; add wD,wS,#1; str wD,[xB,#o]; scan in the profile's README) and every float member stepped in place (fadd), one row a slot. A
    # stubbed increment counts a hit in its slot (state page +0x1000 + 2 x slot) for the host's audit, and, when the slot's mode byte is 1, adds the host's tick (+0x214: 1 once
    # per 1/30 s stepped, else 0) instead of 1. Which rows get a stub: those in frame_counters_on.tsv (the converted ones; their modes come from DM_FCOUNT_ON), or all of
    # them in an audit build (DM_PLA_COUNTERS=audit when the image is patched). A float row only counts hits. x16 and x17 are saved on the stack (rows that use them are
    # left out by the scan); no flags are touched
    import os
    gd = os.path.dirname(os.path.abspath(__file__)); rows = [l.split('\t') for l in open(os.path.join(gd, 'frame_counters.tsv')).read().split('\n') if l and l[0] != '#']
    audit = os.environ.get('DM_PLA_COUNTERS') == 'audit'
    on = set(int(t) for l in open(os.path.join(gd, 'frame_counters_on.tsv')) for t in l.split('#')[0].split()) if os.path.exists(os.path.join(gd, 'frame_counters_on.tsv')) else set()
    # the audit stubs the rows a static pass could not rule out (frame_counters_audit.tsv: loops, appends, array indexes and atomic counts left out)
    audit_rows = set(int(t) for l in open(os.path.join(gd, 'frame_counters_audit.tsv')) for t in l.split('#')[0].split()) if audit else set()
    # Timing fixes (timing_fixes.tsv, from the timing inventory below: the per-update sites that ran in play and count time). Each site's instruction runs in a stub with
    # x16/x17 (and s16) saved on the stack: tick rows use the host's 30 fps tick (state page +0x214) for the 1, scale rows multiply the step operand by the host's step in
    # 30 fps frames (+0x218), per30 rows load 30 / that factor (+0x21c) for 30.0. The host writes all three every present (hle_fcount.c); at 30 fps they are 1, 1 and 30, the
    # game's own values. Flags: subs keeps its compare; nothing after it in a stub touches the flags
    if os.environ.get('DM_PLA_COUNTERS') != 'inventory':
        for r in [l.split('\t') for l in open(os.path.join(gd, 'timing_fixes.tsv')).read().split('\n') if l and l[0] != '#']:
            off, kind, orig = int(r[0], 16), r[1], int(r[2], 16)
            fs_site(off, struct.pack('<I', orig).hex())
            start = here(); emit(0xa9be47f0)                               # stp x16,x17,[sp,#-32]!
            emit(ADRP(16, here(), FS_STATE_OFF))
            if kind.startswith('tickskip:'):   # a countdown that acts at exactly 0: a frame with no tick takes the "below 0" path (the instruction word after the site, then the target)
                _, tgt, extra = kind.split(':'); d, n = orig & 31, (orig >> 5) & 31; assert (orig >> 24) == 0x71 and 16 not in (d, n) and 17 not in (d, n), r
                emit(0xb9421611)                                           # ldr w17,[x16,#0x214]   the tick
                emit(0x34000000 | 4 << 5 | 17)                             # cbz w17,skip (+4)
                emit(0x6b110000 | n << 5 | d)                              # subs wD,wN,w17
                emit(0xa8c247f0); emit(B(here(), off + 4))                 # ldp x16,x17,[sp],#32; back
                emit(0xa8c247f0); emit(int(extra, 16)); emit(B(here(), int(tgt, 16)))   # skip: ldp; the next instruction; the skip target
                fs_put(off, [B(off, start)], 'frame step: ' + r[3]); continue
            if kind == 'tick':
                d, n = orig & 31, (orig >> 5) & 31; assert (orig & 0x9ffffc00) == 0x11000400 and 16 not in (d, n) and 17 not in (d, n) and 31 not in (d, n), r
                emit(0xb9421611)                                           # ldr w17,[x16,#0x214]   the tick
                emit({0x11: 0x0b110000, 0x31: 0x2b110000, 0x51: 0x4b110000, 0x71: 0x6b110000}[orig >> 24] | n << 5 | d)   # add/adds/sub/subs wD,wN,w17
            elif kind.startswith('scale'):
                k = int(kind[5:]); d, n, m = orig & 31, (orig >> 5) & 31, (orig >> 16) & 31
                assert (orig & 0xffe0ec00) == 0x1e202800 and 16 not in (d, n, m) and k in (n, m), r
                emit(0xbd0013f0)                                           # str s16,[sp,#16]
                emit(0xbd421a10)                                           # ldr s16,[x16,#0x218]   the factor
                emit(0x1e300810 | k << 5)                                  # fmul s16,sK,s16
                emit((orig & ~(31 << (5 if n == k else 16))) | 16 << (5 if n == k else 16))   # the add/sub with s16 for sK
                emit(0xbd4013f0)                                           # ldr s16,[sp,#16]
            elif kind == 'per30':
                d = orig & 31; assert (orig & 0xffffffe0) == 0x1e27d000, r
                emit(0xbd421e00 | d)                                       # ldr sD,[x16,#0x21c]    30 / the factor
            else: raise AssertionError(r)
            emit(0xa8c247f0); emit(B(here(), off + 4))                     # ldp x16,x17,[sp],#32; back
            fs_put(off, [B(off, start)], 'frame step: ' + r[3])
    # The timing inventory (DM_PLA_COUNTERS=inventory, 2026-11-16): instead of the rows above, every site of timing_inventory.tsv (inventory.py's per-update patterns:
    # increments, countdowns, steps by a constant or by another field, time constants) gets a stub that counts its hits in its row's slot and then runs the site's own
    # instruction; the host logs which slots run every update. Only for finding what still counts updates; nothing is converted
    if os.environ.get('DM_PLA_COUNTERS') == 'inventory':
        inv = [l.split('\t') for l in open(os.path.join(gd, 'timing_inventory.tsv')).read().split('\n') if l and l[0] != '#']
        done = skipped = 0
        for slot, r in enumerate(inv):
            off = int(r[0], 16); orig = int(r[3], 16)
            if (orig & 0x1f000000) == 0x10000000 or (orig & 0x3b000000) == 0x18000000 or (orig & 0x7c000000) == 0x14000000 or (orig & 0x7e000000) == 0x34000000 \
               or (orig & 0xff000010) == 0x54000000 or (orig & 0x7e000000) == 0x36000000:   # pc-relative: adr(p), literal loads, branches
                skipped += 1; continue
            try: fs_site(off, struct.pack('<I', orig).hex())
            except AssertionError: skipped += 1; continue
            so = 0x1000 + 2 * slot; pg, o = so & ~0xfff, so & 0xfff
            start = here(); emit(0xa9bf47f0)                             # stp x16,x17,[sp,#-16]!
            emit(ADRP(16, here(), FS_STATE_OFF + pg))
            emit(0x39400211 | o << 10); emit(0x11000631); emit(0x39000211 | o << 10)   # ldrb w17,[x16,#o]; add w17,w17,#1; strb w17,[x16,#o]   hits
            emit(0xa8c147f0)                                             # ldp x16,x17,[sp],#16
            emit(orig); emit(B(here(), off + 4))                         # the site's instruction; back
            fs_put(off, [B(off, start)], 'timing inventory %d: counts its hits' % slot); done += 1
        print('timing inventory: %d stubs, %d sites left out (pc-relative or a rewrite site)' % (done, skipped))
        rows = []
    done = skipped = 0
    for slot, (off, kind, d, s_) in enumerate(rows):
        if (slot not in audit_rows if audit else slot not in on): continue
        off, d, s_ = int(off, 16), int(d), int(s_); word = struct.unpack_from('<I', ctx.image, off)[0] if hasattr(ctx, 'image') else None
        orig = (0x11000400 | s_ << 5 | d) if kind == 'int' else int(d)
        try: fs_site(off, struct.pack('<I', orig).hex())
        except AssertionError: skipped += 1; continue
        so = 0x1000 + 2 * slot; pg, o = so & ~0xfff, so & 0xfff
        start = here(); emit(0xa9bf47f0)                             # stp x16,x17,[sp,#-16]!
        emit(ADRP(16, here(), FS_STATE_OFF + pg))
        emit(0x39400211 | o << 10); emit(0x11000631); emit(0x39000211 | o << 10)   # ldrb w17,[x16,#o]; add w17,w17,#1; strb w17,[x16,#o]   hits
        if kind == 'int':
            emit(0x39400211 | (o + 1) << 10)                         # ldrb w17,[x16,#o+1]    mode
            emit(0x340000b1)                                         # cbz w17,orig (+5)
            emit(ADRP(16, here(), FS_STATE_OFF)); emit(0xb9421611)   # ldr w17,[x16,#0x214]   the tick
            emit(0x0b110000 | s_ << 5 | d)                           # add wD,wS,w17
            emit(B(here(), here() + 8))
        emit(orig)                                                   # orig
        emit(0xa8c147f0); emit(B(here(), off + 4))                   # ldp x16,x17,[sp],#16; back
        fs_put(off, [B(off, start)], 'frame counter %d: counts its hits; mode 1 adds the host\'s 30 fps tick' % slot); done += 1
    if done or skipped: print('frame counters: %d stubs, %d rows left out (a rewrite site)' % (done, skipped))

    # The demo timeline (evolution and the other sequence demos). The demo instance's update (main+0x14582xx, and its two siblings at main+0x145e2xx / main+0x145e5xx, called
    # by the task system every update) adds 2 to the timeline at [instance+0x3b0]+0x7ec once an update while nothing is pending: the timeline counts sixtieths of a second
    # and the game assumed 30 updates a second. At 60 fps the whole demo (camera, cuts, effects, the end) played at double speed (Odin 3, 2026-11-16: an evolution took 8.4 s
    # from "Do it!" to "Congratulations" at 60 fps and 15.7 s at 30; found with a hardware write watchpoint on the timeline). Each site adds the host's step in sixtieths of
    # a second instead (state page +0x2c × 60, rounded: 1 at 60 fps, 2 at 30); with no host step the game's 2. x16, x17 and s16 are not used in these functions
    for off in (0x1458424, 0x145e234, 0x145e580):
        fs_site(off, '29090011')
        start = here(); emit(ADRP(16, here(), FS_STATE_OFF))
        for w in (0xbd402e10,   # ldr s16,[x16,#0x2c]    the host's step in seconds
                  0x1e202208,   # fcmp s16,#0.0
                  0x540000e0,   # b.eq game (+7)
                  0x52a84e11,   # mov w17,#0x42700000    60.0
                  0x1e270231,   # fmov s17,w17
                  0x1e310a10,   # fmul s16,s16,s17
                  0x1e200211,   # fcvtns w17,s16
                  0x0b110129):  # add w9,w9,w17
            emit(w)
        emit(B(here(), off + 4))
        emit(0x11000929); emit(B(here(), off + 4))                  # game: add w9,w9,#2
        fs_put(off, [B(off, start)], 'frame step: the demo timeline advances by the host\'s step in sixtieths of a second (state page +0x2c)')
    # The player's own lost satchel (hle_satchel.c). The host enters each drop into the save's table of satchels to find, under an id string "own-satchel-..." and with the
    # drop's id at +0xc of the copy. Three stubs:
    # - pickup (main+0x13689a4, after the field's satchel pickup main+0x268b7ec succeeded): a satchel whose id string starts "own-satc" puts its drop's items straight back:
    #   each stack into the satchel when it fits (the save's satchel block at +0x280: main+0xfdb41c fits, main+0xfdb1d8 adds, as a field pickup does), else into storage
    #   (the block at +0x238, main+0x101e0d0, where the Lost & Found menu puts returned items); then takes the drop back by id (main+0x2689a9c, as the menu does)
    # - capture (main+0x18791d0, the field setup's call of the satchel spawner main+0x1e787cc): keeps the spawner's object at the state page +0x230
    # - filter (main+0x1e78bd0, in the spawner, after it listed the area's satchels in the field): when the trigger runs the spawner (+0x23c set), only the satchel asked for
    #   (+0x238) is placed; a spawner run by the field's own setup clears the request (it places them all)
    # Registers: the pickup stub saves x23 to x28 and uses x8, x9 and the call-clobbered ones the function reloads; the capture stub runs where a bl was (x16 free); the filter
    # saves x9 to x12; flags are set again after each site
    fs_site(0x13689a4, '20fe0736')
    start = here(); stub_words(PICKUP_WORDS)
    fs_put(0x13689a4, [B(0x13689a4, start)], 'own lost satchel: picking up the player\'s own satchel puts its items back in the satchel, the rest in storage (hle_satchel.c)')
    fs_site(0x18791d0, struct.pack('<I', BL(0x18791d0, 0x1e787cc)).hex())
    start = here(); stub_words(CAPTURE_WORDS)
    fs_put(0x18791d0, [BL(0x18791d0, start)], 'own lost satchel: keeps the field\'s satchel spawner object (state page +0x230)')
    fs_site(0x1e78bd0, 'f56354a9')
    start = here(); stub_words(FILTER_WORDS)
    fs_put(0x1e78bd0, [B(0x1e78bd0, start)], 'own lost satchel: a spawner run asked for by the host places only the satchel asked for (state page +0x238, +0x23c)')

    # Optional Definitive Edition behavior, using this build's checked sites.
    # Intra-profile helpers share generated payloads and message hashes. Limit
    # their import search path to this call and restore the rewriter's afterwards.
    import importlib.util
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    try:
        for name in ("cutscene_patches", "evolution_result_patches", "credits_patches",
                     "favorites_patches", "research_shortcut_patches", "pasture_patches",
                     "controls_patches", "direct_travel_patches", "map_picker_patches"):
            spec = importlib.util.spec_from_file_location(
                "pla_" + name, Path(__file__).with_name(name + ".py"))
            assert spec is not None and spec.loader is not None
            helper = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(helper)
            helper.apply(ctx)
    finally:
        sys.path.pop(0)


STEP_30 = (0x13b339c, 0x167ff0c, 0x16832c0, 0x16832e4, 0x16836d0, 0x17177b4, 0x1728054, 0x1982930, 0x1983760, 0x198e020, 0x198ec6c, 0x1a0baf0, 0x1a0bee4, 0x1a0da20, 0x1a0eea0,
           0x1a0f304, 0x1a0f498, 0x1a0f55c, 0x1a17b10, 0x1a17f3c, 0x1a19104, 0x1a196c4, 0x1b48a48, 0x1b48a94, 0x1b49004, 0x1b493f4, 0x1d1b7cc, 0x1d5d684, 0x257ac30, 0x257c9f4,
           0x257ce38, 0x2795230, 0x29faf8c, 0x2af25f4)

STEP_30K = ((0xafbbc4, 8, 0xbd08), (0x1984a70, 8, 0xbd08), (0x198da8c, 8, 0xbd08), (0x1a0b3ac, 8, 0xbd08), (0x1a158c8, 8, 0xbd08), (0x1aab5a4, 8, 0xbd08), (0x1aab5d4, 8, 0xbd08),
            (0x1b47f5c, 8, 0xbd08), (0x1b47f94, 8, 0xbd08), (0x1b47fcc, 8, 0xbd08), (0x25ac3d8, 8, 0xbd08), (0x1e5c530, 9, 0xbd88), (0x1e5c588, 8, 0x3d88), (0x1e5c624, 9, 0x3d88),
            (0x1d49838, 8, 0x3c88))

FRAME_STEP = {'aee8f150dda1b5a838806e1a5ea6827a': frame_step}

# A workaround in the game's own code; the cause is open (the note's "Crash in the capture demo", GitHub issue #712). main+0x16e33ec reads a weak reference at this+0x88, locks it and
# then reads [result + 0x118] without checking the result. The capture demo task calls it once per ball (main+0x19d2368 from main+0x1ccf1a4). Null there was a data abort at
# main+0x16e34fc after 37 to 65 minutes of play. The reference is null from the object's constructor until the field setup's state 0x18 (main+0x1877a4c through main+0x16dde90), and the
# lock returns null for a dead object; which of the two the crashes are is unknown. The cuts return the function's empty result ({0, 0} through x20) on both, before it takes any reference.
# All 12 direct reads of the result (the ball's +0x810) null-check it.
#   main+0x16e33ec, 2672 bytes, in 1.1.1. The room is two of the function's five identical blocks (mov w23, wzr; b main+0x16e3a14) at main+0x16e3da4, whose two branches move to the
#   block at main+0x16e3d88. Taking the function's abort stub instead, as the issue's first form did, moves its callers to a stub in the next function, which a function match cannot hold.
capture = 'capture demo: the empty result when the weak reference at +0x88 is unset or dead'

# A data race in the game's own code (the note's "Title screen freeze"). The render job system's fork/join (1.1.1 main+0x2ac2460) hands two helper jobs to the other cores' render
# workers and counts each in a shared word (+0x138 of the join) with a plain ldr / add / str, outside the join's mutex (+0x118). Each helper subtracts one under that mutex when
# its share is done (main+0x2ac2f64, main+0x2ac3038), and the leader waits under it until the count is back to 1. A helper that subtracts between the leader's load and store
# of its second count loses one of the two updates: the count ends at 0 or 2, and the leader, the dispatcher waiting for it and the main thread wait for good. The picture stops,
# sound goes on (the idle title on a OnePlus Pad 3 at 60 fps). Each of the seven updates becomes one atomic add of +1 or -1 to the same word (stadd w9, [x8]; LSE,
# which every host CPU has: Android hosts are built for armv8.2-a+lse, Apple's from M1 and A13). x8 and x9 are free there: each update is followed by a call through a PLT stub.
#   main+0x2ac2460 (2576 bytes: both forks' counts and the leader's last subtraction), main+0x2ac2f64 (184) and main+0x2ac3038 (208, the helpers), in 1.1.1
join = 'fork/join count: each update one atomic add'
join_count = {'name': join, 'functions': [
    {'size': 2576, 'fingerprints': ['4bfde3d8cc52150dfb1f1213d6f68fa71afa200aba4463a8d0dea1f66e22f1ce'],
     'cuts': [
         # ldr w8, [x27, #0x138]; …; add w8, w8, #1; mov x0, xN; str w8, [x27, #0x138]  →  add x8, x27, #0x138; …; mov w9, #1; mov x0, xN; stadd w9, [x8]
         (124, '683b41b95423119108050011e00314aa683b01b9', '68e304915423119129008052e00314aa1f0129b8', join + ': the first fork, first helper (as 1.1.1 main+0x2ac24dc)'),
         (256, '683b41b908050011e00314aa683b01b9', '68e3049129008052e00314aa1f0129b8', join + ': the first fork, second helper (as 1.1.1 main+0x2ac2560)'),
         (1724, '683b41b99523119108050011e00315aa683b01b9', '68e304919523119129008052e00315aa1f0129b8', join + ': the second fork, first helper (as 1.1.1 main+0x2ac2b1c)'),
         (1856, '683b41b908050011e00315aa683b01b9', '68e3049129008052e00315aa1f0129b8', join + ': the second fork, second helper (as 1.1.1 main+0x2ac2ba0)'),
         # the leader's own last subtraction, under the mutex: sub w8, w8, #1  →  mov w9, #-1
         (2360, '683b41b908050051e00314aa683b01b9', '68e3049109008012e00314aa1f0129b8', join + ': the leader done (as 1.1.1 main+0x2ac2d98)'),
     ]},
    {'size': 184, 'fingerprints': ['c1ece3129d93d80ee325a36a72516d6ea32fa40503b15463f23cfa5f25503365'],
     'cuts': [(140, '883a41b90805005180220491883a01b9', '88e2049109008012802204911f0129b8', join + ': a helper done (as 1.1.1 main+0x2ac2ff0)')]},
    {'size': 208, 'fingerprints': ['14b35b021f36ae8a552c0d5008379f31be489592d82f5ad6de7393cdc001976b'],
     'cuts': [(164, '883a41b90805005180220491883a01b9', '88e2049109008012802204911f0129b8', join + ': a helper done (as 1.1.1 main+0x2ac30dc)')]},
]}
MATCH_CUTS = {'main': [
    {'name': capture, 'size': 2672, 'fingerprints': ['123f93c4fa74d68f6100dab6ec8310a5047b2b3535b72361b6e658e3e48d792e'],
     'cuts': [
         # stur xzr, [x29, #-0x60]  →  b the empty result
         (48, 'bf031af8', '64020014', capture + ': no reference at +0x88 (as 1.1.1 main+0x16e341c)'),
         # b main+0x16e3420  →  b the null check
         (1084, 'fefeff17', '5f010014', capture + ': after the lock (as 1.1.1 main+0x16e3828)'),
         # b.ne to the freed blocks  →  b.ne to the identical block at main+0x16e3d88
         (1480, '811f0054', 'a11e0054', capture + ': frees a duplicate block (as 1.1.1 main+0x16e39b4)'),
         (1552, '811d0054', '611c0054', capture + ': frees a duplicate block (as 1.1.1 main+0x16e39fc)'),
         # the null check: ldur x8, [x29, #-0x60]; cbnz x8, main+0x16e3420. The empty result: stp xzr, xzr, [x20]; b the epilogue at main+0x16e3cd0
         (2488, 'f7031f2a1bffff17f7031f2a19ffff17', 'a8035af8c8b3ffb59f7e00a9c8ffff17', capture + ': the null check and the empty result (as 1.1.1 main+0x16e3da4)'),
     ]},
    join_count,
]}

# How general each patch is and could be (dm/tools/docs_patches.py "Binding", listed in docs/agents/game-patches.md): what, its binding now, the loosest it could have (goal),
# purpose, why; blocked or kept: why the gap stays open (cannot close yet, or left open on purpose); checked: what was checked on game files (else a judgement)
BINDING = [
    {'what': 'Definitive Edition scene/evolution/credits skipping, favorites, research, pasture tools, confirmed field travel and mount/sprint controls',
     'now': 'build', 'goal': 'game', 'purpose': 'runtime',
     'why': "These change Arceus gameplay deliberately and use guarded 1.1.1 instruction sites, object layouts, menu action IDs and native lifecycles; no generic host rule supplies those semantics",
     'blocked': "Only 1.1.1 is mapped; another build needs disassembly, source-signature validation and lifecycle/device checks before these addresses or layouts can be reused",
     'checked': "Unicorn executes emitted hooks and selected stock routines, including full-record pasture swaps, research child activation, and scoped map lifecycle/unlock/confirmed-departure paths; Lua 5.3 checks script composition, required choices and fade recovery. Representative Odin checks cover scene/evolution/favorites behavior, party and pasture research, pasture operations, sprint/mount controls and direct field travel. See the game note's release matrix for exact tested compositions, evidence and current limits"},
    {'what': 'capture demo: the empty result when the weak reference at +0x88 is unset or dead', 'now': 'game', 'goal': 'game', 'purpose': 'runtime',
     'why': "the game's own function dereferences its own weak reference; no host service is on the path, so no host or engine rule can hold it. Whether another Game Freak game shares the function is unchecked",
     'checked': "function-matched on 1.1.1, the only build on hand: exactly one match, a boot to the field setup, and the patched function run on the module's own bytes in a small interpreter for both null paths. Issue #712's reporters ran the earlier cuts for about 7 hours with no crash; the path itself has not been reached with these cuts"},
    {'what': 'fork/join count: each update one atomic add', 'now': 'game', 'goal': 'game', 'purpose': 'runtime',
     'why': "a data race in the game's own render job system (a count updated outside its mutex on one side); no host service is on the path, and no host rule can make a plain load and store atomic. Whether Game Freak's other games share the functions is unchecked",
     'checked': "function-matched on 1.1.1, the only build on hand: each of the three functions matches once and the rewriter writes the seven cuts. On a OnePlus Pad 3 at the 60 fps default, idle at the title (the note's \"Title screen freeze\"): 0 of 20 starts froze, against 1 of 20 without the cuts; with a ~1 ms spin inside the leader's second count, 0 of 6 against 4 of 4"},
    {'what': 'present interval 2 → 1 with a target fps, and the frame period from the host\'s frame step', 'now': 'build', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own display settings word and frame-time object; MATCH_FRAME_STEP could carry the three stubs (the start-up function, the period getter and the scene update), not tried: 1.1.1 is the only build on hand"},
]

# Stub bodies assembled by clang from stubs.S (2026-11-16 session tools, gen.py); ('mark', name) entries are the branches and page addresses filled in where the stub lands
def stub_words(ws, _state=[None]):
    import inspect
    ctx = inspect.currentframe().f_back.f_locals
    here, emit, FS_STATE_OFF = ctx['here'], ctx['emit'], ctx['FS_STATE_OFF']
    marks = {'adrp8_save': lambda: ADRP(8, here(), 0x4279000), 'adrp16_state': lambda: ADRP(16, here(), FS_STATE_OFF),
             'b_pickup_back': lambda: B(here(), 0x13689a8), 'b_pickup_fail': lambda: B(here(), 0x1368968), 'bl_additem': lambda: BL(here(), 0x101e0d0),
             'bl_takeback': lambda: BL(here(), 0x2689a9c), 'bl_satchel_fits': lambda: BL(here(), 0xfdb41c), 'bl_satchel_add': lambda: BL(here(), 0xfdb1d8), 'b_spawner': lambda: B(here(), 0x1e787cc), 'bl_spawner': lambda: BL(here(), 0x1e787cc),
             'b_filter_back': lambda: B(here(), 0x1e78bd4), 'b_battle_back': lambda: B(here(), 0x9dc3e4)}
    for w in ws: emit(marks[w[1]]() if isinstance(w, tuple) else w)

PICKUP_WORDS = [0x360007c0, 0xf9400a88, 0xd28eede9, 0xf2a5adc9, 0xf2ce6c29, 0xf2ec6e89, 0xeb09011f, 0x540006c1, 0xa9bd63f7, 0xa9016bf9, 0xa90273fb, 0xb9400e97, 0x340005d7, ('mark', 'adrp8_save'), 0xf942b108, 0xf9400108, 0xb4000548, 0xf9415518, 0xf9411d19, 0xf941411c, 0xb40004d8, 0xb40004b9, 0xb400049c, 0x9101e31a, 0x5280029b, 0xb9400f49, 0x6b17013f, 0x54000061, 0x7940af49, 0x350000a9, 0x912c235a, 0x7100077b, 0x54ffff21, 0x14000019, 0x9101e358, 0x912a331b, 0x79400301, 0x79400702, 0x340001c1, 0x340001a2, 0xaa1c03e0, 0x12800003, ('mark', 'bl_satchel_fits'), 0x79400301, 0x79400702, 0x360000a0, 0xaa1c03e0, 0x12800003, ('mark', 'bl_satchel_add'), 0x14000003, 0xaa1903e0, ('mark', 'bl_additem'), 0x91001318, 0xeb1b031f, 0x54fffdc3, 0xaa1603e0, 0x2a1703e1, ('mark', 'bl_takeback'), 0xa94273fb, 0xa9416bf9, 0xa8c363f7, ('mark', 'b_pickup_back'), ('mark', 'b_pickup_fail')]
CAPTURE_WORDS = [('mark', 'adrp16_state'), 0xf9011a00, ('mark', 'b_spawner')]
FILTER_WORDS = [0xa95463f5, 0xa9be2be9, 0xa90133eb, ('mark', 'adrp16_state'), 0xb9423e11, 0x35000071, 0xb9023a1f, 0x14000013, 0xb9423a11, 0xaa1503e9, 0xeb18013f, 0x540000c2, 0xb940012a, 0x6b11015f, 0x540000a0, 0x9101e129, 0x17fffffa, 0xaa1503f8, 0x14000008, 0xd280000a, 0xf86a692b, 0xf82a6aab, 0x9100214a, 0xf101e15f, 0x54ffff83, 0x9101e2b8, 0xa94133eb, 0xa8c22be9, ('mark', 'b_filter_back')]
TRIGGER_WORDS = [0xb9423a11, 0x34000711, 0xf9411a11, 0xb40006d1, 0xd10883ff, 0xa90007e0, 0xa9010fe2, 0xa90217e4, 0xa9031fe6, 0xa90427e8, 0xa9052fea, 0xa90637ec, 0xa9073fee, 0xa90847f0, 0xa9097bf2, 0xad0507e0, 0xad060fe2, 0xad0717e4, 0xad081fe6, 0xad0947f0, 0xad0a4ff2, 0xad0b57f4, 0xad0c5ff6, 0xad0d67f8, 0xad0e6ffa, 0xad0f77fc, 0xad107ffe, 0x52800020, 0xb9023e00, 0xaa1103e0, ('mark', 'bl_spawner'), ('mark', 'adrp16_state'), 0xb9023e1f, 0xb9023a1f, 0xad507ffe, 0xad4f77fc, 0xad4e6ffa, 0xad4d67f8, 0xad4c5ff6, 0xad4b57f4, 0xad4a4ff2, 0xad4947f0, 0xad481fe6, 0xad4717e4, 0xad460fe2, 0xad4507e0, 0xa9497bf2, 0xa94847f0, 0xa9473fee, 0xa94637ec, 0xa9452fea, 0xa94427e8, 0xa9431fe6, 0xa94217e4, 0xa9410fe2, 0xa94007e0, 0x910883ff, 0xd503201f]
BATTLE_WORDS = [0xbd40f262, ('mark', 'adrp16_state'), 0xbd402e10, 0x1e202208, 0x54000100, 0x52a85e08, 0x1e270111, 0x1e310a10, 0x1e244210, 0x1e2a1011, 0x1e310a10, 0x1e300842, ('mark', 'b_battle_back')]
