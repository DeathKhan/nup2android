// PLA 1.1.1 mount selection and sprint control hints.
// All exits return to guarded native instructions; no persistent object pointers.
.text
.p2align 2
.global remember_begin, remember_end, remember_state, remember_back
remember_begin:
    str w8, [x21, #0x84] // displaced successful mount type write
    stp x9, x10, [sp, #-16]!
remember_state:
    adrp x9, 0
    str wzr, [x9, #0x270]
    cbz w8, remember_store
    cmp w8, #4 // RideManager Ursaluna (input-context ID is 3)
    b.ne remember_done
remember_store:
    add w10, w8, #1 // zero means no remembered successful ground mount
    str w10, [x9, #0x26c]
remember_done:
    ldp x9, x10, [sp], #16
remember_back:
    b .
remember_end:

.global dismount_begin, dismount_end, dismount_state, dismount_open, dismount_state2, dismount_back
dismount_begin:
    strb wzr, [x20, #0x80] // displaced successful dismount
    sub sp, sp, #688
    stp x0, x1, [sp]
    stp x2, x3, [sp, #16]
    stp x4, x5, [sp, #32]
    stp x6, x7, [sp, #48]
    stp x8, x9, [sp, #64]
    stp x10, x11, [sp, #80]
    stp x12, x13, [sp, #96]
    stp x14, x15, [sp, #112]
    stp x16, x17, [sp, #128]
    stp x18, x19, [sp, #144]
    str x30, [sp, #160]
    stp q0, q1, [sp, #176]
    stp q2, q3, [sp, #208]
    stp q4, q5, [sp, #240]
    stp q6, q7, [sp, #272]
    stp q8, q9, [sp, #304]
    stp q10, q11, [sp, #336]
    stp q12, q13, [sp, #368]
    stp q14, q15, [sp, #400]
    stp q16, q17, [sp, #432]
    stp q18, q19, [sp, #464]
    stp q20, q21, [sp, #496]
    stp q22, q23, [sp, #528]
    stp q24, q25, [sp, #560]
    stp q26, q27, [sp, #592]
    stp q28, q29, [sp, #624]
    stp q30, q31, [sp, #656]
dismount_state:
    adrp x9, 0
    str wzr, [x9, #0x270]
    ldr w8, [x20, #0x84]
    cmp w8, #1
    b.eq dismount_preference
    cmp w8, #3 // RideManager Braviary (input-context ID is 4)
    b.ne dismount_done
dismount_preference:
    ldr w19, [x9, #0x26c]
    cmp w19, #1
    b.eq dismount_check
    cmp w19, #5 // remembered Ursaluna ID 4 plus one
    b.ne dismount_done
dismount_check:
    sub w1, w19, #1
    mov x0, x20
dismount_open:
    bl . // RideManager::IsFieldRideOpened, rejects locked/changed-save preference
    tbz w0, #0, dismount_done
dismount_state2:
    adrp x9, 0
    str w19, [x9, #0x270]
dismount_done:
    ldp q30, q31, [sp, #656]
    ldp q28, q29, [sp, #624]
    ldp q26, q27, [sp, #592]
    ldp q24, q25, [sp, #560]
    ldp q22, q23, [sp, #528]
    ldp q20, q21, [sp, #496]
    ldp q18, q19, [sp, #464]
    ldp q16, q17, [sp, #432]
    ldp q14, q15, [sp, #400]
    ldp q12, q13, [sp, #368]
    ldp q10, q11, [sp, #336]
    ldp q8, q9, [sp, #304]
    ldp q6, q7, [sp, #272]
    ldp q4, q5, [sp, #240]
    ldp q2, q3, [sp, #208]
    ldp q0, q1, [sp, #176]
    ldr x30, [sp, #160]
    ldp x18, x19, [sp, #144]
    ldp x16, x17, [sp, #128]
    ldp x14, x15, [sp, #112]
    ldp x12, x13, [sp, #96]
    ldp x10, x11, [sp, #80]
    ldp x8, x9, [sp, #64]
    ldp x6, x7, [sp, #48]
    ldp x4, x5, [sp, #32]
    ldp x2, x3, [sp, #16]
    ldp x0, x1, [sp]
    add sp, sp, #688
dismount_back:
    b .
dismount_end:

.global restore_begin, restore_end, restore_state, restore_back
restore_begin:
    str x9, [x8, #0x28] // displaced HUD flag write; x8 is non-null here
    stp x9, x10, [sp, #-16]!
restore_state:
    adrp x9, 0
    ldr w10, [x9, #0x270]
    str wzr, [x9, #0x270]
    cbz w10, restore_done
    sub w10, w10, #1
    str w10, [x8, #0x18] // same no-animation assignment as 135fb70(w2=0)
restore_done:
    ldp x9, x10, [sp], #16
restore_back:
    b .
restore_end:

// UI-only: update each mounted Dash glyph on the live owned GuideView. The
// localized message hashes and all other rows/buttons remain unchanged.
.global hint_tick_begin, hint_tick_end, hint_tick_state, hint_tick_tick, hint_tick_refresh, hint_tick_back
hint_tick_begin:
    stp x19, x20, [sp, #-32]!
    stp x21, x30, [sp, #16]
    mov x19, x0
hint_tick_tick:
    bl . // original GuideView update; may finish a temporary interaction guide
    ldrb w8, [x19, #0x242]
    cbnz w8, hint_tick_done
    ldrb w8, [x19, #0x243]
    cbnz w8, hint_tick_done
hint_tick_state:
    adrp x9, 0
    mov w20, #1 // stock mounted B glyph, also Original and configured B
    ldr w8, [x9, #0x250]
    sub w8, w8, #1
    cmp w8, #1
    b.hi hint_tick_sync
    ldr w8, [x9, #0x254]
    cbnz w8, hint_tick_sync
    mov w20, #10 // stock on-foot Dash glyph: left-stick press, not movement
hint_tick_sync:
    mov w21, wzr
    ldr x8, [x19, #0x98]
    mov x9, #0x0de9
    movk x9, #0x2f8f, lsl #16
    movk x9, #0x59a4, lsl #32
    movk x9, #0x5f3e, lsl #48 // msg_ui_hud_guide_ride_00_dash
    cmp x8, x9
    b.ne hint_tick_fish
    ldrb w8, [x19, #0x89]
    cmp w8, w20
    b.eq hint_tick_fish
    strb w20, [x19, #0x89]
    orr w21, w21, #1 // guide type 0 Wyrdeer
hint_tick_fish:
    ldr x8, [x19, #0x158]
    mov x9, #0x5593
    movk x9, #0x23a6, lsl #16
    movk x9, #0x609f, lsl #32
    movk x9, #0xfabe, lsl #48 // msg_ui_hud_guide_ride_02_dash
    cmp x8, x9
    b.ne hint_tick_bird
    ldrb w8, [x19, #0x149]
    cmp w8, w20
    b.eq hint_tick_bird
    strb w20, [x19, #0x149]
    orr w21, w21, #8 // guide type 3 Basculegion
hint_tick_bird:
    ldr x8, [x19, #0x198]
    mov x9, #0x89d2
    movk x9, #0x66da, lsl #16
    movk x9, #0xef87, lsl #32
    movk x9, #0x58e0, lsl #48 // stock Braviary Dash (ride_02_gaze label)
    cmp x8, x9
    b.ne hint_tick_update
    ldrb w8, [x19, #0x189]
    cmp w8, w20
    b.eq hint_tick_update
    strb w20, [x19, #0x189]
    orr w21, w21, #16 // guide type 4 Braviary
hint_tick_update:
    ldr w1, [x19, #0x248]
    cmp w1, #5
    b.hi hint_tick_done
    lsr w8, w21, w1
    tbz w8, #0, hint_tick_done
    mov x0, x19
hint_tick_refresh:
    bl . // rebuild only the current changed ride's glyphs
hint_tick_done:
    ldp x21, x30, [sp, #16]
    ldp x19, x20, [sp], #32
hint_tick_back:
    b .
hint_tick_end:

// Generic guide renderer: only its on-foot Dash label receives the configured
// glyph. The incoming row, text hash, visibility and secondary glyph stay stock.
.global hint_foot_begin, hint_foot_end, hint_foot_state, hint_foot_back
hint_foot_begin:
    stp x8, x9, [sp, #-32]!
    str x10, [sp, #16]
    cbz x2, hint_foot_done
    ldr x8, [x2]
    mov x10, #0x0221
    movk x10, #0xc070, lsl #16
    movk x10, #0x7801, lsl #32
    movk x10, #0x3a7c, lsl #48 // msg_ui_hud_guide_sousa_15 (Dash)
    cmp x8, x10
    b.ne hint_foot_done
hint_foot_state:
    adrp x9, 0
    ldr w8, [x9, #0x250]
    sub w8, w8, #1
    cmp w8, #1
    b.hi hint_foot_done
    ldr w8, [x9, #0x254]
    mov w10, #10
    cbz w8, hint_foot_write
    mov w10, #1
hint_foot_write:
    ucvtf s0, w10
hint_foot_done:
    ldr x10, [sp, #16]
    ldp x8, x9, [sp], #32
    cmp w1, #4 // displaced original range check, including original NZCV
hint_foot_back:
    b .
hint_foot_end:
