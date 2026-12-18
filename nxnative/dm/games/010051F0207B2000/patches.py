# Tomodachi Life: Living the Dream (010051F0207B2000): the rewriter's patches of this game's own builds. dm/tools/patch_nso.py loads every profile's patches.py and applies those of
# a module's NSO build ID; CUTS as described there ("Registered patches"). Patches of Nintendo SDK module builds are in dm/tools/sdk_patches.py
CUTS = {
  # 1.0.0 (v0) main. Model initialisation runs out of two kinds of fixed-size child heaps natively. A LowPriorityJobExecuter thread lazily builds a model view's material
  # blocks (main+0x328f00: 12 blocks x (0x28 + 2 x 0x80) + 0x40 = 0xe20 bytes) from the model's frame heap; the heap is exactly full, the allocator (main+0x1e6f40) returns
  # null and main+0x328f5c stores through it: SIGSEGV at 0x10 on the loading screen (Odin 3, 2026-11-14: at 2 s, or after about 2 minutes with core preemption on).
  # MacNativeGames' Tomodachi port (games/tomodachi/runtime/game_patches.c) ships the same three words for the same crash on the same build. Doubling only the first heap
  # moved the crash to a 32 KiB cloth model heap 37 s later (0x7550 used, head = tail): the second pair of sites
  '56bf85bd535413464cb75bb6c2683b67': [
    (0x580434, 'e02f1b32', 'e0331b32', 'MiiBodyBaseModel child heap: mov w0,#0x1ffe0 -> #0x3ffe0 (128 -> 256 KiB)'),
    (0x57b9fc, '03009052', '2300a052', 'cloth model child heap (first class): mov w3,#0x8000 -> #0x10000 (32 -> 64 KiB)'),
    (0x57ba70, '03009052', '2300a052', 'cloth model child heap (second class): mov w3,#0x8000 -> #0x10000 (32 -> 64 KiB)'),
  ],
}

from nso_asm import ADRP, B

def _cbzw(t, frm, to): return 0x34000000 | (((to - frm) // 4) & 0x7ffff) << 5 | t   # cbz wt, to

# 1.0.0 main: 60 fps (30 on the Switch), game time = real time. The engine is sead's GameFrameworkNx with its dynamic interval controller (a global at main+0x39687f0):
# main+0x28b2b8, called once a frame from the framework (main+0x28ae64, controller in x0, framework in x1), turns the last frame's time (framework +0x118) into a present
# interval clamped to [+0, +4] (the game's default setter main+0x1d2af84 sets 2..3; main+0x1d2af70 sets the floor, 1 in one mode), stores it at +0x40, 60 / interval at
# +0x50, and hands it to the framework (+0x88) and nvnWindowSetPresentInterval. The game steps by that interval, not by the rate: main+0x5e1be4 (once a frame) copies the
# controller's +0x40 into its frame object (+0x10, +0x18), passes interval / 60 s as the frame's step (main+0x5e2298), and writes the interval as a float that game code adds
# to its 60 Hz frame accumulators (main+0x36aae88, read at main+0x22e8e0; and an object at main+0x528e108 +0x48). So the frame step hands the host's step to both: the
# controller's interval (so +0x40, +0x50, the framework and the window agree with the hold) and the game time read, which counts the vsyncs stepped (state +0x30).
# The game supports intervals 1-4 itself (its debug setter main+0x1d2af7c clamps to them); the host's steps are 1-3 plus one while paying back
def frame_step(ctx):
    here, emit, fs_site, fs_put, ST = ctx.here, ctx.emit, ctx.site, ctx.put, ctx.state
    # the controller: just before 60 / interval (main+0x28b358 mov w8,#60; w20 = the interval it picked, stored at +0x40 next; x16 / x17 dead here)
    fs_site(0x28b358, '88078052')
    s = here(); emit(ADRP(16, here(), ST))
    emit(0xb9400211)                        # ldr w17,[x16]          target fps (0 = off)
    emit(_cbzw(17, here(), s + 0x18))       # cbz w17,out
    emit(0xb9402211)                        # ldr w17,[x16,#0x20]    step in vsyncs
    emit(_cbzw(17, here(), s + 0x18))       # cbz w17,out            not decided yet
    emit(0x2a1103f4)                        # mov w20,w17            the interval = the host's step
    assert here() == s + 0x18
    emit(0x52800788)                        # out: mov w8,#60 (the original)
    emit(B(here(), 0x28b35c))
    fs_put(0x28b358, [B(0x28b358, s)], "frame step: sead's interval controller takes the host's step as its interval (state page target fps; 0 = its own)")
    # the game's frame time: main+0x5e1c2c ldr w8,[x8,#0x40] (the controller's interval; x16 / x17 dead: calls before and after)
    fs_site(0x5e1c2c, '084140b9')
    t = here(); emit(0xb9404108)            # ldr w8,[x8,#0x40]      the original
    emit(ADRP(16, here(), ST))
    emit(0xb9400211)                        # ldr w17,[x16]
    emit(_cbzw(17, here(), t + 0x28))       # cbz w17,back
    emit(0xb9402211)                        # ldr w17,[x16,#0x20]
    emit(_cbzw(17, here(), t + 0x28))       # cbz w17,back
    emit(0x2a1103e8)                        # mov w8,w17             the step the game time takes
    emit(0xf9401a11)                        # ldr x17,[x16,#0x30]
    emit(0x8b080231)                        # add x17,x17,x8
    emit(0xf9001a11)                        # str x17,[x16,#0x30]    vsyncs stepped
    assert here() == t + 0x28
    emit(B(here(), 0x5e1c30))
    fs_put(0x5e1c2c, [B(0x5e1c2c, t)], "frame step: the frame's game time steps by the host's vsyncs, counted (state page target fps; 0 = the controller's interval)")

FRAME_STEP = {'56bf85bd535413464cb75bb6c2683b67': frame_step}

# How general each patch is and could be (dm/tools/docs_patches.py "Binding", listed in docs/agents/game-patches.md)
BINDING = [
    {'what': 'Mii body and cloth model child heaps doubled', 'now': 'build', 'goal': 'unreviewed', 'purpose': 'memory',
     'why': "the game's own fixed heap sizes; why a native run needs more than the Switch (a size or alignment the host answers larger) is not found yet",
     'checked': "original bytes asserted on 1.0.0 main, the only build on hand; the same three words as MacNativeGames' port of 1.0.0"},
    {'what': "frame step: sead's interval controller and the frame's game time take the host's step (FRAME_STEP)", 'now': 'build', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own interval controller and frame-time read; nso_fnmap could carry both sites to 1.0.4's main, which is not on hand",
     'checked': 'disassembly of 1.0.0 main: the controller (main+0x28b2b8), its setters, and the frame-time read (main+0x5e1be4) and its consumers'},
]
