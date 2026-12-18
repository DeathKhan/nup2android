// PLA 1.1.1 only. Source for research_shortcut_patches.py's machine words.
// Rebuild: clang --target=aarch64-linux-gnu -c this-file -o dist/research.o
.text
.global menu, dispatch, request, launch, child
// Replaces the trailing Cancel only for real Pokemon menus with Summary.
// x8 = trailing action destination; x24 = row, actions +2c..44.
menu:
    mov w9, #2
    add x10, x24, #0x2c
    mov w11, #6
1:  ldr w12, [x10], #4
    cmp w12, #6
    b.eq 2f
    subs w11, w11, #1
    b.ne 1b
    b stock_menu_return
2:  mov w9, #7
    b stock_menu_return
// Preserve every stock action; research takes the existing Summary lifecycle.
dispatch:
    cmp w0, #7
    b.eq 3f
    sub w8, w0, #2
    b stock_dispatch_return
3:  b stock_summary_route
// x19 = context state; x20 = original pane; x0=data,w1=party,w2=index.
request:
    stp x29, x30, [sp, #-0x30]!
    stp x0, x2, [sp, #0x10]
    bl stock_request_summary
    ldr x0, [x19, #0x90]
    bl stock_selected_action
    cmp w0, #7
    b.ne 4f
    // The same save object and getter used by stock menu builder 1115c54.
    adrp x9, save_got
    ldr x9, [x9, #0x560]
    cbz x9, 4f
    ldr x9, [x9]
    cbz x9, 4f
    ldr x9, [x9, #0x248]
    cbz x9, 4f
    ldrb w2, [x9, #0x4a9]
    mov w1, w20
    ldr w3, [sp, #0x18]
    ldr x0, [x19, #0x90]
    bl stock_selected_pokemon
    cbz x0, 4f
    str x0, [sp, #0x20]
    bl stock_species
    cbz w0, 4f
    ldr x9, [sp, #0x10]
    str w0, [x9, #0x7c] // SummaryParam padding; used only while tagged.
    ldr x0, [sp, #0x20]
    bl stock_dex_flag
    ldr x9, [sp, #0x10]
    and w0, w0, #1
    strb w0, [x9, #0x91]
    ldr w10, [x9, #0x78]
    orr w10, w10, #0x100
    str w10, [x9, #0x78]
4:  ldp x29, x30, [sp], #0x30
    ret
// Original Summary child call signature, including weak output via x8.
// A tagged SummaryParam requests the Pokedex. Clear the tag before any return.
launch:
    ldr x9, [x4]
    ldr w10, [x9]
    tbz w10, #8, 9f
    and w10, w10, #0xfffffeff
    str w10, [x9]
    adrp x10, ui_got
    ldr x10, [x10, #0x698]
    cbz x10, 8f
    ldr x10, [x10]
    cbz x10, 8f
    ldr x10, [x10, #0x50]
    cbz x10, 8f
    mov w11, #0x2e04
    add x10, x10, x11
    // Same persistent launch parameter and writes as stock target shortcut.
    mov w11, #2
    str w11, [x10]
    ldr w11, [x9, #4]
    str w11, [x10, #4]
    ldrb w11, [x9, #0x19]
    strb w11, [x10, #0x1c]
    str wzr, [x9, #4]
    strb wzr, [x9, #0x19]
    stp x29, x30, [sp, #-0x20]!
    str x10, [sp, #0x10]
    add x4, sp, #0x10
    bl child
    ldp x29, x30, [sp], #0x20
    ret
8:  str wzr, [x9, #4]
    strb wzr, [x9, #0x19]
9:  b stock_summary_child
// Equivalent to native 1088efc, using the Pokedex factory and weak getter.
// Generic parent attachment and reference cleanup remain native semantics.
child:
    sub sp, sp, #0x60
    str x25, [sp, #0x10]
    stp x24, x23, [sp, #0x20]
    stp x22, x21, [sp, #0x30]
    stp x20, x19, [sp, #0x40]
    stp x29, x30, [sp, #0x50]
    mov x21, x5
    mov x23, x4
    mov x24, x3
    mov w20, w2
    mov x25, x1
    mov x19, x0
    mov x22, x8
    bl stock_can_attach
    tbz w0, #0, 13f
    // A child does not pass through the root application resource group.
    // Slot 5 is poke_dex.gfpak; use its native load-and-ready operation
    // before Pokédex initialization reads shared layout FlatBuffers.
    adrp x9, ui_got
    ldr x9, [x9, #0x698]
    ldr x9, [x9]
    ldr x9, [x9, #0x50]
    ldr x0, [x9, #0x48]
    cbz x0, 13f
    mov w1, #5
    bl stock_load_resource
    add x8, sp, #0x18
    mov x0, x25
    mov x1, x24
    // Pokédex is an activate-on-open controller. Summary supplies false,
    // which skips its OnOpen and leaves the initial state pointer null.
    // The stock child manager opens state 5 and clears this flag on close.
    mov w9, #1
    strb w9, [sp]
    mov x2, sp
    mov x3, x23
    bl stock_dex_factory
    ldr x0, [sp, #0x18]
    mov x8, x22
    bl stock_dex_weak
    ldr x8, [sp, #0x18]
    and w2, w20, #0xff
    add x1, sp, #8
    mov x0, x19
    mov w3, wzr
    str xzr, [sp, #0x18]
    str x8, [sp, #8]
    bl stock_attach
    ldr x0, [sp, #8]
    cbz x0, 12f
    ldr x8, [x0, #0x58]
    add x9, x8, #0xc
10: ldaxr w10, [x9]
    subs w10, w10, #1
    stlxr w11, w10, [x9]
    cbnz w11, 10b
    b.ne 12f
    str xzr, [x8, #0x18]
    ldr x8, [x0]
    ldr x8, [x8, #0x20]
    blr x8
12: ldp x29, x30, [sp, #0x50]
    ldr x25, [sp, #0x10]
    ldp x20, x19, [sp, #0x40]
    ldp x22, x21, [sp, #0x30]
    ldp x24, x23, [sp, #0x20]
    add sp, sp, #0x60
    ret
13: stp xzr, xzr, [x22]
    b 12b
.global bag_menu, bag_dispatch, bag_request
// Field satchel party menu: preserve all actions and replace only Cancel.
bag_menu:
    add x9, x23, #0x2c
    mov w10, #7
    mov w12, wzr
    mov x13, xzr
14: ldr w11, [x9]
    cmp w11, #6
    cset w14, eq
    orr w12, w12, w14
    cmp w11, #2
    csel x13, x9, x13, eq
    add x9, x9, #4
    subs w10, w10, #1
    b.ne 14b
    cbz w12, 15f
    cbz x13, 15f
    mov w11, #7
    str w11, [x13]
15: add x8, x19, #0x50
    b stock_bag_menu_return
bag_dispatch:
    cmp w21, #7
    b.eq 16f
    sub w8, w21, #2
    b stock_bag_dispatch_return
16: b stock_bag_summary_route
bag_request:
    stp x29, x30, [sp, #-0x30]!
    stp x0, x1, [sp, #0x10]
    bl stock_bag_request_summary
    cmp w21, #7
    b.ne 17f
    ldr x0, [x19, #0x1a8]
    mov w1, #1
    mov w2, wzr
    ldr w3, [sp, #0x18]
    bl stock_selected_pokemon
    cbz x0, 17f
    str x0, [sp, #0x20]
    bl stock_species
    cbz w0, 17f
    ldr x9, [sp, #0x10]
    str w0, [x9, #0xac]
    ldr x0, [sp, #0x20]
    bl stock_dex_flag
    ldr x9, [sp, #0x10]
    and w0, w0, #1
    strb w0, [x9, #0xc1]
    ldr w10, [x9, #0xa8]
    orr w10, w10, #0x100
    str w10, [x9, #0xa8]
17: ldp x29, x30, [sp], #0x30
    ret
