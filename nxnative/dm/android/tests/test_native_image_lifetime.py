#!/usr/bin/env python3
"""Compile the production pin/identity implementation with a fake final retire."""
import argparse
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
source = (Path(__file__).resolve().parents[1] / "gfx_vk_tex.c").read_text()
body = source.split("// BEGIN native image lifetime API", 1)[1]
body = "\n".join(body.splitlines()[1:]).split("// END native image lifetime API.", 1)[0]
# Allocation, orphaning, and view-drop must each change the same identity.
assert source.count("native_image_changed(im);") == 3
args.out.mkdir(parents=True, exist_ok=True)
test = args.out / "t_native_image_lifetime.c"
test.write_text("""
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <pthread.h>
typedef struct { uint64_t native_view_generation, vkbytes, native_pin_bytes; uint32_t pins, native_pins; int orphan; } vkimg_t;
static pthread_mutex_t g_img_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t g_native_image_generation, g_native_image_pinned_bytes;
static int dropped;
#define die(...) abort()
static void img_drop(vkimg_t *im) { assert(!im->pins && im->orphan); dropped++; }
""" + body + """
static void *worker(void *p) {
    for (int i=0;i<10000;i++) { assert(vk_native_image_pin(p)); vk_native_image_unpin(p); }
    return NULL;
}
int main(void) {
    vkimg_t a={.vkbytes=100}, b={.vkbytes=200}; native_image_changed(&a); native_image_changed(&b);
    uint64_t first=vk_native_image_pin(&a), second=vk_native_image_pin(&b);
    assert(first && second && first!=second);
    assert(vk_native_image_pinned_bytes()==300);
    assert(vk_native_image_pin(&a)==first && vk_native_image_pinned_bytes()==300);
    vk_native_image_unpin(&a);
    native_image_resize(&a,400); assert(vk_native_image_pinned_bytes()==600);
    native_image_resize(&a,50); assert(vk_native_image_pinned_bytes()==600);
    native_image_changed(&a); assert(vk_native_image_identity(&a)!=first && a.pins==1);
    pthread_t t[2]; for(int i=0;i<2;i++) assert(!pthread_create(&t[i],NULL,worker,&a));
    for(int i=0;i<2;i++) pthread_join(t[i],NULL); assert(a.pins==1);
    a.orphan=1; native_image_changed(&a);
    assert(!vk_native_image_identity(&a) && !vk_native_image_pin(&a));
    vk_native_image_unpin(&a); assert(dropped==1 && !a.pins && !a.native_pins && vk_native_image_pinned_bytes()==200);
    vk_native_image_unpin(&b); assert(dropped==1 && !b.pins && !vk_native_image_pinned_bytes());
    assert(!vk_native_image_pin(NULL) && !vk_native_image_identity(NULL));
    vk_native_image_unpin(NULL);
    puts("native image lifetime: unique identities, view replacement, concurrent pins, promotion accounting, orphan retirement passed");
}
""")
binary = args.out / "t_native_image_lifetime"
subprocess.run(["cc", "-std=c11", "-O1", "-g", "-Wall", "-Werror",
                "-Wno-misleading-indentation", "-fsanitize=address,undefined",
                str(test), "-lpthread", "-o", str(binary)], check=True)
subprocess.run([str(binary)], check=True)
