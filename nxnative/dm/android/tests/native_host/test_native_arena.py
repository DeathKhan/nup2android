#!/usr/bin/env python3
"""Compile the real arena implementation, substituting deterministic Vulkan allocation/fence calls."""
from pathlib import Path
import subprocess
import argparse
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--vulkan-include",type=Path,required=True,help="Directory containing vulkan/vulkan.h")
args=ap.parse_args()
repo=Path(__file__).resolve().parents[5]
build=repo/"dist/native-host-test"
build.mkdir(parents=True,exist_ok=True)
src=(repo/"nxnative/dm/android/gfx_vk_core.c").read_text()
arena=src[src.index("static __thread vk_native_arena *g_native_arena;"):src.index("// ---------------- bounded staging (vk_stage_*)")]
desc=src[src.index("// BEGIN native arena descriptors"):src.index("// Immutable-content leases")]
# Verify allocator selection and retirement integration in the production entry points.
assert "if (g_native_arena) return native_arena_scratch" in arena
assert "if (g_native_arena) return native_arena_alloc_set" in desc
assert "slot_recycle(s);\n    native_arena_collect();" in src
assert "pthread_cond_broadcast(&g_done_cv); pthread_mutex_unlock(&g_done_mu);\n        native_arena_collect();" in src
preamble=r"""
#define VK_NO_PROTOTYPES
#define VK_USE_64_BIT_PTR_DEFINES 0
#include <vulkan/vulkan.h>
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define die(...) do { fprintf(stderr, __VA_ARGS__); abort(); } while (0)
#define VKCHK(x) assert((x) == VK_SUCCESS)
#define VKLOG(...) do { if (0) fprintf(stderr, __VA_ARGS__); } while (0)
#define SCRATCH_BLOCK (8u << 20)
#define POOL_USAGE (VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT)
#define BDA_ALLOC_FLAGS(next) VkMemoryAllocateFlagsInfo bda_fl = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO, (next), VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT, 0}; void *bda_next = V.has_bda ? (void *)&bda_fl : (void *)(next)
enum { DP_TYPES=10 };
typedef struct { VkBuffer b; VkDeviceMemory m; uint8_t *p; VkDeviceSize size,used; uint32_t idle; } scratch_blk;
typedef struct { scratch_blk *blk; int nblk,capblk; } vksub_t;
typedef struct vk_native_arena vk_native_arena;
static struct { VkDevice dev; int has_bda; } V={.has_bda=1};
static vksub_t slot;
static vksub_t *cur(void) { return &slot; }
static VkDeviceSize scratch_cap(void) { return 256u << 20; }
static __thread const char *vk_mem_tag;
static uint32_t vk_mem_type(uint32_t a,uint32_t b,uint32_t c) { (void)a;(void)b;(void)c;return 0; }
static _Atomic uint64_t done;
static uint64_t vk_fence_done(void) { return atomic_load(&done); }
static unsigned next_id=1, buffers_alive, memories_alive, pools_alive, alloc_calls, normal_desc_calls;
static struct { uint64_t size; void *p; unsigned live, mapped; } object[4096];
static struct { unsigned live,used,capacity; uint32_t count[DP_TYPES]; } pool[4096];
static struct { unsigned pool, live; uint64_t contents; } set[4096];
static VkResult vkCreateBuffer(VkDevice d,const VkBufferCreateInfo *i,const VkAllocationCallbacks *a,VkBuffer *b) {
    (void)d;(void)a;assert(i->usage & VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT);assert(i->usage & VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT);
    *b=next_id++;object[*b].size=i->size;object[*b].live=1;buffers_alive++;return VK_SUCCESS;
}
static void vkGetBufferMemoryRequirements(VkDevice d,VkBuffer b,VkMemoryRequirements *r) {
    (void)d;assert(object[b].live);*r=(VkMemoryRequirements){object[b].size,256,1};
}
static VkResult vkAllocateMemory(VkDevice d,const VkMemoryAllocateInfo *i,const VkAllocationCallbacks *a,VkDeviceMemory *m) {
    (void)d;(void)a;assert(i->pNext);assert(((VkMemoryAllocateFlagsInfo*)i->pNext)->flags & VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT);
    *m=next_id++;object[*m].p=calloc(1,i->allocationSize);object[*m].size=i->allocationSize;object[*m].live=1;memories_alive++;return VK_SUCCESS;
}
static VkResult vkBindBufferMemory(VkDevice d,VkBuffer b,VkDeviceMemory m,VkDeviceSize o) {
    (void)d;assert(object[b].live && object[m].live && !o);return VK_SUCCESS;
}
static VkResult vkMapMemory(VkDevice d,VkDeviceMemory m,VkDeviceSize o,VkDeviceSize s,VkMemoryMapFlags f,void **p) {
    (void)d;(void)s;(void)f;assert(object[m].live && !object[m].mapped && !o);object[m].mapped=1;*p=object[m].p;return VK_SUCCESS;
}
static void vkUnmapMemory(VkDevice d,VkDeviceMemory m) { (void)d;assert(object[m].live && object[m].mapped);object[m].mapped=0; }
static void vkDestroyBuffer(VkDevice d,VkBuffer b,const VkAllocationCallbacks *a) {
    (void)d;(void)a;assert(object[b].live);object[b].live=0;buffers_alive--;
}
static void vkFreeMemory(VkDevice d,VkDeviceMemory m,const VkAllocationCallbacks *a) {
    (void)d;(void)a;assert(object[m].live && !object[m].mapped);free(object[m].p);object[m].p=NULL;object[m].live=0;memories_alive--;
}
static VkResult vkCreateDescriptorPool(VkDevice d,const VkDescriptorPoolCreateInfo *i,const VkAllocationCallbacks *a,VkDescriptorPool *p) {
    (void)d;(void)a;*p=next_id++;pool[*p].live=1;pool[*p].capacity=i->maxSets;pools_alive++;
    for (unsigned k=0;k<i->poolSizeCount;k++)pool[*p].count[i->pPoolSizes[k].type]=i->pPoolSizes[k].descriptorCount;
    return VK_SUCCESS;
}
static VkResult vkAllocateDescriptorSets(VkDevice d,const VkDescriptorSetAllocateInfo *i,VkDescriptorSet *s) {
    (void)d;assert(pool[i->descriptorPool].live);assert(i->descriptorSetCount==1);assert(pool[i->descriptorPool].used<pool[i->descriptorPool].capacity);
    *s=next_id++;set[*s].pool=i->descriptorPool;set[*s].live=1;pool[i->descriptorPool].used++;alloc_calls++;return VK_SUCCESS;
}
static void vkDestroyDescriptorPool(VkDevice d,VkDescriptorPool p,const VkAllocationCallbacks *a) {
    (void)d;(void)a;assert(pool[p].live);pool[p].live=0;pools_alive--;
    for (unsigned i=0;i<next_id;i++)if(set[i].pool==p)set[i].live=0;
}
static pthread_mutex_t g_dsl_mu=PTHREAD_MUTEX_INITIALIZER;
static int g_dsl_need, g_uab, g_desc_timing;
static uint64_t g_desc_alloc_calls,g_desc_alloc_sets,g_desc_alloc_ns;
static uint32_t needs[3][DP_TYPES]={{0},{[VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER]=2},{[VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER]=300}};
static void *nvn_hm_get(void *m,const VkDescriptorSetLayout *l) { (void)m; return *l<3 ? needs[*l] : NULL; }
static VkDescriptorSet descriptor_alloc_set(vksub_t *s,VkDescriptorSetLayout l) { assert(s==&slot);(void)l;normal_desc_calls++;return 4000; }
static uint64_t mem_diag_ns(void) { return 0; }
"""
tests=r"""
static void *contend_begin(void *v) {
    vk_native_arena *a=v;
    assert(!vk_native_arena_active());assert(!vk_native_arena_begin(a));
    vk_native_arena *other=vk_native_arena_create();assert(other);
    assert(vk_native_arena_begin(other));assert(vk_native_arena_active());
    vk_native_arena_end(other);vk_native_arena_destroy(other);return NULL;
}
int main(void) {
    assert(!vk_native_arena_begin(NULL));vk_native_arena_destroy(NULL);vk_native_arena_use(NULL,99);
    VkBuffer normal;VkDeviceSize no;uint8_t *normal_data=vk_scratch(32,16,&normal,&no);
    assert(no==0 && slot.nblk==1);memset(normal_data,0x31,32);
    assert(vk_alloc_set(1)==4000 && normal_desc_calls==1);
    vk_native_arena *a=vk_native_arena_create(),*b=vk_native_arena_create();assert(a&&b);
    assert(vk_native_arena_begin(a));assert(!vk_native_arena_begin(a));assert(!vk_native_arena_begin(b));
    pthread_t t;assert(!pthread_create(&t,NULL,contend_begin,a));assert(!pthread_join(t,NULL));
    VkBuffer ab,ab2;VkDeviceSize ao,ao2;uint8_t *ap=vk_scratch(17,16,&ab,&ao);
    assert(ab!=normal && ao==0 && a->blk[0].size==4096);memset(ap,0x52,17);
    vk_scratch(64,256,&ab2,&ao2);assert(ab2==ab && ao2==256);
    VkDescriptorSet aset[9];for(int i=0;i<9;i++){aset[i]=vk_alloc_set(1);set[aset[i]].contents=0xa0+i;}
    assert(a->ndp==5 && pool[a->dp[0].pool].count[VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER]==4);
    VkDescriptorSet big=vk_alloc_set(2);assert(a->ndp==6 && pool[set[big].pool].capacity==1);
    vk_scratch(4096,256,&ab2,&ao2);assert(ab2!=ab && a->blk[1].size==8192);
    uint64_t estimate=vk_native_arena_bytes(a);assert(estimate>4096+8192+300*128);
    vk_native_arena_end(a);assert(!vk_native_arena_active());assert(!vk_native_arena_begin(a));
    assert(vk_native_arena_begin(b));VkBuffer bb;VkDeviceSize bo;uint8_t *bp=vk_scratch(17,16,&bb,&bo);
    VkDescriptorSet bs=vk_alloc_set(1);memset(bp,0x63,17);set[bs].contents=0xb0;
    vk_native_arena_end(b);assert(bb!=ab && bs!=aset[0]);
    // Recycling the ordinary submission slot overwrites its storage, never either artifact's storage.
    slot.blk[0].used=0;VkBuffer recycled;VkDeviceSize ro;uint8_t *rp=vk_scratch(32,16,&recycled,&ro);
    memset(rp,0xee,32);assert(recycled==normal && rp==normal_data);
    for(int i=0;i<17;i++)assert(ap[i]==0x52 && bp[i]==0x63);
    for(int i=0;i<9;i++)assert(set[aset[i]].contents==(uint64_t)(0xa0+i) && set[aset[i]].live);
    vk_native_arena_use(a,5);vk_native_arena_use(a,8);vk_native_arena_use(a,6);
    vk_native_arena_use(b,6);unsigned before=buffers_alive;
    vk_native_arena_destroy(a);vk_native_arena_destroy(b);assert(buffers_alive==before);
    atomic_store(&done,6);native_arena_collect();
    assert(buffers_alive==before-1 && !set[bs].live && set[aset[0]].live && ap[0]==0x52);
    atomic_store(&done,7);native_arena_collect();assert(set[aset[0]].live);
    atomic_store(&done,8);native_arena_collect();
    assert(!set[aset[0]].live && !set[big].live && !pools_alive && buffers_alive==1 && memories_alive==1);
    vk_native_arena *c=vk_native_arena_create();assert(vk_native_arena_begin(c));
    VkBuffer cb;VkDeviceSize co;vk_scratch(65537,512,&cb,&co);assert(c->blk[0].size==69632);
    vk_scratch(65536,512,&cb,&co);assert(c->blk[1].size==65536);
    vk_native_arena_end(c);vk_native_arena_use(c,8);vk_native_arena_destroy(c);assert(buffers_alive==1);
    vk_native_arena *cancel=vk_native_arena_create();vk_native_arena_destroy(cancel);
    for(int i=0;i<slot.nblk;i++){vkUnmapMemory(V.dev,slot.blk[i].m);vkDestroyBuffer(V.dev,slot.blk[i].b,NULL);vkFreeMemory(V.dev,slot.blk[i].m,NULL);}
    free(slot.blk);assert(!buffers_alive && !memories_alive && !pools_alive && !g_native_retired);
    printf("PASS native arena: actual allocator source; TLS selection, sealed isolation, slot overwrite, 4 KiB growth, exact-layout pools, max-fence retirement, early cancellation, no leaked objects. Budget estimate=%llu bytes.\n",(unsigned long long)estimate);
    return 0;
}
"""
translation=build/"arena_lifetime.c"
translation.write_text(preamble+arena+desc+tests)
cmd=["cc","-std=gnu11","-g","-O1","-Wall","-Wextra","-Werror","-Wno-missing-field-initializers","-fsanitize=address,undefined","-fno-omit-frame-pointer","-I"+str(args.vulkan_include),str(translation),"-lpthread","-o",str(build/"arena_lifetime")]
subprocess.run(cmd,check=True)
subprocess.run([str(build/"arena_lifetime")],check=True)
print("Source: "+str(repo/"nxnative/dm/android/gfx_vk_core.c"))
print("Binary: "+str(build/"arena_lifetime"))

