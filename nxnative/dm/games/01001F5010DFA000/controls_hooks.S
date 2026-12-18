// Guarded PLA 1.1.1 hooks; controls_patches.py relocates labelled instructions.
.text
.p2align 2
.global sprint_begin, sprint_end, sprint_state, sprint_original, sprint_back
sprint_begin:
    stp x8, x9, [sp, #-80]!
    stp x10, x11, [sp, #16]
    stp x12, x13, [sp, #32]
    stp x14, x15, [sp, #48]
    stp x16, x17, [sp, #64]
    add x15, sp, #0x98 // inputInfo at original SP+0x48
sprint_state:
    adrp x16, 0
    ldr w17, [x16, #0x250]
    cbz w17, sprint_done
    cmp w17, #2
    b.hi sprint_done
    ldr w12, [x16, #0x254]
    ldr w14, [x19, #0x70] // current input context: 0 deer,2 fish,4 bird,5 foot
    orr w17, w17, w12, lsl #8
    ldr w8, [x16, #0x264]
    cmp w17, w8
    b.ne sprint_reset
    ldr w8, [x16, #0x260]
    cmp w14, w8
    b.eq sprint_read
sprint_reset:
    str wzr, [x16, #0x258]
    mov w8, #1 // toggle requires release/new press after a preference change
    str w8, [x16, #0x25c]
sprint_read:
    str w17, [x16, #0x264]
    str w14, [x16, #0x260]
    mov w8, #4 // raw Switch/host bit: left stick click
    mov w9, #1 // raw B; independent of current semantic input context
    cmp w12, #0
    csel w8, w8, w9, eq
    ldr x13, [x21, #0x110]
    lsr x13, x13, x8
    and w13, w13, #1
    ldr w8, [x15, #0x24]
    ldr w9, [x15, #0x28]
    and w8, w8, #0x7fffffff
    and w9, w9, #0x7fffffff
    mov w10, #0xcccd
    movk w10, #0x3e4c, lsl #16 // abs(axis) >= 0.2
    cmp w8, w10
    cset w8, hs
    cmp w9, w10
    cset w9, hs
    orr w10, w8, w9 // stick moved
    cmp w14, #5
    b.ne sprint_mode
    cbz w12, sprint_mode
    cbz w10, sprint_no_ground_input // B remains crouch when stationary
    strb wzr, [x15, #1] // crouchButtonTrigger; original sol binding 0x227bd5c
sprint_mode:
    and w17, w17, #0xff
    cmp w17, #1
    b.eq sprint_hold
    ldr w8, [x16, #0x25c]
    str w13, [x16, #0x25c]
    ldr w9, [x16, #0x258]
    bic w8, w13, w8
    eor w9, w9, w8
    cmp w14, #4 // flying does not need stick deflection to keep moving
    b.eq sprint_latch
    cbnz w10, sprint_latch
    mov w9, wzr
sprint_latch:
    str w9, [x16, #0x258]
    mov w13, w9
    b sprint_write
sprint_no_ground_input:
    str w13, [x16, #0x25c] // a held crouch must not become a fresh sprint edge
    mov w13, wzr
    str wzr, [x16, #0x258]
    b sprint_write
sprint_hold:
    str w13, [x16, #0x25c]
    str wzr, [x16, #0x258]
sprint_write:
    strb w13, [x15, #0x12] // desired sprint, consumed by native mount Lua
    strb w13, [x15, #0x11] // modern foot strafe exit; Lua avoids toggling it
sprint_done:
    ldp x16, x17, [sp, #64]
    ldp x14, x15, [sp, #48]
    ldp x12, x13, [sp, #32]
    ldp x10, x11, [sp, #16]
    ldp x8, x9, [sp], #80
sprint_original:
    nop
sprint_back:
    b .
sprint_end:

.global config_begin, config_end, config_state, config_original, config_back, config_return
config_begin:
    cbz x0, config_fallback
    cbz x20, config_fallback
    mov x8, x20
    adr x9, config_category
1:  ldrb w10, [x8], #1
    ldrb w11, [x9], #1
    cmp w10, w11
    b.ne config_fallback
    cbnz w10, 1b
    mov x8, x0
    adr x9, config_key
2:  ldrb w10, [x8], #1
    ldrb w11, [x9], #1
    cmp w10, w11
    b.ne config_fallback
    cbnz w10, 2b
config_state:
    adrp x8, 0
    ldr w22, [x8, #0x250]
config_return:
    b . // original lua_pushinteger epilogue
config_fallback:
config_original:
    nop // displaced ADRP x23, main+0x427a000
config_back:
    b .
config_category: .asciz "definitive"
config_key: .asciz "sprint_mode"
.p2align 2
config_end:

.global context_begin, context_end, context_state, context_back
context_begin:
    stp x9, x10, [sp, #-32]!
    stp x11, x12, [sp, #16]
context_state:
    adrp x9, 0
    ldr w8, [x19, #0x70] // displaced input context load
    ldr w10, [x9, #0x260]
    ldr w11, [x9, #0x250]
    cmp w8, w10
    b.ne context_clear
    cbnz w11, context_done
context_clear:
    str wzr, [x9, #0x258]
    mov w12, #1 // suppress an already-held key until it is released
    str w12, [x9, #0x25c]
context_done:
    str w8, [x9, #0x260]
    ldp x11, x12, [sp, #16]
    ldp x9, x10, [sp], #32
context_back:
    b .
context_end:
