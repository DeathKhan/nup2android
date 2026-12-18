#!/usr/bin/env python3
"""Exhaust actual17-slot VB run helper and real DQ packing with a state oracle."""
from pathlib import Path
import argparse,hashlib,json,re,subprocess
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--vulkan-include",type=Path,required=True)
a=ap.parse_args();here=Path(__file__).resolve().parent;repo=here.parents[4]
source=repo/"nxnative/dm/android";out=repo/"dist/native-host-test";out.mkdir(parents=True,exist_ok=True)
exe=(source/"gfx_vk_exec.c").read_text();dq=(source/"gfx_vk_dq.c").read_text()
def function(text,name):
 m=re.search(r"(?:^|\n)(?:static\s+)?(?:inline\s+)?[A-Za-z_][\w\s*]*\b"+name+r"\s*\([^;{}]*\)\s*\{",text)
 if not m:raise ValueError("missing "+name)
 start=m.start();i=m.end();depth=1;state="code"
 while depth:
  c=text[i];n=text[i+1:i+2]
  if state=="code":
   if c=="/" and n=="*":state="comment";i+=1
   elif c=="/" and n=="/":state="line";i+=1
   elif c in "\"'":state=c
   elif c=="{":depth+=1
   elif c=="}":depth-=1
  elif state=="comment":
   if c=="*" and n=="/":state="code";i+=1
  elif state=="line":
   if c=="\n":state="code"
  elif c=="\\":i+=1
  elif c==state:state="code"
  i+=1
 return text[start:i].strip()+"\n"
helper=function(exe,"vb_bind_runs");wrapper=function(dq,"w_vkCmdBindVertexBuffers")
put=function(dq,"put")
macros="\n".join(next(line for line in dq.splitlines() if line.startswith("#define "+name+"(")) for name in ["ARR","BEGIN","DIRECT"])+"\n"
range_type=next(line for line in dq.splitlines() if line.startswith("typedef struct { uint32_t first, n; } a_range;"))
start=dq.index("    case OP_vkCmdBindVertexBuffers:");end=dq.index("    case OP_vkCmdBindIndexBuffer:",start)
decode=dq[start:end]
prefix=r'''
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <assert.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
enum { N=17, OP_vkCmdBindVertexBuffers=1 };
typedef struct { VkBuffer buffer;VkDeviceSize offset; } binding;
typedef struct { uint32_t first,n;binding snapshot[N]; } event;
static binding actual[N],initial[N];
static event events[32];static unsigned event_count,snapshot_allocations;
static uint32_t expected_mask,covered;
static const VkBuffer *source_buffers;static const VkDeviceSize *source_offsets;
static int queued,decoding,check_pointers=1;
static uint64_t g_dq_direct;
static void vk_dq_drain(void);
static void r_vkCmdBindVertexBuffers(VkCommandBuffer cb,uint32_t first,uint32_t n,const VkBuffer *b,const VkDeviceSize *o){
 assert(cb==(VkCommandBuffer)(uintptr_t)0x1234);
 assert(n&&first<N&&n<=N-first&&b&&o&&event_count<32);
 uint32_t bits=((1u<<n)-1)<<first;
 assert(!(bits&~expected_mask));
 assert(!(covered&bits));covered|=bits;
 if(event_count)assert(first>=events[event_count-1].first+events[event_count-1].n);
 if(check_pointers) {
  if(!decoding){assert(b==source_buffers+first&&o==source_offsets+first);}
  else {assert(b!=source_buffers+first&&o!=source_offsets+first);}
 }
 for(unsigned i=0;i<n;i++)actual[first+i]=(binding){b[i],o[i]};
 event *e=&events[event_count++];e->first=first;e->n=n;memcpy(e->snapshot,actual,sizeof actual);
 snapshot_allocations++; /* modeled one driver state snapshot per binder call */
}
'''
prefix+=range_type+"\n"+r'''
typedef struct {
 VkCommandBuffer cb;size_t used;
 _Alignas(16) uint8_t data[sizeof(a_range)+N*(sizeof(VkBuffer)+sizeof(VkDeviceSize))];
} packet;
static packet packets[32];static unsigned npacket;
static void *rec_begin(unsigned op,VkCommandBuffer cb,size_t n){
 assert(op==OP_vkCmdBindVertexBuffers);
 if(!queued)return NULL;
 assert(npacket<32&&n<=sizeof packets[0].data);
 packets[npacket].cb=cb;packets[npacket].used=n;memset(packets[npacket].data,0xcc,sizeof packets[npacket].data);
 return packets[npacket].data;
}
static void rec_end(void *p){assert(npacket<32&&p==packets[npacket].data);npacket++;}
'''
code=prefix+macros+put+wrapper+r'''
static void dispatch(const uint8_t *p,VkCommandBuffer cb){
 switch(OP_vkCmdBindVertexBuffers){
'''+decode+r'''
 }
}
static void vk_dq_drain(void){
 unsigned n=npacket;npacket=0;
 for(unsigned i=0;i<n;i++){
  const a_range *a=(const void*)packets[i].data;
  assert(packets[i].used==sizeof *a+a->n*(sizeof(VkBuffer)+sizeof(VkDeviceSize)));
  decoding=1;dispatch(packets[i].data,packets[i].cb);decoding=0;
 }
}
#define vkCmdBindVertexBuffers w_vkCmdBindVertexBuffers
'''+helper+r'''
static uint32_t legacy(VkCommandBuffer cb,uint32_t mask,const VkBuffer *b,const VkDeviceSize *o){
 unsigned calls=0;for(unsigned i=0;i<N;i++)if(mask&(1u<<i)){vkCmdBindVertexBuffers(cb,i,1,b+i,o+i);calls++;}
 return calls;
}
static void reset(uint32_t mask,int defer,const VkBuffer *b,const VkDeviceSize *o){
 assert(!npacket);expected_mask=mask;covered=0;event_count=snapshot_allocations=0;queued=defer;
 source_buffers=b;source_offsets=o;
 for(unsigned i=0;i<N;i++)initial[i]=(binding){i%3?(VkBuffer)(uintptr_t)(0x10000+i):VK_NULL_HANDLE,i%3?UINT64_C(0x123400000000)+i*64:0};
 memcpy(actual,initial,sizeof actual);
}
static void validate(uint32_t mask,const VkBuffer *b,const VkDeviceSize *o){
 assert(!npacket&&covered==mask&&snapshot_allocations==event_count);
 for(unsigned i=0;i<N;i++){
  binding want=(mask&(1u<<i))?(binding){b[i],o[i]}:initial[i];
  assert(!memcmp(&want,&actual[i],sizeof want));
 }
 /* Every intermediate recorded snapshot changes only the submitted range,
    so no gap, unchanged or unbound slot can be silently overwritten. */
 binding prev[N];memcpy(prev,initial,sizeof prev);
 for(unsigned e=0;e<event_count;e++){
  for(unsigned i=0;i<N;i++){
   binding want=(i>=events[e].first&&i<events[e].first+events[e].n)?(binding){b[i],o[i]}:prev[i];
   assert(!memcmp(&want,&events[e].snapshot[i],sizeof want));
  }
  memcpy(prev,events[e].snapshot,sizeof prev);
 }
}
static uint64_t singleton_total,run_total,mask_cases;
static void test_mask(uint32_t mask,int defer,int aliases){
 VkBuffer original[N],b[N];VkDeviceSize original_o[N],o[N];
 for(unsigned i=0;i<N;i++){
  original[i]=(VkBuffer)(uintptr_t)(aliases?0x800000:UINT64_C(0x100000000)+i*4096+mask);
  original_o[i]=UINT64_C(0xabc0000000000000)+i*64+(mask&63);b[i]=original[i];o[i]=original_o[i];
 }
 reset(mask,defer,b,o);
 unsigned old_calls=legacy((VkCommandBuffer)(uintptr_t)0x1234,mask,b,o);
 if(defer){assert(!event_count);memset(b,0xdd,sizeof b);memset(o,0xee,sizeof o);vk_dq_drain();}
 validate(mask,original,original_o);binding expected[N];memcpy(expected,actual,sizeof expected);
 assert(old_calls==(unsigned)__builtin_popcount(mask));
 memcpy(b,original,sizeof b);memcpy(o,original_o,sizeof o);
 reset(mask,defer,b,o);
 unsigned calls=vb_bind_runs((VkCommandBuffer)(uintptr_t)0x1234,mask,b,o);
 if(defer){assert(!event_count);memset(b,0xdd,sizeof b);memset(o,0xee,sizeof o);vk_dq_drain();}
 validate(mask,original,original_o);assert(!memcmp(actual,expected,sizeof actual));
 unsigned runs=(unsigned)__builtin_popcount(mask&~(mask<<1));
 assert(calls==runs&&event_count==runs);
 singleton_total+=old_calls;run_total+=calls;mask_cases++;
}
static void delayed_scope(void){
 VkBuffer original[N],b[N];VkDeviceSize original_o[N],o[N];
 for(unsigned i=0;i<N;i++){original[i]=b[i]=(VkBuffer)(uintptr_t)(0x5000+i);original_o[i]=o[i]=i*128;}
 reset(0x1ffff,1,b,o);
 assert(vb_bind_runs((VkCommandBuffer)(uintptr_t)0x1234,0x1ffff,b,o)==1);
 /* Pending queue must drain before direct fallback's new call. Use separate
    disjoint ranges here to retain exact ordered-event assertions. */
 assert(npacket==1&&!event_count);memset(b,0,sizeof b);memset(o,0,sizeof o);vk_dq_drain();
 validate(0x1ffff,original,original_o);
 /* Actual DIRECT macro drains already-copied packets before new direct data. */
 for(unsigned i=0;i<N;i++){b[i]=original[i];o[i]=original_o[i];}
 reset(0x1ffff,1,b,o);check_pointers=0;
 assert(vb_bind_runs((VkCommandBuffer)(uintptr_t)0x1234,0xff,b,o)==1);
 queued=0;assert(vb_bind_runs((VkCommandBuffer)(uintptr_t)0x1234,0x1ff00,b,o)==1);
 assert(!npacket&&event_count==2&&events[0].first==0&&events[0].n==8&&events[1].first==8&&events[1].n==9);
 validate(0x1ffff,original,original_o);check_pointers=1;
}
int main(void){
 assert(vb_bind_runs((VkCommandBuffer)(uintptr_t)0x1234,0,NULL,NULL)==0);
 for(int defer=0;defer<2;defer++)for(uint32_t mask=0;mask<(1u<<N);mask++)test_mask(mask,defer,0);
 uint32_t edge[]={0,1,1u<<16,0x1ffff,0x15555,0x0aaaa,0x10001,0x18003};
 for(int d=0;d<2;d++)for(unsigned i=0;i<sizeof edge/sizeof *edge;i++)test_mask(edge[i],d,1);
 delayed_scope();
 printf("PASS actual vb_bind_runs: %"PRIu64" cases (all131072masks direct+queued, aliases/highoffsets/slot16); exact final state, ordered minimal changed runs, no holes/unchanged slots, actual DQ copy/decode surviving overwritten arrays and direct fallback drain.\n",mask_cases);
 printf("MODELED binder/snapshot calls: singles=%"PRIu64" contiguous-runs=%"PRIu64"; full17mask17->1; alternatingmask9->9. Counts establish calls removed, not GPU or frame time.\n",singleton_total,run_total);
 return 0;
}
'''

# Exercise the actual caller loop as well as its extracted helper.
baseline_revision="6ad8873bfe8d76ff5629c827217e0b324af81220"
old_exec=subprocess.check_output(["git","show",baseline_revision+":nxnative/dm/android/gfx_vk_exec.c"],cwd=repo,text=True)
def vb_loop(text):
 start=text.index("fd_vb: ;");end=text.index("    if (S.sh[1] && S.ncol && P_att[0].im)",start)
 return text[start:end]
old_loop=vb_loop(old_exec);new_loop=vb_loop(exe)
assert hashlib.sha256(old_loop.encode()).hexdigest()=="9826bbaa78d13c4295db18a6371e0771744a610a06cbebbb53b05d3f9293e79e"
gbend=exe.index("} g_bc;")+len("} g_bc;");gbstart=exe.rfind("static struct {",0,gbend)
gb=exe[gbstart:gbend]
poly=next(x for x in (repo/"nxnative/dm/gfx/nvn/nvn_obj.h").read_text().splitlines() if x.endswith("p_poly_offset;"))
nsets=re.search(r"enum \{ VK_NSETS = (\d+)",(source/"gfx_vk.h").read_text())[1]
integration=r'''
/* Only external resource/diagnostic inputs are modeled below. */
'''+poly+"\nenum { VK_NSETS = "+nsets+" };\n"+gb+r'''
static uint64_t g_cmd_gen=100;
static int g_x_nobc,g_bc_stale,g_var_now,g_vb_batch=1,test_dbg;
static uint64_t g_vb_bind_n[2][2];
static uint32_t test_pool_gen=1,test_invalid_pool;
static const char *vk_pool_tag;
typedef struct {uint64_t lo,hi,end;VkBuffer buf;VkDeviceSize boff;} vkpool_t;
static vkpool_t test_pools[16];
static VkBuffer resolved[16];static VkDeviceSize resolved_offsets[16];
static struct {struct {uint64_t address,size;} vbuf[16];} S;
static struct {uint32_t nbind;VkVertexInputBindingDescription bind[17];} k;
static unsigned cross_calls,integration_cases;
static int dbg_draw(void){return test_dbg;}
static uint32_t vk_pool_gen(void){return test_pool_gen;}
static VkBuffer vk_zero_buffer(void){return (VkBuffer)(uintptr_t)0xf000;}
static int vk_buf_at(uint64_t address,uint64_t n,VkBuffer *buffer,VkDeviceSize *offset){
 assert(n==1);
 for(unsigned i=0;i<16;i++)if(S.vbuf[i].address==address){
  if(test_invalid_pool&(1u<<i))return 0;
  *buffer=resolved[i];*offset=resolved_offsets[i];return 1;
 }
 return 0;
}
static vkpool_t *vk_pool_of(uint64_t address,uint64_t n){
 assert(n==1);for(unsigned i=0;i<16;i++)if(S.vbuf[i].address==address){
  if(test_invalid_pool&(1u<<i))return NULL;return &test_pools[i];
 }return NULL;
}
static vkpool_t *vk_pool_peek(uint64_t address,uint64_t n){
 assert(n==1);for(unsigned i=0;i<16;i++)if(S.vbuf[i].address==address)return &test_pools[i];return NULL;
}
static void vk_cross(int kind,uint64_t address,uint64_t n,vkpool_t *pool){
 assert(kind==2&&pool&&address+n>pool->hi&&pool->hi<pool->end);cross_calls++;
}
#define VKRED_ONCE(...) ((void)0)
'''+function(exe,"bc_fresh")+"\nstatic uint64_t old_vertex_loop(VkCommandBuffer cb){\n"+old_loop.replace("fd_vb: ;","",1)+r'''
 return vbsig^(uint64_t)(uintptr_t)vb0^vo0;
}
static uint64_t new_vertex_loop(VkCommandBuffer cb){
'''+new_loop.replace("fd_vb: ;","",1)+r'''
 return vbsig^(uint64_t)(uintptr_t)vb0^vo0;
}
static void integration_case(uint32_t active,uint32_t changed,int mode,int defer,int fresh,int stale,int no_cache,int debug,int variant,uint32_t invalid){
 memset(&g_bc,0,sizeof g_bc);memset(&S,0,sizeof S);memset(&k,0,sizeof k);
 test_pool_gen++;g_cmd_gen++;g_bc.gen=fresh?g_cmd_gen-1:g_cmd_gen;
 g_x_nobc=no_cache;g_var_now=variant;g_vb_batch=mode;test_dbg=debug;test_invalid_pool=invalid;
 for(unsigned i=0;i<16;i++){
  S.vbuf[i].address=0x400000+i*0x10000;S.vbuf[i].size=64;
  resolved[i]=(VkBuffer)(uintptr_t)(0x8000+i);resolved_offsets[i]=UINT64_C(0x200000000)+i*128;
  test_pools[i]=(vkpool_t){S.vbuf[i].address,S.vbuf[i].address+32,S.vbuf[i].address+4096,resolved[i],resolved_offsets[i]};
 }
 for(unsigned i=0;i<17;i++){
  if(active&(1u<<i))k.bind[k.nbind++].binding=i;
  g_bc.vb[i]=i==16?vk_zero_buffer():resolved[i];g_bc.vo[i]=i==16?0:resolved_offsets[i];
  if(changed&(1u<<i)){g_bc.vb[i]=(VkBuffer)(uintptr_t)(0x100+i);g_bc.vo[i]=i*4;}
 }
 __typeof__(g_bc) start=g_bc,expected_bc;
 binding expected_state[N];uint64_t oldsig=0;unsigned oldcalls=0,oldcross=0;uint32_t oldmask=0;
 check_pointers=0;
 for(unsigned path=0;path<2;path++){
  reset(active,defer,NULL,NULL);g_bc=start;g_bc_stale=stale;cross_calls=0;memset(g_vb_bind_n,0,sizeof g_vb_bind_n);
  for(unsigned i=0;i<N;i++)initial[i]=(binding){start.vb[i],start.vo[i]};
  memcpy(actual,initial,sizeof actual);
  uint64_t sig=path?new_vertex_loop((VkCommandBuffer)(uintptr_t)0x1234):old_vertex_loop((VkCommandBuffer)(uintptr_t)0x1234);
  if(defer)vk_dq_drain();
  if(!path){oldsig=sig;oldcalls=event_count;oldmask=covered;oldcross=cross_calls;expected_bc=g_bc;memcpy(expected_state,actual,sizeof actual);}
  else{
   assert(sig==oldsig&&oldcross==cross_calls&&oldmask==covered);
   assert(!memcmp(actual,expected_state,sizeof actual)&&!memcmp(&g_bc,&expected_bc,sizeof g_bc));
   unsigned wanted=mode&&!no_cache?(unsigned)__builtin_popcount(oldmask&~(oldmask<<1)):oldcalls;
   assert(event_count==wanted&&g_vb_bind_n[mode][0]==oldcalls&&g_vb_bind_n[mode][1]==wanted);
  }
 }
 check_pointers=1;integration_cases++;
}
static void integration_tests(void){
 for(int mode=0;mode<2;mode++)for(int defer=0;defer<2;defer++){
  integration_case(0x1ffff,0,mode,defer,1,0,0,0,0,0); /* fresh generation */
  integration_case(0x1ffff,0,mode,defer,0,0,0,0,0,0); /* unchanged */
  integration_case(0x1ffff,0x15555,mode,defer,0,0,0,0,0,0);
  integration_case(0x15555,0x10001,mode,defer,0,0,0,0,0,0); /* active holes */
  integration_case(0x1ffff,0,mode,defer,0,1,0,0,0,0); /* stale cache */
  integration_case(0x1ffff,0,mode,defer,0,0,1,0,0,0); /* reset each binding */
  integration_case(0x1ffff,0x1ffff,mode,defer,1,1,0,2,0,0); /* debug no binds */
  integration_case(0x1ffff,0,mode,defer,0,0,0,0,5,0); /* zero variant */
  integration_case(0x1ffff,0,mode,defer,0,0,0,0,0,1u<<3); /* failed pool */
 }
 printf("PASS actual fd_vb integration: %u old/new cases; fresh/stale/unchanged/holes/mode0/no-cache/debug2/zero-variant/invalidpool/slot16; exact whole g_bc and driver-bound state, signatures, cross-range callbacks and DQ ordering.\n",integration_cases);
}
'''
code=code.replace("int main(void){",integration+"\nint main(void){",1)
code=code.replace(" delayed_scope();"," delayed_scope();integration_tests();")

c=out/"vb-batch.c";c.write_text(code);binary=out/"vb-batch"
cmd=["cc","-std=gnu11","-g","-O1","-Wall","-Wextra","-Werror","-Wno-misleading-indentation",
     "-fsanitize=address,undefined","-fno-omit-frame-pointer","-I"+str(a.vulkan_include),str(c),"-o",str(binary)]
subprocess.run(cmd,check=True)
r=subprocess.run([str(binary)],text=True,capture_output=True)
(out/"vb-batch-asan.log").write_text(r.stdout+r.stderr);print(r.stdout,end="");print(r.stderr,end="")
if r.returncode:raise SystemExit(r.returncode)
manifest={"helper_sha256":hashlib.sha256(helper.encode()).hexdigest(),
 "exec_sha256":hashlib.sha256(exe.encode()).hexdigest(),"dq_sha256":hashlib.sha256(dq.encode()).hexdigest(),
 "extracted":["vb_bind_runs","w_vkCmdBindVertexBuffers","put","BEGIN/DIRECT/ARR macros","OP_vkCmdBindVertexBuffers decoder"],
 "coverage":"all17bit masks, direct+delayed, aliases,64bit offsets, slot16, payload ownership and direct fallback ordering",
 "integration_baseline_revision":baseline_revision,"integration_old_loop_sha256":hashlib.sha256(old_loop.encode()).hexdigest(),"integration_current_loop_sha256":hashlib.sha256(new_loop.encode()).hexdigest(),
 "limits":"Resource resolver inputs, DQ allocator and Vulkan binder are state models; snapshot count modeled. No real driver, GPU or performance measurement."}
(out/"vb-batch-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
