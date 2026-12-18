#!/usr/bin/env python3
"""Exercise actual samples-passed segment bookkeeping with deterministic Vulkan calls."""
from pathlib import Path
import argparse
import os
import subprocess

ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--vulkan-include",type=Path,required=True,help="Directory containing vulkan/vulkan.h")
args=ap.parse_args()
repo=Path(__file__).resolve().parents[5]
out=repo/"dist/native-host-test";out.mkdir(parents=True,exist_ok=True)
core=(repo/"nxnative/dm/android/gfx_vk_core.c").read_text()
body=core[core.index("enum { OCC_BLOCK ="):core.index("// Run only after the owning submission")]
post_type=next(line for line in core.splitlines() if line.startswith("typedef struct") and "} post_op;" in line)
pre=r"""
#define VK_NO_PROTOTYPES
#define VK_USE_64_BIT_PTR_DEFINES 0
#include <vulkan/vulkan.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
#define VKLOG(...) ((void)0)
#define VKCHK(x) assert((x)==VK_SUCCESS)
#define die(...) do{fprintf(stderr,__VA_ARGS__);abort();}while(0)
"""
stub=r"""
typedef struct {
 VkCommandBuffer main;
 VkQueryPool *oq;int noq,capoq,nocc,nmain_used;
 struct {uint32_t first_q,last_q,begins,ends,first_block,last_block,resets;VkCommandBuffer reset_cb;} occ[2];
} vksub_t;
static vksub_t slot={.main=(VkCommandBuffer)(uintptr_t)1,.nmain_used=1};
static struct {VkDevice dev;int has_occ_precise;} V={.has_occ_precise=1};
static vksub_t *cur(void){return &slot;}
static VkCommandBuffer vk_upload_cmd(void){return (VkCommandBuffer)(uintptr_t)2;}
static post_op posts[32];static unsigned npost,creates,resets,begins,ends,active;
static VkQueryPool active_pool;static uint32_t active_query;
static void post(post_op p){assert(npost<32);posts[npost++]=p;}
static VkResult vkCreateQueryPool(VkDevice d,const VkQueryPoolCreateInfo *i,const VkAllocationCallbacks *a,VkQueryPool *p){
 (void)d;(void)a;assert(i->queryType==VK_QUERY_TYPE_OCCLUSION&&i->queryCount==256);*p=++creates;return VK_SUCCESS;
}
static void vkCmdResetQueryPool(VkCommandBuffer c,VkQueryPool p,uint32_t first,uint32_t n){
 assert(c==vk_upload_cmd()&&p>=1&&p<=creates&&!first&&n==256&&!active);resets++;
}
static void vkCmdBeginQuery(VkCommandBuffer c,VkQueryPool p,uint32_t q,VkQueryControlFlags flags){
 assert(c==slot.main&&p>=1&&p<=creates&&q<256&&flags==VK_QUERY_CONTROL_PRECISE_BIT&&!active);
 assert(resets>=p);active=1;active_pool=p;active_query=q;begins++;
}
static void vkCmdEndQuery(VkCommandBuffer c,VkQueryPool p,uint32_t q){
 assert(c==slot.main&&active&&p==active_pool&&q==active_query);active=0;ends++;
}
"""
tests=r"""
int main(void){
 assert(!vk_occ_counting()&&g_occ_active==-1&&!g_occ_completed);
 vk_occ_native_prepare();vk_occ_native_draws(8);vk_occ_draw();vk_occ_end();
 assert(!begins&&!ends&&!creates&&!npost&&!g_occ_draw_calls);
 vk_occ_reset();assert(vk_occ_counting()&&npost==1&&posts[0].kind==4);
 vk_occ_native_prepare();assert(!g_occ_draw_calls);
 if(!occ_mode()){
   assert(g_occ_active==-1&&!creates&&!begins);
   vk_occ_native_draws(0);vk_occ_end();assert(npost==1&&g_occ_active==-1);
   vk_occ_native_prepare();vk_occ_end();assert(npost==1&&g_occ_active==-1); // declined native execution adds no sample
   vk_occ_native_draws(7);assert(g_occ_active==-2);vk_occ_draw();assert(g_occ_draw_calls==8);
   vk_occ_native_prepare();assert(g_occ_draw_calls==8);
   vk_occ_end();assert(npost==2&&posts[1].kind==3&&posts[1].q==-1&&g_occ_active==-1);
   vk_occ_reset();assert(npost==3&&posts[2].kind==4&&vk_occ_counting());
   assert(!creates&&!resets&&!begins&&!ends);
   puts("PASS actual occlusion functions: diagnostic no-query mode adds no sample on prepare/refusal, and counts actual cold/hot draws without Vulkan queries.");return 0;
 }
 assert(g_occ_active==0&&slot.nocc==1&&creates==1&&resets==1&&begins==1&&!ends);
 assert(slot.occ[0].begins==1&&slot.occ[0].resets==1&&slot.occ[0].first_q==0&&slot.occ[0].last_q==0);
 uintptr_t first=g_occ_first_site;
 vk_occ_native_prepare();vk_occ_native_draws(0);assert(begins==1&&!g_occ_draw_calls&&g_occ_first_site==first);
 vk_occ_draw();assert(g_occ_draw_calls==1);first=g_occ_first_site;
 vk_occ_native_draws(7);assert(g_occ_draw_calls==8&&g_occ_first_site==first);
 vk_occ_end();assert(!active&&g_occ_active==-1&&ends==1&&npost==2&&posts[1].kind==3&&posts[1].q==0&&posts[1].type==8&&posts[1].addr==first);
 vk_occ_end();assert(ends==1&&npost==2);
 vk_occ_draw();assert(g_occ_active==1&&slot.nocc==2&&g_occ_draw_calls==1&&begins==2&&resets==1);
 vk_occ_reset();assert(ends==2&&g_occ_active==-1&&npost==4&&posts[2].type==1&&posts[2].q==1&&posts[3].kind==4);
 vk_occ_native_prepare();assert(g_occ_active==2&&!g_occ_draw_calls);
 vk_occ_native_draws(UINT32_MAX-1);vk_occ_native_draws(5);vk_occ_draw();assert(g_occ_draw_calls==UINT32_MAX);
 vk_occ_end();assert(posts[npost-1].type==UINT32_MAX);
 // Cross an allocation block and then simulate completed-slot reuse.
 slot.nocc=256;vk_occ_native_prepare();assert(g_occ_active==256&&creates==2&&resets==2&&active_pool==2&&active_query==0);
 vk_occ_end();assert(posts[npost-1].q==256&&posts[npost-1].type==0);
 slot.nocc=0;vk_occ_native_prepare();assert(g_occ_active==0&&creates==2&&resets==3&&active_pool==1&&active_query==0);
 vk_occ_native_draws(2);vk_occ_end();assert(posts[npost-1].type==2&&begins==ends&&!active);
 free(slot.oq);
 puts("PASS actual occlusion functions: counting-off no-op, prepare once with zero draws, cold/hot draw totals, end/reset order, saturation, block growth and completed-slot query-pool reuse.");
 return 0;
}
"""
translation=out/"native_occlusion.c"
translation.write_text(pre+post_type+"\n"+stub+body+tests)
cmd=["cc","-std=gnu11","-g","-O1","-Wall","-Wextra","-Werror","-Wno-missing-field-initializers","-fsanitize=address,undefined","-fno-omit-frame-pointer","-I"+str(args.vulkan_include),str(translation),"-o",str(out/"native_occlusion")]
subprocess.run(cmd,check=True)
for mode in ["1","0"]:
 env=os.environ.copy();env["DM_VK_OCCLUSION"]=mode
 subprocess.run([str(out/"native_occlusion")],env=env,check=True)
