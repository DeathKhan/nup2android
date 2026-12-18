# Animal Crossing: New Horizons (01006F8002326000): the rewriter's patches of this game's own builds. dm/tools/patch_nso.py loads every profile's patches.py and applies those of a module's NSO build
# ID (FRAME_STEP as described there, "Registered patches"). 3.0.3's FRAME_STEP only gives its main the state page that the screen shape stubs read (DM_SCREEN_ASPECT, as for
# Breath of the Wild); with DM_SCREEN_ASPECT unset the page stays zero and every stub runs the original instructions. 2.0.0's (frame_step_200, below) is the start of a 60 fps
# conversion: with no target fps (DM_FPS_TARGET unset, fps_target not in game.tsv) every stub runs the game's own instructions.
import struct
from nso_asm import ADRP, B

# Screen shape (DM_SCREEN_ASPECT, loader.c): a screen taller than 16:9 keeps the picture's width (1920) and takes the height of the screen's ratio (state +0x48, 1344 at 1.43), the
# layout space 1280 x 2/3 of it (+0x4c, 896; +0x50 the same as a float). The game's platform config (vtable main+0x47fa0e0, no RTTI) hands its sizes out three ways:
#   main+0x5c9b44 (vtable main+0x47f9c08) fills the graphics create arg: +0x60 the display size (the table main+0x4076728 of 960x540 .. 3840x2160 by the mode at [main+0x512e2e0]
#     when [main+0x5131900] is set, else 1920x1080), +0x20 1280x720
#   main+0x5cdce0 (slot 7) a static display size main+0x4b87524 (the same choice), main+0x5cdd88 (slot 8) a static 1280.0 x 720.0 (main+0x4b87538)
#   main+0x5cdcb8 (slot 3) another arg's +0x14: 1920x1080
# Each stub is one bit of the conversion site mask (+0x54, DM_SCREEN_ASPECT_SITES, all on by default); a height of 0 (16:9) leaves the original value. x16 / x17 are free at every site
_size_sites = [
    # (site, the stub's words after ADRP x16 (state), the last one the site's original instruction, reason)
    (0x5c9b80, [
        0xb9405611,   # ldr w17, [x16, #0x54]   sites
        0x360000d1,   # tbz w17, #0, orig
        0xb9404a11,   # ldr w17, [x16, #0x48]   the output's height (0 = 16:9)
        0x34000091,   # cbz w17, orig
        0x1b117d28,   # mul w8, w9, w17         height = width x the output's height / 1920 (each mode of the table: 960 → 672, 1280 → 896, 1920 → 1344)
        0x5280f011,   # mov w17, #1920
        0x1ad10908,   # udiv w8, w8, w17
        0x290c2029,   # orig: stp w9, w8, [x1, #0x60]
    ], 'graphics create arg +0x60: the display size in the screen\'s shape (bit 0)'),
    (0x5c9b94, [
        0xb9405611,   # ldr w17, [x16, #0x54]
        0x36080091,   # tbz w17, #1, orig
        0xb9404e11,   # ldr w17, [x16, #0x4c]   the layout height (0 = 16:9)
        0x34000051,   # cbz w17, orig
        0xb3607e28,   # bfi x8, x17, #32, #32   1280 x the layout height
        0xf9001028,   # orig: str x8, [x1, #0x20]
    ], 'graphics create arg +0x20: 1280 x the layout height (bit 1)'),
    (0x5cdd74, [
        0xb9405611,   # ldr w17, [x16, #0x54]
        0x361000d1,   # tbz w17, #2, orig
        0xb9404a11,   # ldr w17, [x16, #0x48]
        0x34000091,   # cbz w17, orig
        0x1b117d28,   # mul w8, w9, w17
        0x5280f011,   # mov w17, #1920
        0x1ad10908,   # udiv w8, w8, w17
        0x29002149,   # orig: stp w9, w8, [x10]
    ], 'platform config slot 7: the static display size in the screen\'s shape (bit 2)'),
    (0x5cddd4, [
        0xb9405611,   # ldr w17, [x16, #0x54]
        0x361800b1,   # tbz w17, #3, orig
        0xb9404e11,   # ldr w17, [x16, #0x4c]
        0x34000071,   # cbz w17, orig
        0xb9405211,   # ldr w17, [x16, #0x50]   the layout height as a float
        0xb3607e29,   # bfi x9, x17, #32, #32   1280.0 x the layout height
        0xf9029d09,   # orig: str x9, [x8, #0x538]
    ], 'platform config slot 8: the static layout size 1280.0 x the layout height (bit 3)'),
    (0x5cdcc8, [
        0xb9405611,   # ldr w17, [x16, #0x54]
        0x36200091,   # tbz w17, #4, orig
        0xb9404a11,   # ldr w17, [x16, #0x48]
        0x34000051,   # cbz w17, orig
        0xb3607e28,   # bfi x8, x17, #32, #32   1920 x the output's height
        0xf8014028,   # orig: stur x8, [x1, #0x14]
    ], 'platform config slot 3: the arg\'s 1920x1080 in the screen\'s shape (bit 4)'),
]

# The HUD at the taller screen's edges: duo_anchor.c, compiled by clang to position-independent code without data (-O2 -ffreestanding -fno-builtin -fno-stack-protector
# -fno-jump-tables -fno-asynchronous-unwind-tables; the words of its __text, duo_calc at _duo_calc). nn::ui2d::Pane::Calculate (main+0x27d4c0, vtable main+0x474d1f8 slot 19)
# calls CalculateGlobalMatrix (main+0x27d74c) when the pane or a parent changed and returns to main+0x27d570, before the children's Calculate (vtable +0x98): the stub there
# calls duo_calc(pane, state + 0x80, nn::ui2d::Pane::DrawSelf) while the output's height is set (bit 9 of the sites). x0..x18 and x30 are dead there (the function reloads
# x30 from its frame), d8 is callee-saved
_duo_anchor = 'bd4000211e20202854000041d65f03c0f9400c08b4ffffc852800609aa0803eaf9400d4bb400008baa0b03ea7100052954ffff81bd40554052a88f491e2701221e2220001e2e10001e2f10021e20ac40bd4070022d4a14031e2208641e2288621e2020881e244c44bd4084031e2308a21e2388a51e2020481e224ca5f94014099100800abd4010221e2208021e222080540003cbbd4014261e2608061e2620a05400034bbd4018261e2608061e2620a0540002c8bd407c061e20c0c652a8440b1e2701671e2708071e2720c0540001e5bd408c061e20c0d01e27220054000165eb0a013f54fff941f9400008f9405508eb02011f54fff8c0bd400420bd4080011e2108001400001ceb0a013f540004c1bd4014261e2608061e2620a05400044b52a886891e2701261e260806bd4004271e3010101f0740c61e2620a054000345bd408c061e20c0d052a844091e2701311e3108111e31220054000265f9400009f9405529eb02013f540001e0bd4080001e2008e0bd008000bd4004201e200860bd008400bd400420bd4088011e210800bd008800bd4004201e2008c0bd008c00d65f03c01e222080540000abbd4014231e2308031e2320a054fff2aaf9400009f940552952a8500a1e2701431e230803eb02013f540000811e2320801e2354a854fff1641e2008215280060914000004aa0a03e87100052954000440f9400d0ab400034abd4071042d4a19051e2408a71e2488a41e2020e81e274c84bd4085051e2508c71e2588c51e2020e81e274ca51e222080540000abbd4014261e2608061e2620a054fffd6af9400108f9405508eb02011f54ffedc11e2320801e2354a854fffc8417ffff6a2d460d021e2308631f020c421e2a10031e23204054ffec8cbd407c021e20c04252a879081e2701031e2308031e23204052a870e81e27010252a86cc81e2701031e22ac621e220802bd408c001e20c0031e22206054ffea8b1e2140221e2020081e22cc211e212800bd008c00d65f03c0'
_duo_calc = 0x0
_pane_draw_self = 0x27e2c8   # nn::ui2d::Pane::DrawSelf (vtable main+0x474d1f8 slot 21, empty): the game's null panes, alignments, captures and parts keep it
_tanf_plt, _atanf_plt = 0x3f03330, 0x3f03360   # main's PLT stubs of the SDK's tanf, atanf


def _bl(frm, to): return 0x94000000 | (((to - frm) >> 2) & 0x3FFFFFF)


def screen_shape(ctx):
    here, emit, site, put, STATE = ctx.here, ctx.emit, ctx.site, ctx.put, ctx.state
    for at, words, why in _size_sites:
        site(at, struct.pack('<I', words[-1]).hex())
        start = here(); emit(ADRP(16, here(), STATE))
        for w in words: emit(w)
        emit(B(here(), at + 4))
        put(at, [B(at, start)], why)
    # Every frame main+0x1527ebc picks the resolution table's mode (3, 1920x1080, in the console mode; 1, 1280x720, handheld) into [main+0x512e2e0] / +0x2e4, divides the
    # entry by the framebuffer's size ([main+0x59ea928] +0x3a8 / +0x3ac) into the 3D views' render scale (+0x4c8 / +0x4cc), and sets the display buffer's crop
    # ([main+0x59e77d8] +0x50, +0x4c..+0x58) to the entry: the presented picture was cropped back to the top 1920x1080 of the 1920x1344 window. The two loads of the
    # entry (main+0x1527f00, main+0x1527f2c) take the height of the screen's shape, the width x the output's height / 1920 in integers (1920 → 1344 exactly; a float
    # product truncated to 1343). Bit 7 of the sites. s4.. and x16 / x17 are free there
    for at, orig, cvt, back in ((0x1527f00, 0x2d400500, 0x1e380010, 0x1e220201),    # ldp s0, s1, [x8]; fcvtzs w16, s0; scvtf s1, w16
                                (0x1527f2c, 0x2d400d02, 0x1e380050, 0x1e220203)):   # ldp s2, s3, [x8]; fcvtzs w16, s2; scvtf s3, w16
        site(at, struct.pack('<I', orig).hex())
        start = here(); emit(orig)   # the original load
        emit(ADRP(16, here(), STATE))
        for w in (0xb9405611,   # ldr w17, [x16, #0x54]   sites
                  0x36380111,   # tbz w17, #7, back (+8)
                  0xb9404a11,   # ldr w17, [x16, #0x48]   the output's height (0 = 16:9)
                  0x340000d1,   # cbz w17, back (+6)
                  cvt,          # fcvtzs w16, <width>
                  0x1b117e10,   # mul w16, w16, w17
                  0x5280f011,   # mov w17, #1920
                  0x1ad10a10,   # udiv w16, w16, w17
                  back):        # scvtf <height>, w16
            emit(w)
        emit(B(here(), at + 4))
        put(at, [B(at, start)], 'resolution table entry of the frame (crop, render scale): the height of the screen\'s shape (bit 7)')
    # The layouts' DrawInfo ([+0x60] of the renderer at main+0x31cee50) takes the framebuffer's size twice, 1920.0 x 1080.0 at +0x108 (main+0x31cee58..60) and 1920 x 1080
    # at +0x138 (main+0x31cee98..9c), which nn::ui2d's scissors and captures map the screen with: both take the output's height. Each stub runs the site's original movk
    # first. v16 is dead there (a call follows with x0 only), x16 / x17 free. Bit 8 of the sites
    for at, orig, words in ((0x31cee60, 0xf2e890f8, (0x1e230230, 0x1e260211, 0xb3607e38)),   # movk x24, #0x4487, lsl #48; ucvtf s16, w17; fmov w17, s16; bfi x24, x17, #32, #32
                            (0x31cee9c, 0xf2c08708, (0xb3607e28,))):                        # movk x8, #0x438, lsl #32; bfi x8, x17, #32, #32
        site(at, struct.pack('<I', orig).hex())
        start = here(); emit(orig)
        emit(ADRP(16, here(), STATE))
        n = 3 + len(words)   # from the tbz to the branch back (the cbz: n - 2)
        emit(0xb9405611)                                          # ldr w17, [x16, #0x54]   sites
        emit(0x36400011 | (n << 5))                               # tbz w17, #8, back
        emit(0xb9404a11)                                          # ldr w17, [x16, #0x48]   the output's height (0 = 16:9)
        emit(0x34000011 | ((n - 2) << 5))                         # cbz w17, back
        for w in words: emit(w)
        emit(B(here(), at + 4))
        put(at, [B(at, start)], 'layouts\' DrawInfo: the framebuffer\'s size in the screen\'s shape (bit 8)')
    # The scene camera's vertical angle: the field camera (main+0x7a8xxx) keeps it in radians at +0x2cc (0.384, 22 degrees, on the island) and reads it twice, for its
    # sead::PerspectiveProjection ([+0x80] of the view, main+0x7a895c: fovy +0xa0 and the half angle's sin / cos / tan) and for main+0x151424c (main+0x7a89a8), the views
    # that follow it. Their aspect already follows the taller viewport (1.43), so the picture kept the vertical angle and lost a fifth of each side (Mac, an island
    # save: the tent 1.23 times as wide as at 16:9). Both loads widen it to 2 atan(tan(fovy / 2) k), k = (16/9) / the screen's ratio (state +0x5c), so the sides are
    # 16:9's and the taller screen shows more above and below; every view and its culling take the wider angle from there, and the camera writes +0x2cc afresh, so it
    # never widens twice. The second site's x0 is main+0x151424c's argument: saved around the calls. Bit 5 of the sites
    for at in (0x7a895c, 0x7a89a8):
        site(at, '80ce42bd')
        start = here(); emit(0xbd42ce80)   # orig: ldr s0, [x20, #0x2cc]
        emit(ADRP(16, here(), STATE))
        emit(0xb9405611)   # ldr w17, [x16, #0x54]   sites
        emit(0x362801b1)   # tbz w17, #5, back (+13)
        emit(0xb9404a11)   # ldr w17, [x16, #0x48]   the output's height (0 = 16:9)
        emit(0x34000171)   # cbz w17, back (+11)
        emit(0xf81f0fe0)   # str x0, [sp, #-16]!
        emit(0x1e2c1001)   # fmov s1, #0.5
        emit(0x1e210800)   # fmul s0, s0, s1
        emit(_bl(here(), _tanf_plt))
        emit(ADRP(16, here(), STATE))
        emit(0xbd405e01)   # ldr s1, [x16, #0x5c]   k
        emit(0x1e210800)   # fmul s0, s0, s1
        emit(_bl(here(), _atanf_plt))
        emit(0x1e202800)   # fadd s0, s0, s0        the widened angle
        emit(0xf84107e0)   # ldr x0, [sp], #16
        emit(B(here(), at + 4))
        put(at, [B(at, start)], 'field camera: its vertical angle widened so the taller screen keeps 16:9\'s sides (bit 5)')
    code = here()
    for i in range(0, len(_duo_anchor), 8): emit(int(_duo_anchor[i:i + 8], 16))
    site(0x27d570, '68624139')
    start = here(); emit(ADRP(16, here(), STATE))
    emit(0xb9405611)   # ldr w17, [x16, #0x54]   sites
    emit(0x36480111)   # tbz w17, #9, orig (+8)
    emit(0xb9404a11)   # ldr w17, [x16, #0x48]   the output's height (0 = 16:9)
    emit(0x340000d1)   # cbz w17, orig (+6)
    emit(0xaa1303e0)   # mov x0, x19             the pane
    emit(0x91020201)   # add x1, x16, #0x80      the parameters
    emit(ADRP(2, here(), _pane_draw_self)); emit(0x91000042 | ((_pane_draw_self & 0xFFF) << 10))   # add x2, x2, #lo12: nn::ui2d::Pane::DrawSelf
    emit(_bl(here(), code + _duo_calc))
    emit(0x39416268)   # orig: ldrb w8, [x19, #0x58]
    emit(B(here(), 0x27d574))
    put(0x27d570, [B(0x27d570, start)], 'nn::ui2d::Pane::Calculate after the global matrix: duo_calc (the HUD at the taller screen\'s edges, full-screen backgrounds stretched)')
    # The field of view: the game camera (main+0x386a6a0, the scene camera's update) copies its sead::PerspectiveProjection ([camera +0x80]: near +0x98, far +0x9c,
    # fovy +0xa0, its half angle's sin / cos / tan +0xa4..+0xac, aspect +0xb0) into its parameters ([camera +0x1f8] + 0x108), sets near, far and the vertical angle
    # there from the parameters (+0xe8, +0xec, +0xf0 in degrees x pi/180) and copies them back. A taller picture of the same vertical angle shows less at the sides:
    # the angle is widened where it is computed (main+0x386a7a0: fmul s8, s0, s9, the half angle; s9 = 0.5) to 2 atan(tan(fovy / 2) k), k = (16/9) / the screen's
    # ratio (state +0x5c), so the sides stay those of 16:9 and the taller screen shows more above and below. The degrees come from the parameters every time, so it
    # never widens twice, and everything after it (sin / cos / tan, the copy back, the matrix, culling) takes the wider angle. Bit 5 of the sites. Caller-saved
    # registers are dead there but s0 (the game calls sinf right after)
    site(0x386a7a0, '0808291e')
    start = here(); emit(ADRP(16, here(), STATE))
    emit(0xb9404a11)   # ldr w17, [x16, #0x48]   the output's height (0 = 16:9)
    emit(0x34000171)   # cbz w17, orig (+11)
    emit(0xb9405611)   # ldr w17, [x16, #0x54]   sites
    emit(0x36280131)   # tbz w17, #5, orig (+9)
    emit(0x1e2c1002)   # fmov s2, #0.5
    emit(0x1e220800)   # fmul s0, s0, s2
    emit(_bl(here(), _tanf_plt))
    emit(ADRP(16, here(), STATE))
    emit(0xbd405e01)   # ldr s1, [x16, #0x5c]   k
    emit(0x1e210800)   # fmul s0, s0, s1
    emit(_bl(here(), _atanf_plt))
    emit(0x1e202800)   # fadd s0, s0, s0        the widened angle
    emit(0x1e290808)   # orig: fmul s8, s0, s9
    emit(B(here(), 0x386a7a4))
    put(0x386a7a0, [B(0x386a7a0, start)], 'game camera: the vertical angle widened so the taller screen keeps 16:9\'s sides (bit 5)')
    # The layouts' projection: nn::ui2d::DrawInfo::SetProjectionMtx (main+0x265100, 13 callers) copies the game's projection of a layout's rectangle (1920x1080 or
    # 1280x720) into DrawInfo +0x10 (4x4). On the taller screen it would stretch every layout to it; its y row is divided by the vertical stretch (layout height / 720,
    # state +0x84) before the return, so layouts keep their shape, centred, with room above and below (the edges and backgrounds: duo_calc). Indices 1, 4, 5, 6, 7, 9
    # and 13 are the y row in either storage order (row-major 4..7, column-major 1, 5, 9, 13); the others of the union are zero in any projection without rotation.
    # Only a 16:9 projection is divided (|m5| / |m0| within 5 % of 16/9: the layouts' perspective camera, m0 1.545, m5 2.747, fovy 40 degrees): the game copies a
    # DrawInfo's projection into another, and the title's layouts came out divided twice (0.65 of their height); another shape (a square render target) is left
    # alone. Bit 6 of the sites. At the return s0..s4 are free
    site(0x265140, 'c0035fd6')
    start = here(); emit(ADRP(16, here(), STATE))
    emit(0xb9404a11)   # ldr w17, [x16, #0x48]   the output's height (0 = 16:9)
    emit(0x34000511)   # cbz w17, ret (+41)
    emit(0xb9405611)   # ldr w17, [x16, #0x54]
    emit(0x363004d1)   # tbz w17, #6, ret (+39)
    emit(0xbd401001)   # ldr s1, [x0, #0x10]
    emit(0x1e20c021)   # fabs s1, s1
    emit(0xbd402402)   # ldr s2, [x0, #0x24]
    emit(0x1e20c042)   # fabs s2, s2
    emit(0x5291c731)   # mov w17, #0x8e39
    emit(0x72a7fc71)   # movk w17, #0x3fe3, lsl #16
    emit(0x1e270223)   # fmov s3, w17
    emit(0x1e230823)   # fmul s3, s1, s3
    emit(0x7ea3d443)   # fabd s3, s2, s3
    emit(0x529999b1)   # mov w17, #0xcccd
    emit(0x72a7a991)   # movk w17, #0x3d4c, lsl #16
    emit(0x1e270224)   # fmov s4, w17
    emit(0x1e240824)   # fmul s4, s1, s4
    emit(0x1e242060)   # fcmp s3, s4
    emit(0x540002ec)   # b.gt ret (+23)   not 16:9: as it is
    emit(0xbd408600)   # ldr s0, [x16, #0x84]
    for i in (1, 4, 5, 6, 7, 9, 13):
        o = (0x10 + 4 * i) // 4
        emit(0xbd400001 | (o << 10))   # ldr s1, [x0, #0x10 + 4 i]
        emit(0x1e201821)               # fdiv s1, s1, s0
        emit(0xbd000001 | (o << 10))   # str s1, [x0, #0x10 + 4 i]
    emit(0xd65f03c0)   # ret
    put(0x265140, [B(0x265140, start)], 'nn::ui2d::DrawInfo::SetProjectionMtx: the y row divided by the vertical stretch, layouts in their own shape (bit 6)')



# ---- 60 fps on 2.0.0 (v1441792) main, game time at real time (2026-11-20) ----
# The game counts its logic in 1/30 s updates (README "Frame rate"). The stubs below (a) let the host's frame step decide the present interval, (b) count the vsyncs each
# update steps (state page +0x30, the host's game-time log), and (c) convert the per-update timing the runtime audit found live to real time, site by site, with the host's
# step: +0x2c the step in seconds (0 = no host step: every stub runs the game's own instructions), +0x214 the tick (1 once per 1/30 s stepped), +0x218 the step in 30 fps
# frames rounded to quarters (0.5 at 60 fps, 1 at 30), +0x21c 30 over it (hle_fcount.c). With the target fps at 0 (no DM_FPS_TARGET) the interval stays the Switch's 2 and
# every value the stubs read is the game's own, so the build plays as it did.
# Audit image (DM_ACNH_TIMING=inventory at patch time): every row of timing_inventory_200.tsv (inventory.py's per-update patterns in 2.0.0's main, less the loops, appends,
# indexes and atomics classify.py rules out, plus the rodata loads of 1/30, 1/60, 30.0 and 60.0) counts its hits in slot = row (state page +0x1000 + 2 x slot); with
# DM_FCOUNT_AUDIT=1 the host logs the slots that run every update. Nothing is converted in that image but the rows of timing_fixes_200.tsv are left out of it too.
import os as _os
import re
_GD = _os.path.dirname(_os.path.abspath(__file__))


def _rows(name):
    p = _os.path.join(_GD, name)
    return [l.rstrip('\n').split('\t') for l in open(p) if l.strip() and l[0] != '#'] if _os.path.exists(p) else []


def frame_step_200(ctx):
    here, emit, site, put, STATE = ctx.here, ctx.emit, ctx.site, ctx.put, ctx.state
    # (a) sead::GameFrameworkNx keeps its present interval at +0xa0 (2), copied from the create arg by its constructor (main+0x26db95c, with +0xa4) and handed to the window
    # (main+0x26dbf44 → main+0x26e4220, nvnWindowSetPresentInterval) and to its frame wait (main+0x26dcdc8, interval / 60 s). With a target fps (state +0) the stub stores 1
    # after the copy: the host's frame step then holds each frame for the vsyncs it decides (1 at 60 fps, 2 at 30). x16 / x17 are not used in the constructor
    site(0x26db95c, '68260aa9')
    start = here(); emit(0xa90a2668)   # orig: stp x8,x9,[x19,#0xa0]
    emit(ADRP(16, here(), STATE))
    for w in (0xb9400211,   # ldr w17,[x16]          target fps (float bits; 0 = off)
              0x34000071,   # cbz w17,back (+3)
              0x52800031,   # mov w17,#1
              0xb900a271):  # str w17,[x19,#0xa0]    present interval 1
        emit(w)
    emit(B(here(), 0x26db960))
    put(0x26db95c, [B(0x26db95c, start)], 'frame step: sead GameFrameworkNx present interval 1 with a target fps (state page; 0 = the game\'s 2)')
    # (b) The framework's frame wait (vtable slot, main+0x26dcc68, once a frame) adds the host's step in vsyncs (+0x20) to +0x30, for the host's log of game time against
    # real time, and decides this update's skip for the counter fixes (+0x264: 1 = this update does not count a 30 fps frame; 0 = it does). The stub sums the host's step
    # in seconds (+0x2c) at +0x260 and counts an update when the sum reaches 1/32 s (a little under 1/30, for rounding), taking 1/30 off (a debt over one frame is
    # dropped). The skip is per update, not per present, and it is 0 until the host hands a step: before the first present (the page is zero) and with no target fps
    # every update counts. (The host's own tick at +0x214 and factor at +0x218 are 0 until its first present: batch 2 built on them stayed at a black screen at boot.)
    # x8 is written by the instruction the stub ends with; x16 / x17 are not used in the function; v16 / v17 are call-clobbered and not live at its start
    site(0x26dcc80, '08084939')
    start = here(); emit(ADRP(16, here(), STATE))
    for w in (0xb9402211,   # ldr w17,[x16,#0x20]    the step in vsyncs (0 = none)
              0xf9401a08,   # ldr x8,[x16,#0x30]
              0x8b110108,   # add x8,x8,x17
              0xf9001a08,   # str x8,[x16,#0x30]     vsyncs stepped
              0xbd402e10,   # ldr s16,[x16,#0x2c]    the step in seconds
              0x1e202208,   # fcmp s16,#0.0
              0x540001e0,   # b.eq count (+15)       no step: every update counts
              0xbd426211,   # ldr s17,[x16,#0x260]   the sum
              0x1e302a31,   # fadd s17,s17,s16
              0x52a7a011,   # mov w17,#0x3d000000    1/32
              0x1e270230,   # fmov s16,w17
              0x1e302220,   # fcmp s17,s16
              0x5400016b,   # b.lt skip (+11)
              0x52911131,   # mov w17,#0x8889
              0x72a7a111,   # movk w17,#0x3d08,lsl #16
              0x1e270230,   # fmov s16,w17           1/30
              0x1e303a31,   # fsub s17,s17,s16
              0x1e302220,   # fcmp s17,s16
              0x5400004d,   # b.le keep (+2)
              0x1e2703f1,   # fmov s17,wzr           more than one frame owed: dropped
              0xbd026211,   # keep: str s17,[x16,#0x260]
              0xb902661f,   # count: str wzr,[x16,#0x264]
              0x14000005,   # b end (+5)
              0xbd026211,   # skip: str s17,[x16,#0x260]
              0x52800031,   # mov w17,#1
              0xb9026611,   # str w17,[x16,#0x264]
              0x14000001,   # b end (+1)
              0x39490808):  # end: orig ldrb w8,[x0,#0x242]
        emit(w)
    emit(B(here(), 0x26dcc84))
    put(0x26dcc80, [B(0x26dcc80, start)], 'frame step: counts the vsyncs each update steps (state page +0x30, the host\'s game-time log) and decides the update\'s 30 fps skip (+0x264)')
    if _os.environ.get('DM_ACNH_TIMING') == 'inventory':
        done = skipped = 0
        for slot, r in enumerate(_rows('timing_inventory_200.tsv')):
            off = int(r[0], 16); orig = int(r[3], 16)
            if (orig & 0x1f000000) == 0x10000000 or (orig & 0x3b000000) == 0x18000000 or (orig & 0x7c000000) == 0x14000000 or (orig & 0x7e000000) == 0x34000000 \
               or (orig & 0xff000010) == 0x54000000 or (orig & 0x7e000000) == 0x36000000:   # pc-relative: adr(p), literal loads, branches
                skipped += 1; continue
            try: site(off, struct.pack('<I', orig).hex())
            except AssertionError: skipped += 1; continue
            so = 0x1000 + 2 * slot; pg, o = so & ~0xfff, so & 0xfff
            start = here(); emit(0xa9bf47f0)                                # stp x16,x17,[sp,#-16]!
            emit(ADRP(16, here(), STATE + pg))
            emit(0x39400211 | o << 10); emit(0x11000631); emit(0x39000211 | o << 10)   # ldrb w17,[x16,#o]; add w17,w17,#1; strb w17,[x16,#o]   hits
            emit(0xa8c147f0)                                                # ldp x16,x17,[sp],#16
            emit(orig); emit(B(here(), off + 4))                            # the site's instruction; back
            put(off, [B(off, start)], 'timing inventory %d: counts its hits' % slot); done += 1
        print('timing inventory: %d stubs, %d sites left out (pc-relative or a rewrite site)' % (done, skipped))
        return
    timing_fixes(ctx, _rows('timing_fixes_200.tsv'))


# Timing fixes (timing_fixes_200.tsv, one row a site: main offset, kind, the site's instruction word, what it is). Each site's instruction runs in a stub with x16 / x17 (and
# s16) saved on the stack. Kinds (as Pokémon Legends: Arceus's, its patches.py):
#   tick              an integer add / adds / sub / subs of 1 uses the update's 30 fps tick (1 - the skip at +0x264, set by the frame wait stub) for the 1
#                     (an immediate of 2, 4, ...: that many on an update with a tick, none on one without)
#   tickskip:<t>:<w>  a countdown (subs #1) that acts at exactly 0: an update with no tick runs <w> (the instruction after the site) and goes to <t> (its "not yet" path)
#   tickhold          a countdown subs wD,wN,#1 whose flags or wD decide later (subs; b.lt; str, or subs; b.lt; cmp wD,#0): an update with no tick keeps wD = wN with
#                     the flags of wN - 1, so an expired counter (0) still takes its "expired" branch and a running one does not move
#   scale<r>          the float add / sub's step operand s<r> is multiplied by the step in 30 fps frames (+0x218)
#   fscale<r>         a float multiply / load result s<r> is multiplied by the step in 30 fps frames after the site's instruction (a per-update velocity or rate)
#   premul<r>         a float step in s<r> (a call's result) times the step in 30 fps frames, before the site's instruction
#   iscale<r>         an unsigned integer step in w<r> (an angle chase's step) times the step in 30 fps frames, rounded, before the site's instruction
#   wscale<r>         a load of float bits into w<r>: the value times the step in 30 fps frames (a per-update speed moved as an integer register)
#   lerpstore<r>      the store of a value stepped once an update (s<r>): the change since the stored value times the step in 30 fps frames (a speed's acceleration)
#   per30             fmov s<r>,#30.0 loads 30 over that factor (+0x21c)
#   step30            a load of the constant 1/30 into s<r> loads the host's step in seconds (+0x2c) when there is one
# At 30 fps every row behaves exactly as on the Switch (tick 1, factor 1, 30.0, 1/30). A row whose text names its audit slot can be turned off while the game runs:
# DM_FCOUNT_ON=<file> (hle_fcount.c, read again when the file changes) lists the slots whose fix is off (their mode byte 1); without the file every fix is on.
def timing_fixes(ctx, rows):
    here, emit, site, put, STATE = ctx.here, ctx.emit, ctx.site, ctx.put, ctx.state
    for r in rows:
        off, kind, orig = int(r[0], 16), r[1], int(r[2], 16)
        site(off, struct.pack('<I', orig).hex())
        start = here(); emit(0xa9be47f0)                                   # stp x16,x17,[sp,#-32]!
        m = re.search(r'\(audit slot (\d+)\)', r[3]) if len(r) > 3 else None
        if m:   # an off switch: the slot's mode byte (state page +0x1000 + 2 x slot + 1, hle_fcount.c DM_FCOUNT_ON lists the slots set to 1) turns the fix off
            so = 0x1000 + 2 * int(m.group(1)) + 1; pg, o = so & ~0xfff, so & 0xfff
            emit(ADRP(17, here(), STATE + pg)); emit(0x39400231 | o << 10)   # ldrb w17,[x17,#o]
            emit(0x34000000 | 4 << 5 | 17)                                 # cbz w17,fix (+4)
            emit(0xa8c247f0); emit(orig); emit(B(here(), off + 4))         # off: ldp; the site's own instruction; back
        emit(ADRP(16, here(), STATE))
        if kind.startswith('tickskip:'):
            _, tgt, extra = kind.split(':'); d, n = orig & 31, (orig >> 5) & 31; assert (orig >> 24) == 0x71 and 16 not in (d, n) and 17 not in (d, n), r
            emit(0xb9426611)                                               # ldr w17,[x16,#0x264]   the update's skip
            emit(0x35000000 | 4 << 5 | 17)                                 # cbnz w17,skip (+4)
            emit(orig)                                                     # subs wD,wN,#1
            emit(0xa8c247f0); emit(B(here(), off + 4))                     # ldp x16,x17,[sp],#32; back
            emit(0xa8c247f0); emit(int(extra, 16)); emit(B(here(), int(tgt, 16)))   # skip: ldp; the next instruction; the skip target
            put(off, [B(off, start)], 'frame step: ' + r[3]); continue
        if kind == 'tickhold':   # a countdown subs wD,wN,#1 whose flags decide (b.lt / b.le after it, or a cmp of wD): an update with no tick sets the flags of wN - 1 and keeps wD = wN
            d, n = orig & 31, (orig >> 5) & 31; assert (orig & 0xfffffc00) == 0x71000400 and 16 not in (d, n) and 17 not in (d, n) and 31 not in (d, n), r
            emit(0xb9426611)                                               # ldr w17,[x16,#0x264]   the update's skip
            emit(0x34000000 | 4 << 5 | 17)                                 # cbz w17,real (+4)
            emit(0x7100041f | n << 5)                                      # cmp wN,#1              the flags of wN - 1
            emit(0x2a0003e0 | n << 16 | d)                                 # mov wD,wN              (no flags)
            emit(B(here(), here() + 8))                                    # b ldp
            emit(orig)                                                     # real: subs wD,wN,#1
            emit(0xa8c247f0); emit(B(here(), off + 4))                     # ldp x16,x17,[sp],#32; back
            put(off, [B(off, start)], 'frame step: ' + r[3]); continue
        if kind == 'tick':
            d, n, imm = orig & 31, (orig >> 5) & 31, (orig >> 10) & 0xfff; sh = imm.bit_length() - 1
            assert (orig & 0x9fc00000) == 0x11000000 and imm == 1 << sh and 16 not in (d, n) and 17 not in (d, n) and 31 not in (d, n), r
            emit(0xb9426611)                                               # ldr w17,[x16,#0x264]   the update's skip
            emit(0x52000231)                                               # eor w17,w17,#1         the tick
            if sh: emit(0x53000231 | ((32 - sh) % 32) << 16 | (31 - sh) << 10)   # lsl w17,w17,#sh  (an immediate of 2^sh: that many on a tick update)
            emit({0x11: 0x0b110000, 0x31: 0x2b110000, 0x51: 0x4b110000, 0x71: 0x6b110000}[orig >> 24] | n << 5 | d)   # add/adds/sub/subs wD,wN,w17
        elif kind.startswith('scale'):
            k = int(kind[5:]); d, n, m = orig & 31, (orig >> 5) & 31, (orig >> 16) & 31
            assert (orig & 0xffe0ec00) == 0x1e202800 and 16 not in (d, n, m) and k in (n, m), r
            emit(0xbd0013f0)                                               # str s16,[sp,#16]
            emit(0xb9421a11); emit(0x35000051); emit(0x52a7f011); emit(0x1e270230)   # ldr w17,[x16,#0x218]; cbnz w17,+2; mov w17,#1.0; fmov s16,w17: the factor
                                                                           # (1.0 before the host's first present has written one: the page is zero then; no flags)
            emit(0x1e300810 | k << 5)                                      # fmul s16,sK,s16
            emit((orig & ~(31 << (5 if n == k else 16))) | 16 << (5 if n == k else 16))   # the add/sub with s16 for sK
            emit(0xbd4013f0)                                               # ldr s16,[sp,#16]
        elif kind.startswith('fscale'):
            k = int(kind[6:]); assert k != 16 and (orig & 31) == k, r
            emit(orig)                                                     # the site's instruction (no pc-relative or x16 / x17 operand)
            emit(0xbd0013f0)                                               # str s16,[sp,#16]
            emit(0xb9421a11); emit(0x35000051); emit(0x52a7f011); emit(0x1e270230)   # ldr w17,[x16,#0x218]; cbnz w17,+2; mov w17,#1.0; fmov s16,w17: the factor
                                                                           # (1.0 before the host's first present has written one: the page is zero then; no flags)
            emit(0x1e300800 | k << 5 | k)                                  # fmul sK,sK,s16
            emit(0xbd4013f0)                                               # ldr s16,[sp,#16]
        elif kind.startswith('premul'):   # a float step already in sR (a call's result): times the step in 30 fps frames, then the site's instruction
            k = int(kind[6:]); assert k not in (16, 17), r
            emit(0xbd0013f0); emit(0xbd0017f1)                             # str s16,[sp,#16]; str s17,[sp,#20]
            emit(0xb9421a11); emit(0x35000051); emit(0x52a7f011); emit(0x1e270231)   # the factor in s17 (1.0 before the first present)
            emit(0x1e310800 | k << 5 | k)                                  # fmul sK,sK,s17
            emit(0xbd4013f0); emit(0xbd4017f1)                             # ldr s16 / s17 back
            emit(orig)                                                     # the site's instruction
        elif kind.startswith('iscale'):   # an unsigned step in wR (an angle step an update), times the step in 30 fps frames, rounded, before the site's instruction
            k = int(kind[6:]); assert k not in (16, 17), r
            emit(0xbd0013f0); emit(0xbd0017f1)                             # str s16,[sp,#16]; str s17,[sp,#20]
            emit(0x1e230010 | k << 5)                                      # ucvtf s16,wK
            emit(0xb9421a11); emit(0x35000051); emit(0x52a7f011); emit(0x1e270231)   # the factor in s17 (1.0 before the first present)
            emit(0x1e310a10)                                               # fmul s16,s16,s17
            emit(0x1e210200 | k)                                           # fcvtnu wK,s16
            emit(0xbd4013f0); emit(0xbd4017f1)                             # ldr s16 / s17 back
            emit(orig)                                                     # the site's instruction
        elif kind.startswith('wscale'):   # a load of float bits into wR (ldr wR,[..]): the value times the step in 30 fps frames
            k = int(kind[6:]); assert (orig & 31) == k and k not in (16, 17) and (orig & 0xffc00000) == 0xb9400000, r
            emit(orig)                                                     # the site's load
            emit(0xbd0013f0)                                               # str s16,[sp,#16]
            emit(0x1e270010 | k << 5)                                      # fmov s16,wK
            emit(0xbd0017f1)                                               # str s17,[sp,#20]
            emit(0xb9421a11); emit(0x35000051); emit(0x52a7f011); emit(0x1e270231)   # ldr w17,[x16,#0x218]; cbnz +2; mov w17,#1.0; fmov s17,w17: the factor
            emit(0x1e310a10)                                               # fmul s16,s16,s17
            emit(0x1e260200 | k)                                           # fmov wK,s16
            emit(0xbd4013f0); emit(0xbd4017f1)                             # ldr s16 / s17 back
        elif kind.startswith('lerpstore'):   # str sR,[xB,#off] of a value stepped once an update: the change since the stored value times the step in 30 fps frames
            k = int(kind[9:]); assert (orig & 0xffc00000) == 0xbd000000 and (orig & 31) == k and k not in (16, 17) and ((orig >> 5) & 31) not in (16, 17), r
            emit(0xbd0013f0); emit(0xbd0017f1)                             # str s16,[sp,#16]; str s17,[sp,#20]
            emit((orig | 0x00400000) & ~31 | 16)                           # ldr s16,[xB,#off]      the stored value
            emit(0xb9421a11); emit(0x35000051); emit(0x52a7f011); emit(0x1e270231)   # the factor in s17 (1.0 before the first present)
            emit(0x1e303800 | k << 5 | k)                                  # fsub sK,sK,s16
            emit(0x1e310800 | k << 5 | k)                                  # fmul sK,sK,s17
            emit(0x1e302800 | k << 5 | k)                                  # fadd sK,sK,s16
            emit(orig)                                                     # the store
            emit(0xbd4013f0); emit(0xbd4017f1)                             # ldr s16 / s17 back
        elif kind == 'per30':
            d = orig & 31; assert (orig & 0xffffffe0) == 0x1e27d000, r
            emit(0xbd421e00 | d)                                           # ldr sD,[x16,#0x21c]    30 / the factor
        elif kind == 'step30':   # ldr sD,[xN,#imm] of 1/30 (its adrp's register xN holds the constant's page)
            d = orig & 31; assert (orig & 0xffc00000) == 0xbd400000, r
            emit(0xb9402e11)                                               # ldr w17,[x16,#0x2c]    the host's step in seconds
            emit(0x34000071)                                               # cbz w17,const (+3)
            emit(0x1e270220 | d); emit(B(here(), here() + 8))              # fmov sD,w17
            emit(orig)                                                     # const: the game's 1/30
        else: raise AssertionError(r)
        emit(0xa8c247f0); emit(B(here(), off + 4))                         # ldp x16,x17,[sp],#32; back
        put(off, [B(off, start)], 'frame step: ' + r[3])


FRAME_STEP = {
    'ff1d1c05670db6021c85b624a710b963': screen_shape,   # 3.0.3 (v2228224) main
    'e4bbd879d326a0adce6efda88d11622e': frame_step_200,   # 2.0.0 (v1441792) main: 60 fps (above)
}

# How general each patch is and could be (dm/tools/docs_patches.py "Binding", listed in docs/agents/game-patches.md): what, its binding now, the loosest it could have (goal),
# purpose, why; blocked or kept: why the gap stays open
BINDING = [
    {'what': "screen shape: the sizes, the view, the layouts' projection and their edge widgets (DM_SCREEN_ASPECT)", 'now': 'build', 'goal': 'game', 'purpose': 'rendering',
     'why': "the output size is the host's, but where the game takes its sizes, its cameras and its layouts are this build's code",
     'blocked': 'the stubs have no function-matched form yet'},
]
