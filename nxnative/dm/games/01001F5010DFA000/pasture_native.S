.text
.p2align 2
.global pasture_menu_hook
pasture_menu_hook:
    mov x1,x20
    b pasture_menu
.global pasture_dispatch_hook
pasture_dispatch_hook:
    cmp w0,#10
    b.lo 1f
    cmp w0,#13
    b.hi 1f
    stp x29,x30,[sp,#-16]!
    mov w1,w0
    mov x0,x19
    bl pasture_action
    ldp x29,x30,[sp],#16
1:
    ldr x0,[x19,#0x90]
    b dispatch_return
