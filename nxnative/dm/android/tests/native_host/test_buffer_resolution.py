#!/usr/bin/env python3
"""Differential actual-source buffer resolution; no GPU or timing claims."""
from pathlib import Path
import argparse,hashlib,json,re,subprocess,os
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--vulkan-include",type=Path,required=True)
a=ap.parse_args(); here=Path(__file__).resolve().parent; repo=here.parents[4]
src=repo/"nxnative/dm/android"; out=repo/"dist/native-host-test";out.mkdir(parents=True,exist_ok=True)
exe=(src/"gfx_vk_exec.c").read_text();core=(src/"gfx_vk_core.c").read_text();header=(src/"gfx_vk.h").read_text()
BASELINE_SHA="e000d2a2f284f9943d466ff9bd56ca6a3e7c95884be9d0f1b396d92e83ac6b4c"
# Exact 458823 blocks before this change, captured from the hash above.
BASELINE_VERTEX = '        // a binding\'s buffer as last found, while its address, its size and the pools are the same: two pool look-ups a binding a draw otherwise (Donkey Kong Bananza: ~7,500 draws a frame)\n        static struct { uint64_t a, n; uint32_t g, ok; VkBuffer buf; VkDeviceSize off; } vc[17]; uint32_t vg = vk_pool_gen() + 1;\n        if (b < 16 && vc[b].ok && vc[b].g == vg && vc[b].a == S.vbuf[b].address && vc[b].n == (uint64_t)S.vbuf[b].size && g_var_now != 5) { buf = vc[b].buf; off = vc[b].off; }\n        else if (b == 16) { buf = vk_zero_buffer(); off = 0; }\n        else if ((vk_pool_tag = "vertex", !vk_buf_at(S.vbuf[b].address, 1, &buf, &off))) { buf = vk_zero_buffer(); off = 0; VKRED_ONCE(51, "vertex buffer outside the memory pools"); }\n        else if (S.vbuf[b].size) { vkpool_t *vp = vk_pool_peek(S.vbuf[b].address, 1); if (vp && S.vbuf[b].address + S.vbuf[b].size > vp->hi && vp->hi < vp->end) vk_cross(2, S.vbuf[b].address, S.vbuf[b].size, vp); }\n        if (g_var_now == 5) { buf = vk_zero_buffer(); off = 0; }\n        else if (b < 16 && buf != vk_zero_buffer()) { vc[b].a = S.vbuf[b].address; vc[b].n = (uint64_t)S.vbuf[b].size; vc[b].g = vk_pool_gen() + 1; vc[b].buf = buf; vc[b].off = off; vc[b].ok = 1; }\n'
BASELINE_INDEX = '    if (indexed) { uint32_t isz = itype == 1 ? 2 : 4; vk_pool_tag = "index";\n        vkpool_t *ip = vk_pool_peek(ibuf, 1); if (!ip || (ibuf + (uint64_t)count * isz > ip->hi && ip->hi < ip->end)) { g_draw_binst = binst0; return 0; }   // (outside the pools, or into the pool\'s next chunk: the full way reports or copies)\n        if (!vk_buf_at(ibuf, 1, &x.ib, &x.ib_off) || x.ib_off % isz) { g_draw_binst = binst0; return 0; }\n        x.index_type = (uint32_t)(itype == 1 ? VK_INDEX_TYPE_UINT16 : VK_INDEX_TYPE_UINT32); }\n'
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
def vertex(text):
 start=text.index("        // a binding's buffer as last found",text.index("fd_vb: ;"))
 return text[start:text.index("        vbsig =",start)]
def indexed(text):
 start=text.index("    if (indexed) { uint32_t isz",text.index("static int lane_draw("))
 return text[start:text.index("    // the vertex buffers of the pipeline",start)]
new_vertex=vertex(exe);new_index=indexed(exe)
pooltype=next(x.split("//")[0] for x in header.splitlines() if x.startswith("typedef struct { uint64_t lo, hi; VkBuffer buf;"))
functions=["pool_find_locked","pool_back_at","vk_pool_of_","vk_pool_of","vk_pool_peek","vk_pool_gen","vk_buf_at"]
actual={name:function(core,name) for name in functions}
prefix=r'''
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <assert.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#define LOG(...) ((void)0)
#define VKLOG(...) ((void)0)
#define VKRED_ONCE(...) ((void)0)
enum {MAXPOOL=64};
typedef struct {VkBuffer buf;VkDeviceSize off;uint32_t type,ok,binst;} result;
typedef struct {int kind;uint64_t address,size,serial;} crossing;
'''+pooltype+"\n"
world=r'''
static vkpool_t g_pool[MAXPOOL];static int g_pool_ord[MAXPOOL],g_npool;
static uint32_t g_pool_gen=1;
static pthread_rwlock_t g_pool_mu=PTHREAD_RWLOCK_INITIALIZER;
static const char *vk_pool_tag;
static uint32_t lookup_calls,back_calls,back_fail,g_var_now,g_draw_binst;
static crossing crosses[256];static unsigned ncross;
static struct {struct {uint64_t address,size;} vbuf[16];} S;
static VkBuffer vk_zero_buffer(void){return (VkBuffer)(uintptr_t)0xf000;}
static void vk_cross(int kind,uint64_t address,uint64_t size,vkpool_t *p){
 assert(ncross<256);crosses[ncross++]=(crossing){kind,address,size,p->serial};
}
/* Only backing/import is modeled: real Android allocation is outside this test. */
static void pool_back_locked(vkpool_t *p,int lazy){
 assert(lazy==1&&!p->backed);back_calls++;p->backed=1;
 p->buf=(VkBuffer)(uintptr_t)(0x900000+p->serial*4096);
 p->boff=0x10000+p->serial*64;
}
static vkpool_t *pool_back_at(uint64_t,uint64_t);
static vkpool_t *vk_pool_of_(uint64_t,uint64_t,int);
'''
# Retain real search, TLS FIFO and real pthread rwlock operations. Thin wrappers
# count entries and provide an explicit failed-backing fault injection seam.
pieces=world
pieces+=actual["pool_find_locked"]
pieces+=actual["pool_back_at"].replace("pool_back_at(","pool_back_at_impl(",1)
pieces+=r'''
static vkpool_t *pool_back_at(uint64_t a,uint64_t n){
 if(back_fail)return NULL;
 return pool_back_at_impl(a,n);
}
'''
pieces+=actual["vk_pool_of_"].replace("vk_pool_of_(","vk_pool_of_impl(",1)
pieces+=r'''
static vkpool_t *vk_pool_of_(uint64_t a,uint64_t n,int back){
 lookup_calls++;return vk_pool_of_impl(a,n,back);
}
'''
pieces+="".join(actual[n] for n in functions[3:])
vb_wrap=r'''
static result vertex_run(unsigned b){
 VkBuffer buf;VkDeviceSize off;
@VERTEX@
 return (result){buf,off,0,1,g_draw_binst};
}
'''
ix_wrap=r'''
static result index_out;
static int index_run_impl(int indexed,uint64_t ibuf,uint32_t count,int itype,uint32_t binst0){
 struct {VkBuffer ib;VkDeviceSize ib_off;uint32_t index_type;} x={0};
@INDEX@
 index_out=(result){x.ib,x.ib_off,x.index_type,1,g_draw_binst};return 1;
}
static result index_run(uint64_t addr,uint32_t count,int type){
 memset(&index_out,0,sizeof index_out);
 int ok=index_run_impl(1,addr,count,type,7);
 index_out.ok=(uint32_t)ok;index_out.binst=g_draw_binst;return index_out;
}
'''
def instance(suffix,vb,ix):
 text=pieces+vb_wrap.replace("@VERTEX@",vb)+ix_wrap.replace("@INDEX@",ix)
 names=set(functions+["pool_back_at_impl","vk_pool_of_impl","g_pool","g_pool_ord","g_npool","g_pool_gen","g_pool_mu","vk_pool_tag",
 "lookup_calls","back_calls","back_fail","g_var_now","g_draw_binst","crosses","ncross","S","vk_zero_buffer","vk_cross","pool_back_locked",
 "vertex_run","index_run","index_run_impl","index_out"])
 return re.sub(r"\b("+"|".join(sorted(names,key=len,reverse=True))+r")\b",lambda m:m[0]+"_"+suffix,text)
tests=r'''
static uint64_t cases,checks;
#define CHECK(x) do{checks++;if(!(x)){fprintf(stderr,"FAIL line%d case%"PRIu64": %s\n",__LINE__,cases,#x);exit(1);}}while(0)
static vkpool_t model[MAXPOOL];static unsigned model_n;
static uint64_t next_serial;
static void sort_order(int *order,vkpool_t *p,unsigned n){
 for(unsigned i=0;i<n;i++)order[i]=(int)i;
 for(unsigned i=1;i<n;i++){int at=order[i];unsigned j=i;while(j&&p[order[j-1]].lo>p[at].lo){order[j]=order[j-1];j--;}order[j]=at;}
}
static void install(void){
 memcpy(g_pool_old,model,sizeof model);memcpy(g_pool_new,model,sizeof model);
 g_npool_old=g_npool_new=(int)model_n;g_pool_gen_old++;g_pool_gen_new++;
 sort_order(g_pool_ord_old,g_pool_old,model_n);sort_order(g_pool_ord_new,g_pool_new,model_n);
 lookup_calls_old=lookup_calls_new=back_calls_old=back_calls_new=0;
 ncross_old=ncross_new=back_fail_old=back_fail_new=0;
 g_var_now_old=g_var_now_new=0;g_draw_binst_old=g_draw_binst_new=99;
 memset(&S_old,0,sizeof S_old);memset(&S_new,0,sizeof S_new);
}
static void empty_model(void){memset(model,0,sizeof model);model_n=0;}
static void add(uint64_t lo,uint64_t hi,uint64_t end,uint64_t boff,int backed){
 CHECK(model_n<MAXPOOL);vkpool_t *p=&model[model_n++];p->lo=lo;p->hi=hi;p->end=end;
 p->base=lo;p->serial=++next_serial;p->boff=boff;p->backed=backed;
 p->buf=backed?(VkBuffer)(uintptr_t)(0x100000+p->serial*4096):VK_NULL_HANDLE;
}
static void same_world(void){
 CHECK(g_pool_gen_old==g_pool_gen_new);
 CHECK(back_calls_old==back_calls_new&&ncross_old==ncross_new);
 CHECK(!memcmp(g_pool_old,g_pool_new,sizeof g_pool_old));
 for(unsigned i=0;i<ncross_old;i++){
  CHECK(crosses_old[i].kind==crosses_new[i].kind&&crosses_old[i].address==crosses_new[i].address&&
        crosses_old[i].size==crosses_new[i].size&&crosses_old[i].serial==crosses_new[i].serial);
 }
}
static void same_result(result a,result b){
 cases++;CHECK(a.ok==b.ok&&a.binst==b.binst);
 if(a.ok)CHECK(a.buf==b.buf&&a.off==b.off&&a.type==b.type);
 same_world();
}
static void warm(uint64_t a,uint64_t n,int back){
 vkpool_t *p=vk_pool_of__old(a,n,back),*q=vk_pool_of__new(a,n,back);
 CHECK((p!=NULL)==(q!=NULL));if(p)CHECK(p->serial==q->serial);
 same_world();
}
static result ix(uint64_t a,uint32_t n,int type,int expect_old,int expect_new){
 lookup_calls_old=lookup_calls_new=0;g_draw_binst_old=g_draw_binst_new=99;
 result x=index_run_old(a,n,type),y=index_run_new(a,n,type);same_result(x,y);
 if(expect_old>=0)CHECK(lookup_calls_old==(uint32_t)expect_old&&lookup_calls_new==(uint32_t)expect_new);
 return y;
}
static result vb(unsigned b,uint64_t a,uint64_t n,int expect_old,int expect_new){
 if(b<16){S_old.vbuf[b].address=S_new.vbuf[b].address=a;S_old.vbuf[b].size=S_new.vbuf[b].size=n;}
 lookup_calls_old=lookup_calls_new=0;
 result x=vertex_run_old(b),y=vertex_run_new(b);same_result(x,y);
 if(expect_old>=0)CHECK(lookup_calls_old==(uint32_t)expect_old&&lookup_calls_new==(uint32_t)expect_new);
 return y;
}
static void fixed_cases(void){
 empty_model();add(0x1000,0x2000,0x3000,UINT64_C(0x100000080),1);install();
 result r=ix(0x1010,8,1,2,1);CHECK(r.ok&&r.off==UINT64_C(0x100000090)&&r.type==VK_INDEX_TYPE_UINT16);
 r=ix(0x1010,8,2,2,1);CHECK(r.ok&&r.type==VK_INDEX_TYPE_UINT32);
 CHECK(ix(0x1011,1,1,2,1).ok==0);CHECK(ix(0x1012,1,2,2,1).ok==0);
 CHECK(ix(0x1ffc,2,1,2,1).ok==1);CHECK(ix(0x1ffc,3,1,1,1).ok==0);
 CHECK(ix(0x1ffc,1,2,2,1).ok==1);CHECK(ix(0x1ffc,2,2,1,1).ok==0);
 CHECK(ix(0x1990,0,1,2,1).ok==1);CHECK(ix(0x4000,1,1,1,1).ok==0);
 r=vb(0,0x1010,16,2,1);CHECK(r.off==UINT64_C(0x100000090));
 vb(0,0x1010,16,0,0);vb(0,0x1010,17,2,1);vb(0,0x1020,17,2,1);
 vb(1,0x1ff0,32,2,1);CHECK(ncross_new==1);
 vb(2,0x1ff0,0,1,1);vb(16,0,0,0,0);vb(3,0x4000,64,1,1);vb(3,0x4000,64,1,1);
 g_var_now_old=g_var_now_new=5;r=vb(0,0x1010,16,2,1);CHECK(r.buf==(VkBuffer)(uintptr_t)0xf000&&r.off==0);
 g_var_now_old=g_var_now_new=0;
 /* boff, not guest alignment, determines the emitted index offset. */
 empty_model();add(0x1001,0x2000,0x2000,1,1);install();
 CHECK(ix(0x1002,1,1,2,1).ok);CHECK(!ix(0x1001,1,1,2,1).ok);
 /* Existing final-chunk handling permits an oversized count; preserve it. */
 CHECK(ix(0x1ffe,20,1,2,1).ok);vb(1,0x1ff0,64,2,1);CHECK(ncross_new==0);
 /* Lazy backing must run only after the unchanged indexed chunk guard. */
 empty_model();add(0x8000,0x9000,0xa000,123,0);install();
 CHECK(!ix(0x8ffe,2,1,1,1).ok&&back_calls_new==0);
 r=ix(0x8010,2,1,2,2);CHECK(r.ok&&back_calls_new==1&&r.buf!=VK_NULL_HANDLE);
 ix(0x8010,2,1,2,1);
 empty_model();add(0x8000,0x9000,0xa000,123,0);install();
 r=vb(0,0x8010,16,2,1);CHECK(back_calls_new==1&&r.buf!=VK_NULL_HANDLE);vb(0,0x8010,16,0,0);
 /* Explicit backing-failure seam: both sites preserve old failure behavior. */
 empty_model();add(0x8000,0x9000,0xa000,0,0);install();back_fail_old=back_fail_new=1;
 CHECK(!ix(0x8010,2,1,2,2).ok);CHECK(vb(0,0x8010,16,1,1).buf==(VkBuffer)(uintptr_t)0xf000);
 empty_model();add(UINT64_MAX-0x1000,UINT64_MAX,UINT64_MAX,0,1);install();
 ix(UINT64_MAX,0,1,1,1);ix(UINT64_MAX-3,UINT32_C(1)<<20,2,2,1);vb(0,UINT64_MAX,16,1,1);
}
static void overlaps_and_reuse(void){
 empty_model();add(0x1000,0x9000,0x9000,0x40,1);add(0x4000,0x6000,0x6000,0x80,1);install();
 warm(0x1800,1,0); /* wide FIFO winner differs from cold latest-start search */
 result r=ix(0x4400,8,1,2,1);CHECK(r.buf==model[0].buf);
 CHECK(vb(0,0x4400,32,2,1).buf==model[0].buf);
 install();warm(0x4400,1,0);CHECK(ix(0x4400,8,1,2,1).buf==model[1].buf);
 /* Equal starts and partially overlapping ranges, including a zero-length query. */
 empty_model();add(0x1000,0x5000,0x7000,8,1);add(0x1000,0x3000,0x3000,16,1);add(0x2800,0x6000,0x6000,32,1);install();
 warm(0x1400,1,0);warm(0x2000,0,0);ix(0x2ffc,3,1,-1,-1);vb(0,0x2ff0,64,-1,-1);
 /* More than16 pools exercises FIFO replacement; queries after each site
    independently expose differences in hidden TLS state. */
 empty_model();for(unsigned i=0;i<32;i++)add(0x10000+i*0x1000,0x11000+i*0x1000,0x11000+i*0x1000,i*16,1);install();
 for(unsigned round=0;round<3;round++)for(unsigned i=0;i<32;i++){
  uint64_t addr=0x10020+i*0x1000;ix(addr,4,(i&1)?1:2,2,1);vb(i%16,addr,64,2,1);warm(addr,4,0);
 }
 /* Remove-swap, same address/new identity, generation invalidation of VC/TLS. */
 VkBuffer prior=vb(0,0x10020,64,-1,-1).buf;
 model[0]=model[--model_n];add(0x10000,0x11000,0x11000,0x200,1);install();
 r=vb(0,0x10020,64,2,1);CHECK(r.buf!=prior&&r.off==0x220);ix(0x10020,4,2,2,1);
 /* Exact same inputs after reset still resolve current backing. */
 install();vb(0,0x10020,64,2,1);
}
static void *tls_worker(void *arg){
 (void)arg;result r=ix(0x4400,8,1,2,1);CHECK(r.buf==model[1].buf);return NULL;
}
static void thread_local_case(void){
 empty_model();add(0x1000,0x9000,0x9000,0x40,1);add(0x4000,0x6000,0x6000,0x80,1);install();
 warm(0x1800,1,0);CHECK(ix(0x4400,8,1,2,1).buf==model[0].buf);
 pthread_t t;CHECK(!pthread_create(&t,NULL,tls_worker,NULL));CHECK(!pthread_join(t,NULL));
 CHECK(ix(0x4400,8,1,2,1).buf==model[0].buf);
}
static uint64_t rng=UINT64_C(0xabcd12345678);
static uint32_t random32(void){rng^=rng<<13;rng^=rng>>7;rng^=rng<<17;return (uint32_t)rng;}
static void generated_cases(void){
 for(unsigned round=0;round<120;round++){
  empty_model();add(0x10000,0x50000,0x50000,64,1);
  for(unsigned i=0;i<24;i++){uint64_t lo=0x10000+(random32()%48)*0x1000;add(lo,lo+0x1000+(random32()%4)*0x1000,lo+0x8000,(random32()%32)*2,(random32()%5)!=0);}
  install();
  for(unsigned j=0;j<120;j++){
   uint64_t addr=0x10000+(random32()%64)*0x1000+(random32()%2048);
   if(j%5==0)warm(addr,1,0);
   ix(addr,random32()%4096,(random32()&1)?1:2,-1,-1);
   vb(random32()%17,addr,random32()%8192,-1,-1);
   warm(addr,1,0);
  }
 }
}
int main(void){
 fixed_cases();overlaps_and_reuse();thread_local_case();generated_cases();
 printf("PASS actual-source buffer resolution: %"PRIu64" differential cases, %"PRIu64" checks; actual TLS FIFO, ordered search, locks/backing control, overlap/chunks/alignment/generation/reuse; modeled Android backing only.\n",cases,checks);
 puts("Lookup work: backed indexed 2->1, cold nonzero-size VB 2->1; lazy indexed remains2; warmVB0 unchanged. No timing/GPU claim.");
 return 0;
}
'''
base=prefix+instance("old",BASELINE_VERTEX,BASELINE_INDEX)
variants={
 "correct":(new_vertex,new_index),
 "bad_unbacked":(new_vertex,new_index.replace("if (ip->backed)","if (1)",1)),
 "bad_offset":(new_vertex,new_index.replace("ibuf - ip->lo + ip->boff","ibuf - ip->lo",1)),
 "bad_chunk":(new_vertex,new_index.replace("ip->hi < ip->end","0",1)),
 "bad_cross":(new_vertex.replace("vk_cross(2, S.vbuf[b].address, S.vbuf[b].size, vp)","if (g_var_now == 999) vk_cross(2, S.vbuf[b].address, S.vbuf[b].size, vp)",1),new_index),
}
commands=[];results={}
for name,(v,i) in variants.items():
 if name!="correct" and (v,i)==(new_vertex,new_index):raise RuntimeError("negative control did not mutate "+name)
 c=out/("buffer-resolution-"+name+".c");binary=out/("buffer-resolution-"+name)
 c.write_text(base+instance("new",v,i)+tests)
 cmd=["cc","-std=gnu11","-g","-O1","-Wall","-Wextra","-Werror","-Wno-misleading-indentation",
      "-fsanitize=address,undefined","-fno-omit-frame-pointer","-pthread","-I"+str(a.vulkan_include),str(c),"-o",str(binary)]
 commands.append(cmd);subprocess.run(cmd,check=True)
 r=subprocess.run([str(binary)],text=True,capture_output=True);log=r.stdout+r.stderr
 (out/("buffer-resolution-"+name+".log")).write_text(log);results[name]={"returncode":r.returncode,"output":log}
 if name=="correct":
  print(log,end="")
  if r.returncode:raise SystemExit(r.returncode)
 else:
  if r.returncode!=1 or "FAIL line" not in log:raise RuntimeError("negative control did not fail semantically: "+name+"\n"+log)
  print("PASS negative control "+name+": "+log.strip())
manifest={"baseline_exec_sha256":BASELINE_SHA,"current_exec_sha256":hashlib.sha256(exe.encode()).hexdigest(),
 "core_sha256":hashlib.sha256(core.encode()).hexdigest(),"current_vertex_sha256":hashlib.sha256(new_vertex.encode()).hexdigest(),
 "current_index_sha256":hashlib.sha256(new_index.encode()).hexdigest(),"extracted_core":functions,"commands":commands,"results":results,
 "limits":"Source-level semantics. Android allocation/import mocked; explicit failed-backing seam. No hardware, GPU submission, performance measurement, or concurrent pool mutation claim. DQ integration covered separately by test_vb_batch.py."}
(out/"buffer-resolution-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")

