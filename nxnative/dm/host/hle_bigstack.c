// Big-stack entry (hle.h HLE_FORCE_BIG): a take-over function runs directly on the stack of the guest thread that calls it, and the stack a game gives a thread can be small --
// the save thread of Super Mario 3D World + Bowser's Fury has only 8 KB (CreateThread stack top 0x…9fe0, crash 0x21a0 below it); when it calls fs::MountSaveData,
// the host's mount path (two 1 KB-class path buffers in h_fs_MountSave + two 1100-byte ones in mount_ex + snprintf) ran past the stack bottom, SIGBUS in __vfprintf.
// On hardware this call is one IPC that needs a few hundred bytes of stack; the host's file system take-overs size their buffers by PATH_MAX, and one file open takes 6-7 KB (-fstack-usage: OpenFile 1.3 KB -> host_path_ex 1.9 KB -> path_component 3.2 KB).
// How: what gets registered is a static stub (one per take-over function, which loads the implementation's address into x16 and jumps to dm_bigstack_enter). The entry looks at the current sp: inside the guest address block (a guest thread stack)
// it switches to this thread's host stack (512 KB, mapped on first use, with a guard page), calls the implementation with x0-x8 / d0-d7 untouched, and switches back after it returns; outside the guest block (a host thread, or already on the host stack) it jumps straight through.
// The implementation's own return address is then the instruction after the entry's call, not the game's call site: the entry keeps the game's return address beside the saved sp at the top of the host stack,
// and dm_bigstack_caller (hle.h) gives it back, so take-overs that log their call site (audio Start / Stop / Close) name the game's code on either path.
// Only register arguments are carried over: functions with more than 8 integer / 8 floating-point arguments, or variadic ones reading from the stack, cannot use it.
// iOS does not allow generating executable code at run time, so the stubs are generated at compile time by the macro, not written at run time as DM_HLECOUNT does
// Log lines take the same entry (dm_log below, dm.h LOG): any take-over may log, and formatting one line takes about 2.7 KB of stack, so a line logged on a guest stack is
// written on the host stack whether or not its take-over is registered through HLE_FORCE_BIG (the controller applet's stand-in from a game thread of Drag x Drive, PR #1943)
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <sys/mman.h>
#define DM_LOG_IMPL   // dm_log is defined here, not by dm.h's weak definition
#include "dm.h"

int dm_guest_as_contains(uintptr_t a);   // hle_svc.c

#define BS_SIZE (512u << 10)
#define BS_GUARD 16384u
static pthread_key_t g_bs_key;
static pthread_once_t g_bs_once = PTHREAD_ONCE_INIT;
static void bs_free(void *top) { if (top) munmap((uint8_t *)top - BS_SIZE - BS_GUARD, BS_SIZE + BS_GUARD); }
static void bs_init(void) { if (pthread_key_create(&g_bs_key, bs_free)) die("big stack pthread_key_create"); }

// sp inside the guest address block -> the top of this thread's host stack (16-byte aligned); otherwise 0 (no switch)
uintptr_t dm_bigstack_top(uintptr_t sp);
uintptr_t dm_bigstack_top(uintptr_t sp) {
    if (!dm_guest_as_contains(sp)) return 0;
    pthread_once(&g_bs_once, bs_init);
    uint8_t *top = pthread_getspecific(g_bs_key);
    if (!top) {
        uint8_t *m = mmap(NULL, BS_SIZE + BS_GUARD, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (m == MAP_FAILED) { fputs("[dm] [RED] big stack mapping failed, staying on the guest stack this time\n", stderr); return 0; }   // not LOG: its dm_log comes back here for a stack
        mprotect(m, BS_GUARD, PROT_NONE);   // guard page: running off the host stack itself crashes here instead of quietly corrupting another mapping
        top = m + BS_GUARD + BS_SIZE;
        pthread_setspecific(g_bs_key, top);
    }
    return (uintptr_t)top;
}

// x16 = implementation. Frame (on the original stack, 0xa0 bytes): +0x00 x0-x8, x16, +0x50 d0-d7, +0x90 x29 / x30. After the switch the original sp and the game's return address are stored at the new stack top; the sp is restored when the implementation returns
__asm__(
    ".text\n"
    ".p2align 2\n"
    ".globl " DM_ASM_SYM("dm_bigstack_enter") "\n"
    DM_ASM_PRIVATE " " DM_ASM_SYM("dm_bigstack_enter") "\n"
    DM_ASM_SYM("dm_bigstack_enter") ":\n"
    "    sub sp, sp, #0xa0\n"
    "    stp x29, x30, [sp, #0x90]\n"
    "    add x29, sp, #0x90\n"
    "    stp x0, x1, [sp, #0x00]\n"
    "    stp x2, x3, [sp, #0x10]\n"
    "    stp x4, x5, [sp, #0x20]\n"
    "    stp x6, x7, [sp, #0x30]\n"
    "    stp x8, x16, [sp, #0x40]\n"
    "    stp d0, d1, [sp, #0x50]\n"
    "    stp d2, d3, [sp, #0x60]\n"
    "    stp d4, d5, [sp, #0x70]\n"
    "    stp d6, d7, [sp, #0x80]\n"
    "    mov x0, sp\n"
    "    bl " DM_ASM_SYM("dm_bigstack_top") "\n"
    "    mov x17, x0\n"
    "    ldp x0, x1, [sp, #0x00]\n"
    "    ldp x2, x3, [sp, #0x10]\n"
    "    ldp x4, x5, [sp, #0x20]\n"
    "    ldp x6, x7, [sp, #0x30]\n"
    "    ldp x8, x16, [sp, #0x40]\n"
    "    ldp d0, d1, [sp, #0x50]\n"
    "    ldp d2, d3, [sp, #0x60]\n"
    "    ldp d4, d5, [sp, #0x70]\n"
    "    ldp d6, d7, [sp, #0x80]\n"
    "    cbz x17, 1f\n"
    "    mov x9, sp\n"
    "    ldr x10, [x9, #0x98]\n"
    "    mov sp, x17\n"
    "    stp x9, x10, [sp, #-16]!\n"
    "    blr x16\n"
    ".globl " DM_ASM_SYM("dm_bigstack_ret") "\n"
#ifdef __APPLE__
    ".private_extern _dm_bigstack_ret\n"
#else
    ".hidden dm_bigstack_ret\n"
#endif
    DM_ASM_SYM("dm_bigstack_ret") ":\n"
    "    ldr x9, [sp]\n"
    "    mov sp, x9\n"
    "    ldp x29, x30, [sp, #0x90]\n"
    "    add sp, sp, #0xa0\n"
    "    ret\n"
    "1:\n"
    "    ldp x29, x30, [sp, #0x90]\n"
    "    add sp, sp, #0xa0\n"
    "    br x16\n");

// The return address inside an implementation that came through the switch is _dm_bigstack_ret; the game's own is in the slot the entry stored below this thread's host stack top. Only the outermost
// take-over of a thread switches (a nested one already runs off the guest block and is jumped to directly), so that slot belongs to the call in progress
void *dm_bigstack_caller(void *ra) {
    extern const char dm_bigstack_ret[];
    void **top = ra == (void *)dm_bigstack_ret ? pthread_getspecific(g_bs_key) : NULL;   // set: a switch happened on this thread
    return top ? top[-1] : ra;
}

// A log line (dm.h LOG). The variable arguments stay where the caller put them (on its stack, which stays mapped); only the formatting moves: log_emit is entered through
// dm_bigstack_enter as a take-over is, with the argument list by address, so on a guest stack it runs on the host stack and anywhere else it is jumped to directly
// Lines are handed to a writer thread (DM_LOG_ASYNC, start-up; on by default on Android, =0: written by the caller as before). On Android stderr is files/log.txt on
// shared storage, line-buffered: every line was a write() by the thread that logged it, under the stderr lock, and one could take many milliseconds. Breath of the Wild
// on the Odin 3 ran a 27 ms frame every 70 frames, the cadence of a statistics line of the replay thread. The caller formats the line into a ring (a short mutex);
// a line too long for the ring's slot, a full ring or no writer yet goes the old way after the queued lines (order kept). dm_log_flush writes what is queued (the crash
// handler, before _exit), taking the lock only by trylock so a signal cannot wait on a writer it interrupted
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
enum { LOGQ = 1 << 18, LOGLINE = 4096 };
static char *g_lq; static size_t g_lq_r, g_lq_w; static int g_lq_mode = -1; static pthread_mutex_t g_lq_mu = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t g_lq_cv = PTHREAD_COND_INITIALIZER, g_lq_room = PTHREAD_COND_INITIALIZER;
static void lq_out(size_t r, size_t w) {   // (the ring's bytes [r, w), wrapped)
    flockfile(stderr);
    while (r < w) { size_t a = r % LOGQ, n = w - r; if (n > LOGQ - a) n = LOGQ - a; fwrite(g_lq + a, 1, n, stderr); r += n; }
    fflush(stderr); funlockfile(stderr);
}
static void *lq_thread(void *arg) {
#ifdef __APPLE__
    (void)arg; pthread_setname_np("dm log");
#else
    (void)arg; pthread_setname_np(pthread_self(), "dm log");
#endif
    for (;;) { pthread_mutex_lock(&g_lq_mu); while (g_lq_r == g_lq_w) pthread_cond_wait(&g_lq_cv, &g_lq_mu);
        size_t r = g_lq_r, w = g_lq_w; pthread_mutex_unlock(&g_lq_mu);
        lq_out(r, w);
        pthread_mutex_lock(&g_lq_mu); g_lq_r = w; pthread_cond_broadcast(&g_lq_room); pthread_mutex_unlock(&g_lq_mu); }
    return NULL;
}
void dm_log_flush(void) {
    if (g_lq_mode != 1) return;
    for (int i = 0; i < 50; i++) {   // up to ~100 ms: the writer may be in the middle of a write (it holds no lock then)
        if (pthread_mutex_trylock(&g_lq_mu)) { struct timespec t = {0, 2000000}; nanosleep(&t, NULL); continue; }
        size_t r = g_lq_r, w = g_lq_w; g_lq_r = w; pthread_mutex_unlock(&g_lq_mu);
        if (r == w) return;
        lq_out(r, w); return; }
}
static void log_emit(const char *fmt, va_list *ap) __attribute__((used));
static void log_emit(const char *fmt, va_list *ap) {
    if (g_lq_mode < 0) { pthread_mutex_lock(&g_lq_mu);
        if (g_lq_mode < 0) { const char *e = getenv("DM_LOG_ASYNC");
#ifdef __ANDROID__
            int on = !(e && *e == '0');
#else
            int on = e && *e == '1';
#endif
            pthread_t t; g_lq = on ? malloc(LOGQ) : NULL; g_lq_mode = on && g_lq && !pthread_create(&t, NULL, lq_thread, NULL) ? 1 : 0; if (g_lq_mode == 1) pthread_detach(t); }
        pthread_mutex_unlock(&g_lq_mu); }
    if (g_lq_mode == 1) {
        char line[LOGLINE]; va_list c; va_copy(c, *ap); int n = vsnprintf(line, sizeof line - 1, fmt, c); va_end(c);
        if (n >= 0 && n < (int)sizeof line - 1) { line[n++] = '\n';
            pthread_mutex_lock(&g_lq_mu);
            while (g_lq_w - g_lq_r + (size_t)n > LOGQ) pthread_cond_wait(&g_lq_room, &g_lq_mu);   // (a full ring: the writer is behind; wait for room rather than reorder)
            for (int i = 0; i < n; i++) g_lq[(g_lq_w + (size_t)i) % LOGQ] = line[i];
            g_lq_w += (size_t)n; pthread_cond_signal(&g_lq_cv); pthread_mutex_unlock(&g_lq_mu); return; }
        // a longer line: after the queued ones, by the caller
        pthread_mutex_lock(&g_lq_mu); while (g_lq_r != g_lq_w) pthread_cond_wait(&g_lq_room, &g_lq_mu);
        flockfile(stderr); vfprintf(stderr, fmt, *ap); fputc('\n', stderr); funlockfile(stderr); pthread_mutex_unlock(&g_lq_mu); return;
    }
    flockfile(stderr); vfprintf(stderr, fmt, *ap); fputc('\n', stderr); funlockfile(stderr);
}
void log_emit_bs(const char *fmt, va_list *ap);
__asm__(".text\n.p2align 2\n.globl " DM_ASM_SYM("log_emit_bs") "\n" DM_ASM_PRIVATE " " DM_ASM_SYM("log_emit_bs") "\n" DM_ASM_SYM("log_emit_bs") ":\n"
        "    adrp x16, " DM_ASM_PAGE("log_emit") "\n    add x16, x16, " DM_ASM_PAGEOFF("log_emit") "\n    b " DM_ASM_SYM("dm_bigstack_enter") "\n");   // (dm.h DM_ASM_*: Mach-O and ELF)
void dm_log(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt);
    log_emit_bs(fmt, &ap);
    va_end(ap);
}
