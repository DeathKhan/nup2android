// PLA1.1.1 direct travel: exact private command -> async action -> one map.
// state+440 pending argument; +444 awaiting map; +448 action token;
// +450 bound model; +458 original field region+1. No object is dereferenced via
// these tokens. Map+88 becomes selected region and is not source provenance.
.text
.p2align 2
.macro save
    sub sp, sp, #64
    stp x8, x9, [sp]
    stp x10, x11, [sp, #16]
    stp x12, x13, [sp, #32]
    mrs x8, nzcv
    str x8, [sp, #48]
.endm
.macro restore
    ldr x8, [sp, #48]
    msr nzcv, x8
    ldp x12, x13, [sp, #32]
    ldp x10, x11, [sp, #16]
    ldp x8, x9, [sp]
    add sp, sp, #64
.endm
.macro clear
    stp xzr, xzr, [x9]
    stp xzr, xzr, [x9, #16]
.endm
.global marker_begin, marker_state, marker_back, marker_end
marker_begin:
    save
marker_state:
    adrp x9, 0
    add x9, x9, #0x440
    clear
    cbz x1, marker_done
    ldp x10, x11, [x1, #0x78] // stock argument getter15780c8
    cbz x10, marker_done
    cmp x11, x10
    b.lo marker_done
    sub x11, x11, x10
    cmp x11, #8
    b.lo marker_done
    ldr x10, [x10]
    cbz x10, marker_done
    ldr x11, [x10, #0x68]
    cmp x11, #18
    b.ne marker_done
    ldr x11, [x10, #0x58]
    mov x12, #0x2e5d
    movk x12, #0x3dd0, lsl #16
    movk x12, #0x969c, lsl #32
    movk x12, #0x52cb, lsl #48
    cmp x11, x12
    b.ne marker_done
    ldr x10, [x10, #0x60]
    cbz x10, marker_done
    ldr x11, [x10]
    mov x12, #0x4c50
    movk x12, #0x5f41, lsl #16
    movk x12, #0x4544, lsl #32
    movk x12, #0x465f, lsl #48 // PLA_DE_F
    cmp x11, x12
    b.ne marker_done
    ldr x11, [x10, #8]
    mov x12, #0x6569
    movk x12, #0x646c, lsl #16
    movk x12, #0x7254, lsl #32
    movk x12, #0x7661, lsl #48 // ieldTrav
    cmp x11, x12
    b.ne marker_done
    ldrh w11, [x10, #16]
    mov w12, #0x6c65 // el
    cmp w11, w12
    b.ne marker_done
    mov w10, #1
    str w10, [x9]
marker_done:
    restore
    sub sp, sp, #0xa0 // displaced handler prologue
marker_back:
    b .
marker_end:

.global created_begin, created_state, created_back, created_end
created_begin:
    save
created_state:
    adrp x9, 0
    add x9, x9, #0x440
    ldr w10, [x9]
    clear
    cmp w10, #1
    b.ne created_done
    cbz x21, created_done // failed allocation cannot arm a later ordinary map
    str x21, [x9, #8] // freshly created async MapAction, before queue publication
created_done:
    restore
    mov x8, x20 // displaced result destination
created_back:
    b .
created_end:

.global returned_begin, returned_state, returned_back, returned_end
returned_begin:
    save
returned_state:
    adrp x9, 0
    add x9, x9, #0x440
    str wzr, [x9] // clear unconsumed marker if creation returned without object
    restore
    mov w0, #2
returned_back:
    b .
returned_end:

.global request_begin, request_state, request_back, request_end
request_begin:
    save
request_state:
    adrp x9, 0
    add x9, x9, #0x440
    ldr x10, [x9, #8]
    str wzr, [x9, #4]
    stp xzr, xzr, [x9, #16]
    cbz x10, request_done
    cmp x10, x19
    b.ne request_clear
    mov w10, #1
    str w10, [x9, #4] // this exact action is requesting departure UI mode3
    b request_done
request_clear:
    clear
request_done:
    restore
    mov w1, #3
request_back:
    b .
request_end:

.global opened_begin, opened_state, opened_back, opened_end
opened_begin:
    strb wzr, [x21, #0x350] // stock clears confirmation on every opening
    save
opened_state:
    adrp x9, 0
    add x9, x9, #0x440
    ldr w10, [x9, #4]
    ldr x11, [x9, #8]
    clear // consume once; every reinitialization invalidates earlier binding
    cmp w10, #1
    b.ne opened_done
    cbz x11, opened_done
    ldr w10, [x21, #0x80]
    cmp w10, #1
    b.ne opened_done
    ldr w10, [x21, #0x88] // source is still genuine here, before cursor updates
    cmp w10, #4
    b.hi opened_done
    str x11, [x9, #8]
    str x21, [x9, #16]
    add w10, w10, #1
    str w10, [x9, #24]
opened_done:
    restore
opened_back:
    b .
opened_end:

.global finished_begin, finished_state, finished_back, finished_end
finished_begin:
    save
finished_state:
    adrp x9, 0
    add x9, x9, #0x440
    // The UIResident child is pushed by2767174/c89c8c. Schedulerc89e68
    // only updates the top action; pending child275eeac returns0 through275f280.
    // Parent MapAction cannot reach this poll until that child completes.
    // Match stock MVN/AND bit0, although276b054 itself normalizes to0/1.
    tbnz w0, #0, finished_done
    // This global no-map result deliberately revokes any remaining capability,
    // including failed requests. State1 has no live MapAction pointer register.
    clear
finished_done:
    restore
    mvn w8, w0
finished_back:
    b .
finished_end:

.global query_begin, query_state, query_call, query_end
query_begin:
    save
query_state:
    adrp x9, 0
    add x9, x9, #0x440
    ldr x10, [x9, #16]
    cbz x10, query_done
    ldr x11, [x19, #0x5c0] // same model passed by1223f10/1246604
    cmp x10, x11
    b.ne query_done
    ldr w10, [x11, #0x80]
    cmp w10, #1
    b.ne query_done
    ldr w10, [x9, #24]
    sub w10, w10, #1
    cmp w10, #4
    b.hi query_done
    cmp w0, #4
    b.hi query_done
    cmp w1, #4
    b.hi query_done
    cbnz w3, query_done // world departure subset only; local/full lists untouched
    mov w1, w0 // enumerate chosen field as same-region; all native camp flags run
query_done:
    restore
query_call:
    b . // tail-call121c8b8, returning to the original callsite through x30
query_end:

.global departure_begin, departure_state, departure_back, departure_end
departure_begin:
    save
departure_state:
    adrp x9, 0
    add x9, x9, #0x440
    ldr x10, [x9, #16]
    cbz x10, departure_done
    cmp x10, x20
    b.ne departure_done
    ldr w10, [x9, #24]
    sub w10, w10, #1
    cmp w10, #4
    b.hi departure_done
    ldrb w10, [x20, #0x350]
    cbz w10, departure_done
    ldr w10, [x20, #0x80]
    cmp w10, #1
    b.ne departure_done
    ldr w10, [x20, #0x88] // now selected region; not source provenance
    cmp w10, #4
    b.hi departure_done
    mov x10, #0x1223
    movk x10, #0xd972, lsl #16
    movk x10, #0x6551, lsl #32
    movk x10, #0x4e79, lsl #48
    str x10, [sp] // restored x8 becomes the private confirmed-departure hash
departure_done:
    clear // both confirmation and cancellation end this exact map's capability
    restore
    str x8, [x0]
departure_back:
    b .
departure_end:
