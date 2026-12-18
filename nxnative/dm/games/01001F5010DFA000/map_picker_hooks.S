// PLA1.1.1: only the exact map camp-picker call marks one context instance.
// State+0x460 holds the choices token. Question state+0x468..48f holds
// owner/actor/layout/pane identity tokens and original XY bits; never dereference
// saved pointers. Restore follows only the live MessageView hook argument.
.text
.p2align 2
.macro small_save
 sub sp, sp, #48
 stp x8, x9, [sp]
 stp x10, x11, [sp, #16]
 mrs x8, nzcv
 str x8, [sp, #32]
.endm
.macro small_restore
 ldr x8, [sp, #32]
 msr nzcv, x8
 ldp x10, x11, [sp, #16]
 ldp x8, x9, [sp]
 add sp, sp, #48
.endm
// Additional UI calls must preserve the interrupted instruction's complete state.
.macro full_save
 sub sp, sp, #832
 stp x0, x1, [sp, #0]
 stp x2, x3, [sp, #16]
 stp x4, x5, [sp, #32]
 stp x6, x7, [sp, #48]
 stp x8, x9, [sp, #64]
 stp x10, x11, [sp, #80]
 stp x12, x13, [sp, #96]
 stp x14, x15, [sp, #112]
 stp x16, x17, [sp, #128]
 stp x18, x19, [sp, #144]
 stp x20, x21, [sp, #160]
 stp x22, x23, [sp, #176]
 stp x24, x25, [sp, #192]
 stp x26, x27, [sp, #208]
 stp x28, x29, [sp, #224]
 str x30, [sp, #240]
 mrs x8, nzcv
 str x8, [sp, #248]
 mrs x8, fpcr
 str x8, [sp, #784]
 mrs x8, fpsr
 str x8, [sp, #792]
 stp q0, q1, [sp, #256]
 stp q2, q3, [sp, #288]
 stp q4, q5, [sp, #320]
 stp q6, q7, [sp, #352]
 stp q8, q9, [sp, #384]
 stp q10, q11, [sp, #416]
 stp q12, q13, [sp, #448]
 stp q14, q15, [sp, #480]
 stp q16, q17, [sp, #512]
 stp q18, q19, [sp, #544]
 stp q20, q21, [sp, #576]
 stp q22, q23, [sp, #608]
 stp q24, q25, [sp, #640]
 stp q26, q27, [sp, #672]
 stp q28, q29, [sp, #704]
 stp q30, q31, [sp, #736]
.endm
.macro full_restore
 ldp q0, q1, [sp, #256]
 ldp q2, q3, [sp, #288]
 ldp q4, q5, [sp, #320]
 ldp q6, q7, [sp, #352]
 ldp q8, q9, [sp, #384]
 ldp q10, q11, [sp, #416]
 ldp q12, q13, [sp, #448]
 ldp q14, q15, [sp, #480]
 ldp q16, q17, [sp, #512]
 ldp q18, q19, [sp, #544]
 ldp q20, q21, [sp, #576]
 ldp q22, q23, [sp, #608]
 ldp q24, q25, [sp, #640]
 ldp q26, q27, [sp, #672]
 ldp q28, q29, [sp, #704]
 ldp q30, q31, [sp, #736]
 ldr x8, [sp, #784]
 msr fpcr, x8
 ldr x8, [sp, #792]
 msr fpsr, x8
 ldr x8, [sp, #248]
 msr nzcv, x8
 ldr x30, [sp, #240]
 ldp x0, x1, [sp, #0]
 ldp x2, x3, [sp, #16]
 ldp x4, x5, [sp, #32]
 ldp x6, x7, [sp, #48]
 ldp x8, x9, [sp, #64]
 ldp x10, x11, [sp, #80]
 ldp x12, x13, [sp, #96]
 ldp x14, x15, [sp, #112]
 ldp x16, x17, [sp, #128]
 ldp x18, x19, [sp, #144]
 ldp x20, x21, [sp, #160]
 ldp x22, x23, [sp, #176]
 ldp x24, x25, [sp, #192]
 ldp x26, x27, [sp, #208]
 ldp x28, x29, [sp, #224]
 add sp, sp, #832
.endm

.global show_begin, show_state, show_apply, show_end
show_begin:
 // Entered with BL at the original BLR site; retain its original return address.
 stp x19, x30, [sp, #-16]!
 blr x8
 full_save
show_state:
 adrp x9, 0
 str xzr, [x9, #0x460]
 cbz x19, show_done
 ldrb w8, [x19, #0x5e0] // original setup found nonempty choices
 cbz w8, show_done
 ldr x8, [x19, #0x5c0]
 cbz x8, show_done
 ldr x8, [x8, #0x18]
 cbz x8, show_done
 mov x21, x8
 mov x0, x19
show_apply:
 bl .
 cbz x0, show_done
 str x21, [x9, #0x460]
show_done:
 full_restore
 ldp x19, x30, [sp], #16
 ret
show_end:

.global reset_begin, reset_restore, reset_state, reset_back, reset_end
reset_begin:
 full_save
reset_restore:
 bl .
reset_state:
 adrp x9, 0
 str xzr, [x9, #0x460]
 full_restore
 stp x20, x19, [sp, #-32]!
reset_back:
 b .
reset_end:

.global finished_begin, finished_restore, finished_state, finished_back, finished_end
finished_begin:
 full_save
 mov x0, x27 // native registry result is the live question MessageView
finished_restore:
 bl .
finished_state:
 adrp x9, 0
 str xzr, [x9, #0x460]
 full_restore
 mov x24, x25
finished_back:
 b .
finished_end:

.global map_destroy_begin, map_destroy_state, map_destroy_back, map_destroy_end
map_destroy_begin:
 small_save
map_destroy_state:
 adrp x9, 0
 str xzr, [x9, #0x460]
 small_restore
 str x19, [sp, #-32]!
map_destroy_back:
 b .
map_destroy_end:

.global context_destroy_begin, context_destroy_state, context_destroy_back, context_destroy_end
context_destroy_begin:
 small_save
context_destroy_state:
 adrp x9, 0
 ldr x8, [x9, #0x460]
 cmp x8, x0
 b.ne context_destroy_done
 str xzr, [x9, #0x460]
context_destroy_done:
 small_restore
 sub sp, sp, #96
context_destroy_back:
 b .
context_destroy_end:

.global center_begin, center_state, center_back, center_end
center_begin:
 full_save
center_state:
 adrp x9, 0
 ldr x8, [x9, #0x460]
 cmp x8, x19
 b.ne center_done
 // Consume before any validation or call; a failed layout cannot mark a reuse.
 str xzr, [x9, #0x460]
 cbz x19, center_done
 ldr x0, [x19, #0xe8]
 cbz x0, center_done
 ldr x8, [x0]
 cbz x8, center_done
 ldr x8, [x8, #0x28]
 cbz x8, center_done
 // Native window dimensions are at the intercepted frame's SP+0x20.
 ldr s1, [sp, #864]
 fcmp s1, #0.0
 b.le center_done
 b.vs center_done
 mov w9, #1920
 scvtf s2, w9
 fcmp s1, s2
 b.gt center_done
 fmov s2, #0.5
 fmul s1, s1, s2
 // Stock corner pattern3 moves N_cursorParent +45 and mirrors W_window_00.
 // Its center is rootX+45-width/2; this is an authored offset, not .75 scale.
 mov w9, #355 // authored45 + shared question/choices left offset310
 scvtf s2, w9
 fsub s1, s1, s2
 // Native anchoring refreshed this cache during setup. Positive native Y
 // points up; move both dialog parts +64 while preserving z/w bit-for-bit.
 ldr q0, [x19, #0x460]
 mov v0.s[0], v1.s[0]
 dup s1, v0.s[1]
 mov w9, #64
 scvtf s2, w9
 fadd s1, s1, s2
 mov v0.s[1], v1.s[0]
 str q0, [sp, #768]
 str q0, [x19, #0x460]
 add x1, x19, #0xa8
 add x2, sp, #768
 blr x8
center_done:
 full_restore
 ldr w21, [x19, #0xf0] // displaced original
center_back:
 b .
center_end:

// All four generic context-layout entry paths converge here. The intended
// async MessageView opener is the only matched-token setup allowed to survive.
// Its parent's original 32-byte frame contains caller LR at oldSP+24.
.global setup_begin, setup_state, setup_inner, setup_outer, setup_back, setup_end
setup_begin:
 small_save
setup_state:
 adrp x9, 0
 ldr x8, [x9, #0x460]
 cmp x8, x0
 b.ne setup_done
 cbz x8, setup_done
setup_inner:
 adrp x10, 0
 add x10, x10, #0x22c
 cmp x30, x10
 b.ne setup_clear
setup_outer:
 adrp x10, 0
 add x10, x10, #0x2d0
 ldr x8, [sp, #72]
 cmp x8, x10
 b.eq setup_done
setup_clear:
 str xzr, [x9, #0x460]
setup_done:
 small_restore
 stp x20, x19, [sp, #-32]!
setup_back:
 b .
setup_end:


// Restore before the MessageView releases its visible question actor/layout.
.global actor_release_begin, actor_release_restore, actor_release_back, actor_release_end
actor_release_begin:
 full_save
actor_release_restore:
 bl .
 full_restore
 str x19, [sp, #-32]!
actor_release_back:
 b .
actor_release_end:

.global view_destroy_begin, view_destroy_restore, view_destroy_back, view_destroy_end
view_destroy_begin:
 full_save
view_destroy_restore:
 bl .
 full_restore
 sub sp, sp, #96
view_destroy_back:
 b .
view_destroy_end:

// x0 is a LIVE MessageView. Its base-view pane_all is hidden: use only the
// independently loaded visible actor +5b0 -> raw layout +c8 -> raw pane "all".
// Return1 only after shifting the question; choices are armed only on success.
.global question_apply_begin, question_apply_state, question_apply_restore
.global question_apply_lookup, question_apply_end
question_apply_begin:
 full_save
 mov x19, x0
question_apply_state:
 adrp x9, 0
 mov x20, x9
 cbz x19, question_apply_fail
 ldr x8, [x20, #0x468]
 cbz x8, question_apply_ready
 cmp x8, x19
 b.ne question_apply_fail // never replace another live owner's restore record
 mov x0, x19
question_apply_restore:
 bl .
question_apply_ready:
 ldr x21, [x19, #0x5b0]
 cbz x21, question_apply_fail
 ldr x22, [x21, #0xc8]
 cbz x22, question_apply_fail
 ldr x8, [x22, #0x88]
 cbz x8, question_apply_fail
 ldr x8, [x8, #0x18]
 cbz x8, question_apply_fail
 mov w8, #0x6c61
 movk w8, #0x6c, lsl #16 // "all" plus NUL, no global string lifetime
 str w8, [sp, #768]
 mov x0, x22
 add x1, sp, #768
question_apply_lookup:
 bl .
 cbz x0, question_apply_fail
 mov x23, x0
 ldr w24, [x23, #0x30]
 ldr w25, [x23, #0x34]
 ubfx w8, w24, #23, #8
 cmp w8, #255
 b.eq question_apply_fail
 ubfx w8, w25, #23, #8
 cmp w8, #255
 b.eq question_apply_fail
 add x8, x20, #0x470
 stp x21, x22, [x8]
 str x23, [x20, #0x480]
 str w24, [x20, #0x488]
 str w25, [x20, #0x48c] // existing record padding now holds original Y bits
 fmov s0, w24
 mov w8, #310
 scvtf s1, w8
 fsub s0, s0, s1
 str s0, [x23, #0x30]
 fmov s0, w25
 mov w8, #64
 scvtf s1, w8
 fadd s0, s0, s1
 str s0, [x23, #0x34] // positive Y is up; preserve physical Z exactly
 ldrb w8, [x23, #0x58]
 orr w8, w8, #0x10
 strb w8, [x23, #0x58]
 str x19, [x20, #0x468]
 mov x0, #1
 b question_apply_return
question_apply_fail:
 mov x0, #0
question_apply_return:
 str x0, [sp] // full_restore returns result while preserving all other state
 full_restore
 ret
question_apply_end:

// Match owner first; dereference only its current actor/layout, and compare all
// cached identities before writing. A mismatch consumes the record without
// touching replacement objects. No saved pointer is ever dereferenced.
.global question_restore_begin, question_restore_state, question_restore_lookup
.global question_restore_end
question_restore_begin:
 full_save
 mov x19, x0
question_restore_state:
 adrp x9, 0
 mov x20, x9
 ldr x8, [x20, #0x468]
 cbz x8, question_restore_done
 cmp x8, x19
 b.ne question_restore_done
 str xzr, [x20, #0x468]
 ldr x21, [x19, #0x5b0]
 ldr x8, [x20, #0x470]
 cmp x21, x8
 b.ne question_restore_clear
 cbz x21, question_restore_clear
 ldr x22, [x21, #0xc8]
 ldr x8, [x20, #0x478]
 cmp x22, x8
 b.ne question_restore_clear
 cbz x22, question_restore_clear
 ldr x8, [x22, #0x88]
 cbz x8, question_restore_clear
 ldr x8, [x8, #0x18]
 cbz x8, question_restore_clear
 mov w8, #0x6c61
 movk w8, #0x6c, lsl #16
 str w8, [sp, #768]
 mov x0, x22
 add x1, sp, #768
question_restore_lookup:
 bl .
 ldr x8, [x20, #0x480]
 cmp x0, x8
 b.ne question_restore_clear
 cbz x0, question_restore_clear
 ldr w8, [x20, #0x488]
 ldr w9, [x20, #0x48c]
 str w8, [x0, #0x30]
 str w9, [x0, #0x34]
 ldrb w8, [x0, #0x58]
 orr w8, w8, #0x10
 strb w8, [x0, #0x58]
question_restore_clear:
 add x8, x20, #0x470
 stp xzr, xzr, [x8]
 stp xzr, xzr, [x8, #16]
question_restore_done:
 full_restore
 ret
question_restore_end:


// Concrete deleting destructor bypasses the shared slot0 destructor.
.global small_view_destroy_begin, small_view_destroy_restore, small_view_destroy_back, small_view_destroy_end
small_view_destroy_begin:
 full_save
small_view_destroy_restore:
 bl .
 full_restore
 str x19, [sp, #-32]!
small_view_destroy_back:
 b .
small_view_destroy_end:


// Concrete deleting destructor bypasses the shared slot0 destructor.
.global map_view_destroy_begin, map_view_destroy_restore, map_view_destroy_back, map_view_destroy_end
map_view_destroy_begin:
 full_save
map_view_destroy_restore:
 bl .
 full_restore
 str x19, [sp, #-32]!
map_view_destroy_back:
 b .
map_view_destroy_end:
