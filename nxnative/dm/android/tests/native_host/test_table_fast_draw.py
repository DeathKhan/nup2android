#!/usr/bin/env python3
"""Actual fd_same/table-ring differential regression. No hardware/timing claims."""
from pathlib import Path
import argparse,hashlib,json,re,subprocess
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--vulkan-include",type=Path,required=True)
a=ap.parse_args();repo=Path(__file__).resolve().parents[5];src=repo/"nxnative/dm/android"
out=repo/"dist/native-host-test";out.mkdir(parents=True,exist_ok=True)
exe=(src/"gfx_vk_exec.c").read_text();hdr=(src/"gfx_vk.h").read_text();dq=(src/"gfx_vk_dq.c").read_text()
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
def typedef(text,name):
 end=text.index("} "+name+";")+len("} "+name+";");start=text.rfind("typedef struct {",0,end)
 return text[start:end]+"\n"
types=hdr[hdr.index("enum { RK_SUPPORT"):hdr.index("} vkshader_t;")+len("} vkshader_t;")]
state=exe[exe.index("static struct {\n    const prog_t *prog"):exe.index("static p_tf_bind")]
fd=exe[exe.index("static struct { int ok, prim, indexed"):exe.index("static int g_fd_mode")]
end=exe.index("} g_bc;")+len("} g_bc;");bc=exe[exe.rfind("static struct {",0,end):end]
tblc=next(x for x in exe.splitlines() if x.startswith("static struct { uint64_t h, epoch, tex, samp;"))
ringdecl=exe[exe.index("enum { RING_N"):exe.index("// DM_VK_POOL_ONESET")]
identity=typedef(exe,"tbl_ring_identity")
overflow_identity=typedef(exe,"tbl_overflow_identity")
overflow_decl=next(x for x in exe.splitlines() if x.startswith("static struct { ring_slot slot; tbl_overflow_identity id;"))
# Predicate reasons are the production enum immediately preceding the identity.
ipos=exe.index(identity.strip());epos=exe.rfind("enum table_reuse_reason {",0,ipos)
reasons=exe[epos:exe.index("};",epos)+2]+"\n"
prefix=r'''
#define VK_NO_PROTOTYPES
#define VK_USE_64_BIT_PTR_DEFINES 0
#include <vulkan/vulkan.h>
#include <stdint.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include "nvn_obj.h"
#include "nvn_hmap.h"
#include "gfx_vk_slot.h"
#define VKLOG(...) ((void)0)
#define VKRED_ONCE(...) ((void)0)
#define DM_GAME_TEX_DYN_SLOTS 0
typedef struct vkimg {uint64_t identity;} vkimg_t;
typedef struct {vkimg_t *im;uint32_t level,layer;} stimg_t;
'''
prefix+="\n".join(x for x in hdr.splitlines() if x.startswith("enum { VK_NSETS") or x.startswith("enum { POOL_TEX_SLOTS"))+"\n"
prefix+=typedef(exe,"xubo_e")+typedef(exe,"xubo_set")+typedef(exe,"xdraw_t")+types+"\n"+state+typedef(exe,"pkey")+fd+"\n"+bc+"\n"+ringdecl+reasons+identity+overflow_identity+overflow_decl+"\n"+tblc+"\n"
model=r'''
enum { NP=8, NS=8, NH=4, IDS=32, SETS=128 };
static struct {VkDevice dev;int turnip;void(*tu_x_draw)(VkCommandBuffer,const void*);} V;
static uint64_t g_set_epoch,g_tex_gen,g_samp_gen,g_tex_gen_why[4],g_cmd_gen,g_tex_frame,g_ubd_gen;
static int g_table_fast_draw=1;
static uint64_t g_ssbo_gen[3],g_memo_push,g_fd_n[12],g_fd_brk[64];
static uint64_t g_lane_n,g_nat_n,g_nat_refused,g_nat_why[5];static _Atomic uint64_t g_nat_rec[8];
static int g_bc_stale,g_sub_pass,g_tracing,g_fast_storage,g_var_now,g_native_compiling;
static VkDescriptorSet g_native_table;
static uint32_t g_draw_binst,pg;
static int g_x_nosetc,g_x_nosetc_bits,g_pool_tex_base,g_pool_samp_base,g_pool_strict;
static int g_pdum_lo=-1,g_pdum_hi,g_pdum_kinds,g_pdum_nf;static uint32_t g_pdum_f[32];
static uint64_t g_tbl_builds,g_tbl_hits,g_tbl_binds,g_ns_tbl,g_pool_builds,g_tbl_full_ns;
static uint32_t g_tbl_max_n,g_tbl_max_bytes;
static uint64_t g_ring_full,g_ring_patch,g_ring_ids,g_ring_hits,g_ring_none,g_ring_ns,g_ring_stale;
static uint64_t g_tbl_overflow_saved,g_tbl_overflow_hits,g_tbl_overflow_changed;
static int fill_mutation;
static ring_slot g_ring[RING_N];static int g_ring_on=1,g_ring_one=1,g_ring_cur=-1;
static uint64_t tick(void){return 0;}
static uint32_t vk_pool_gen(void){return pg;}
static uint64_t fence,done,job,texseq,sampseq,dropseq,markseq;
static int snapshot_ok,marks_on,ubd_pending,ring_alloc_ok;
static uint32_t deferred_words[2*NH],handle_words[2][2*NH];
static vkimg_t images[IDS],*g_desc_im;
static tex_t textures[IDS];static view_t views[IDS];
static uint32_t tex_version[IDS],sampler_version[IDS],ready[IDS],warm_id[IDS];
static VkImageView image_view[IDS];
static uint64_t op_updates,op_allocs,op_reads,op_desc,op_fill;
typedef struct {int id;uint64_t job;} registration;
static registration registrations[128];static unsigned nreg;
static const void *drops[128];static unsigned ndrop;
static int mark_ids[128];static unsigned nmark;
static VkDescriptorImageInfo descriptors[SETS][SET0_BINDINGS+1][NP];
static uint64_t set_fence[SETS];static uint32_t next_set;
static uint64_t mtl_last_fence(void){return fence;}
static uint64_t vk_fence_done(void){return done;}
static uint64_t nvn_replaying_job(void){return job;}
static int vk_registry_snapshot(uint64_t *t,uint64_t *s){*t=texseq;*s=sampseq;return snapshot_ok;}
static int vk_pool_n(void){return NP;}static int vk_pool_samp_n(void){return NS;}static int vk_tbl_n(void){return NH;}
static unsigned vk_pool_kinds(void){return 31;}
static uint64_t vk_droplog_seq(void){return dropseq;}
static uint64_t pool_mark_gen(void){return markseq;}
static int pool_mark_ready(void){return marks_on;}
static int pool_mark_warm(int k){return !marks_on||warm_id[k+g_pool_tex_base];}
static int pool_mark_write(VkDescriptorSet s,VkWriteDescriptorSet *w){(void)s;(void)w;return 0;}
static int pool_mark_take(uint64_t from,uint64_t to,int *ids,int *n,int max){
 if(from>to||to>nmark)return -1;
 for(uint64_t i=from;i<to;i++){if(*n==max)return -1;ids[(*n)++]=mark_ids[i];}return 0;
}
static uint64_t vk_reglog_head(void){return nreg;}
static uint64_t vk_reglog_visible_end(uint64_t before){
 uint64_t n=0;while(n<nreg&&registrations[n].job<=before)n++;return n;
}
static int vk_reglog_pending(uint64_t p,uint64_t before){
 return p<nreg&&registrations[p].job<=before;
}
static uint64_t vk_reglog_take(uint64_t from,uint64_t before,int *ids,int max,int *n){
 *n=0;if(from>nreg)return UINT64_MAX;
 while(from<nreg&&registrations[from].job<=before&&*n<max)ids[(*n)++]=registrations[from++].id;
 return from;
}
static int vk_droplog_take(uint64_t from,const void **out,int max,uint64_t *to){
 if(from>ndrop||ndrop-from>(unsigned)max){*to=dropseq;return -1;}
 int n=0;while(from<ndrop)out[n++]=drops[from++];*to=dropseq;return n;
}
static int vk_ubd_pending(void){return ubd_pending;}
static void vk_ubd_read(uint64_t a,uint64_t n,uint8_t *out){
 op_reads++;assert(n<=sizeof deferred_words);
 memcpy(out,ubd_pending?deferred_words:(void*)(uintptr_t)a,(size_t)n);
}
typedef struct {uint64_t end;} vkpool_t;
static vkpool_t *vk_pool_peek(uint64_t a,uint64_t n){
 static vkpool_t p;if(!a||n>sizeof handle_words[0])return NULL;
 p.end=a+sizeof handle_words[0];return &p;
}
static VkDescriptorSetLayout vk_tbl_dsl(void){return 1;}
static VkDescriptorSet vk_alloc_set(VkDescriptorSetLayout l){
 assert(l==1&&next_set<SETS);op_allocs++;set_fence[next_set]=fence+1;return next_set++;
}
static int vk_alloc_sets_owned(VkDescriptorSetLayout l,int n,VkDescriptorSet *s){
 if(!ring_alloc_ok)return 0;for(int i=0;i<n;i++)s[i]=vk_alloc_set(l);return 1;
}
static void vkUpdateDescriptorSets(VkDevice dev,uint32_t n,const VkWriteDescriptorSet *w,uint32_t c,const VkCopyDescriptorSet *cp){
 (void)dev;(void)cp;assert(!c);op_updates++;
 for(uint32_t j=0;j<n;j++){
  assert(w[j].dstSet<SETS&&w[j].dstBinding<=SET0_BINDINGS&&w[j].dstArrayElement+w[j].descriptorCount<=NP);
  memcpy(&descriptors[w[j].dstSet][w[j].dstBinding][w[j].dstArrayElement],w[j].pImageInfo,w[j].descriptorCount*sizeof(VkDescriptorImageInfo));
 }
}
static int vk_tex_id_max(void){return 15;}static int vk_samp_id_max(void){return 15;}
static uint64_t mem_handle(uint64_t h){return ((h&0xfffff)+(unsigned)g_pool_tex_base)|((((h>>20)&4095)+(unsigned)g_pool_samp_base)<<20);}
static VkSampler vk_dummy_sampler(void){return 0x777;}
static VkImageView vk_dummy_view(int dim,int arr,int a,int b,int c){(void)a;(void)b;(void)c;return 0x800+dim*16+arr;}
static int vk_tex_by_id(int id,const view_t **v,const tex_t **t){
 if(id<=0||id>=IDS){*v=NULL;*t=NULL;return 0;}*v=&views[id];*t=&textures[id];return 1;
}
static int view_num(const tex_t *t,const view_t *v){(void)t;(void)v;return 0;}
static int vk_tex_pool_ok(const tex_t *t){return ready[(unsigned)(t-textures)];}
static void vk_tex_pool_cold(int on){(void)on;}
static void vk_tex_pool_fill(int on){op_fill+=(unsigned)on;}
static VkSampler vk_samp_by_id(int id){
 if(id<1||id>=IDS)return 0;return 0x10000+(unsigned)id*64+sampler_version[id]+sampseq*0x100000;
}
static void tex_desc_for(int st,const dmsv_bind *b,uint64_t h,VkDescriptorImageInfo *d,int number){
 (void)st;(void)number;unsigned id=(unsigned)(h&0xfffff);op_desc++;
 if(id==2&&fill_mutation){int kind=fill_mutation;fill_mutation=0;
  if(kind==1){g_tex_gen_why[1]++;g_tex_gen++;}
  if(kind==2)pg++;
  if(kind==3){dropseq++;g_tex_gen++;}
  if(kind==4){sampseq++;g_samp_gen++;}
  if(kind==5)markseq++;
  if(kind==6){g_tex_gen_why[0]++;g_tex_gen++;}
  if(kind==7)snapshot_ok=0;
 }
 if(id>=IDS||!ready[id]){d->imageView=0;return;}
 d->imageLayout=VK_IMAGE_LAYOUT_GENERAL;d->imageView=image_view[id]+tex_version[id];
 d->sampler=b->samp==RS_NONE?0:vk_samp_by_id((int)((h>>20)&4095));g_desc_im=&images[id];
}
/* Persistent-table path is explicitly disabled; its allocator lease mechanism
   is not replaced by a fake successful lease. Ring ownership remains real code. */
typedef struct {uint64_t tex,samp,pool,kinds,tex_base,samp_base,tex_seq,samp_seq;} tbl_persist_key;
typedef struct {tex_t *v;size_t n,cap;nvn_hmap seen;int valid;uint64_t hash;} tbl_sources;
static int tbl_persist_enabled(void){return 0;}
static int tbl_persist_identity(tbl_persist_key *k,unsigned kinds){(void)k;(void)kinds;return 0;}
static int tbl_persist_take(const tbl_persist_key *k,VkDescriptorSet *s){(void)k;(void)s;assert(0);return 0;}
static void tbl_persist_save(const tbl_persist_key *k,VkDescriptorSet s,tbl_sources *b){(void)k;(void)s;(void)b;assert(0);}
static void tbl_sources_free(tbl_sources *b){(void)b;}
static void tbl_sources_add(tbl_sources *b,const tex_t *t){(void)b;(void)t;}
static void tbl_trace(unsigned c,int st,const vkshader_t *s,int reused){(void)c;(void)st;(void)s;(void)reused;}
'''
# Production blocks are inserted below; tests are appended after the DQ bridge.
production_names=["tbl_kinds","ring_fullgen","ring_img","ring_pend","ring_entry",
 "tbl_ring_identity_fill","tbl_ring_reuse_reason","tbl_overflow_identity_get","tbl_overflow_identity_equal",
 "tbl_overflow_reuse_reason","tbl_overflow_save","tbl_ring","tbl_set","fd_table_reuse_reason","fd_same"]
production={n:function(exe,n) for n in production_names}
native_start=exe.index("    int table_draw = g_fd.tbl != VK_NULL_HANDLE;",exe.index("static int lane_draw("))
native_gate=exe[native_start:exe.index("    // from here the draw is made",native_start)]
native_wrapper=r"""
static int late_xubo_kind;
static int xubo_sets(int discard,xubo_set *u){
 assert(!discard);memset(u,0,3*sizeof *u);u[0].set=1;u[0].n=1;u[0].e[0]=(xubo_e){0x12340000,2,256};
 if(late_xubo_kind==1)pg++;if(late_xubo_kind==2)g_ubd_gen++;
 if(late_xubo_kind==3)g_tex_gen++;if(late_xubo_kind==4)g_samp_gen++;
 return 1;
}
static int native_table_gate(void){
 xdraw_t x={0};uint32_t binst0=7;
"""+native_gate+r"""
 assert(x.n_sets==1&&x.u[0].e[0].iova==0x12340000);return 1;
}
"""
# Extra production declarations for guard counters/mode are selected by agent's final names.
guard_globals="\n".join(x for x in exe.splitlines() if x.startswith("static uint64_t g_table_"))+"\n"
dqpart=r'''
enum {OP_DQCALL=1};
static int g_dq_swapped;static uint64_t g_dq_direct;
typedef struct {VkCommandBuffer cb;size_t n;_Alignas(16) uint8_t bytes[4096];} qpacket;
static qpacket packets[32];static unsigned npackets;
static void vk_dq_drain(void);
static void *rec_begin(unsigned op,VkCommandBuffer cb,size_t n){
 assert(op==OP_DQCALL&&n<=4096&&npackets<32);packets[npackets].cb=cb;packets[npackets].n=n;return packets[npackets].bytes;
}
static void rec_end(void *p){assert(p==packets[npackets].bytes);npackets++;}
'''
dqpart+=next(x for x in dq.splitlines() if x.startswith("typedef struct { void (*fn)"))+"\n"
dqpart+=next(x for x in dq.splitlines() if x.startswith("#define BEGIN("))+"\n"+function(dq,"put")+function(dq,"vk_dq_call")
decode=dq[dq.index("    case OP_DQCALL:"):dq.index("\n",dq.index("    case OP_DQCALL:"))]
dqpart+="\nstatic void dispatch(VkCommandBuffer cb,const uint8_t *p){switch(OP_DQCALL){\n"+decode+"\n}}\n"+r'''
static void vk_dq_drain(void){unsigned n=npackets;npackets=0;for(unsigned i=0;i<n;i++)dispatch(packets[i].cb,packets[i].bytes);}
typedef xdraw_t draw_arg;
static draw_arg received[8];static unsigned nreceived;
static void draw_callback(VkCommandBuffer cb,const void *arg){assert(cb==(VkCommandBuffer)(uintptr_t)0x123);received[nreceived++]=*(const draw_arg*)arg;}
'''
dqpart+=function(exe,"xdraw_call")

tests=r'''
static unsigned cases,checks;
#define CHECK(x) do{checks++;if(!(x)){fprintf(stderr,"FAIL case%u line%d: %s\n",cases,__LINE__,#x);exit(1);}}while(0)
static vkshader_t shaders[3];static dmsv_bind binds[3][2];
static int scenario;
static void reset_world(int ringone){
 for(int i=0;i<RING_N;i++){free(g_ring[i].img);free(g_ring[i].itid);free(g_ring[i].pend);}
 memset(g_ring,0,sizeof g_ring);memset(&g_tbl_overflow,0,sizeof g_tbl_overflow);fill_mutation=0;
 g_tbl_overflow_saved=g_tbl_overflow_hits=g_tbl_overflow_changed=0;memset(g_tblc,0,sizeof g_tblc);memset(&S,0,sizeof S);memset(&g_fd,0,sizeof g_fd);memset(&g_bc,0,sizeof g_bc);
 memset(descriptors,0,sizeof descriptors);memset(shaders,0,sizeof shaders);memset(binds,0,sizeof binds);
 memset(textures,0,sizeof textures);memset(views,0,sizeof views);memset(g_tex_gen_why,0,sizeof g_tex_gen_why);
 memset(g_ssbo_gen,0,sizeof g_ssbo_gen);memset(g_fd_n,0,sizeof g_fd_n);
 g_ring_on=1;g_ring_one=ringone;g_ring_cur=-1;next_set=1;
 g_set_epoch=1;g_cmd_gen=1;g_ubd_gen=1;g_tex_frame=1;g_table_fast_draw=1;g_sub_pass=1;g_draw_binst=0;g_bc_stale=0;g_tracing=0;g_var_now=0;g_fast_storage=0;
 g_tex_gen=g_samp_gen=pg=1;g_memo_push=1;g_native_compiling=0;g_x_nosetc=g_x_nosetc_bits=0;
 fence=10;done=9;job=10;texseq=sampseq=1;dropseq=markseq=0;ndrop=nmark=nreg=0;
 snapshot_ok=1;marks_on=ubd_pending=0;ring_alloc_ok=1;g_pool_tex_base=g_pool_samp_base=0;g_pdum_lo=-1;g_pdum_kinds=g_pdum_nf=g_pool_strict=0;
 op_updates=op_allocs=op_reads=op_desc=op_fill=0;V.turnip=1;V.tu_x_draw=draw_callback;
 for(unsigned i=0;i<IDS;i++){
  textures[i].d.target=1;textures[i].d.width=textures[i].d.height=16;textures[i].d.depth=1;textures[i].L.size=1024;
  tex_version[i]=sampler_version[i]=1;ready[i]=2;warm_id[i]=1;images[i].identity=i;image_view[i]=0x40000+i*0x100;
 }
 for(unsigned i=0;i<2;i++)for(unsigned j=0;j<NH;j++){handle_words[i][2*j]=(2+j+i)|((3+j)<<20);handle_words[i][2*j+1]=0;}
 memcpy(deferred_words,handle_words[1],sizeof deferred_words);
 for(unsigned st=0;st<3;st++){
  shaders[st].key=0xabc+st;shaders[st].stage=(int)st;shaders[st].nbind=2;shaders[st].b=binds[st];shaders[st].npool=2;
  binds[st][0]=(dmsv_bind){.kind=RK_TEXP,.desc=RD_IMAGE};binds[st][1]=(dmsv_bind){.kind=RK_SAMPP,.desc=RD_SAMPLER};
  shaders[st].tbl[0]=TBL_SLOTS+1;shaders[st].tbl[1]=TBL_SLOTS+POOL_TEX_SLOTS+1;
 }
 S.sh[0]=&shaders[0];S.sh[1]=&shaders[1];S.prog=(prog_t*)(uintptr_t)0x1234;S.prog_ok=1;S.pass_open=1;S.bound_pipe=0x222;
 for(int i=0;i<RING_N;i++)g_ring[i].set=vk_alloc_set(1);
 npackets=nreceived=0;g_dq_swapped=0;
}
static vkshader_t *cpu_table_shader(void){
 for(int st=0;st<3;st++)if(S.sh[st]&&S.sh[st]->ntbl)return S.sh[st];return NULL;
}
static VkDescriptorSet canonical(void){
 unsigned mask=0;int st=0;vkshader_t *ts=NULL;
 for(int i=0;i<3;i++){if(!S.sh[i])continue;mask|=tbl_kinds(S.sh[i])>>TBL_SLOTS;if(S.sh[i]->ntbl){ts=S.sh[i];st=i;}}
 return (mask||ts)?tbl_set(st,ts,mask):0;
}
static void remember(VkDescriptorSet table){
 g_fd.ok=1;g_fd.prim=3;g_fd.indexed=1;g_fd.binst=g_draw_binst;g_fd.gen=g_cmd_gen;g_fd.epoch=g_set_epoch;
 g_fd.sub_pass=g_sub_pass;g_fd.pool=vk_pool_gen();g_fd.p=S.bound_pipe;g_fd.prog=S.prog;g_fd.prog_ok=S.prog_ok;
 memcpy(g_fd.sh,S.sh,sizeof S.sh);memcpy(g_fd.bind_sig,S.bind_sig,sizeof S.bind_sig);
 memcpy(g_fd.a,&S.blend,sizeof g_fd.a);memcpy(g_fd.b,&S.vp,sizeof g_fd.b);g_fd.push_gen=g_memo_push;
 g_fd.tbl=g_bc.tbl=table;g_bc.gen=g_cmd_gen;
 g_fd.poolmask=0;g_fd.handle_table=0;for(int i=0;i<3;i++){if(!S.sh[i])continue;g_fd.poolmask|=tbl_kinds(S.sh[i])>>TBL_SLOTS;g_fd.handle_table|=S.sh[i]->ntbl!=0;}
 g_fd.table_frame=g_tex_frame;g_fd.ubd=g_ubd_gen;g_fd.tex=g_tex_gen;g_fd.samp=g_samp_gen;
}
static void make_cpu_table(void){
 shaders[1].ntbl=1;shaders[1].tbl_reg=2;shaders[1].tbl_off=0;
 shaders[1].tbl[0]=1;binds[1][0]=(dmsv_bind){.kind=RK_TEX_UBO,.desc=RD_SAMPLED,.dim=1,.samp=RS_TEX,.reg=2};
 S.ubo[1][2]=(p_bind_buf){.stage=1,.index=2,.addr=(uint64_t)(uintptr_t)handle_words[0],.size=sizeof handle_words[0]};
}
enum {UNCHANGED,VISIBLE_REG,FUTURE_REG,SAMPLER_SEQ,SAMPLER_GEN,POOL_GEN,TEX_BASE,SAMP_BASE,FULL_GEN,DROP,FIRST_USE,MARK,BACK_JOB,NO_SNAPSHOT,DEFERRED,SET_MISMATCH,RING_MISMATCH,NEW_SUB,NEW_CB,STALE_BC,EXHAUST,EXHAUST_MARKS,CPU_UBO_REBIND,CPU_BYTES,CPU_DEFERRED,MIXED_CPU,NO_TABLE,FIRST_DRAW,NO_RING,SAMPLER_ONLY,NEW_PASS,RETRY_CONTENT,FRAME,UBD_GEN,DISABLED,CACHE_DISABLED,REG_SAMEGEN,STAGE_TEX,STAGE_SAMP,SCENARIOS};
static const char *names[SCENARIOS]={"unchanged","visible-registration","future-registration","sampler-snapshot","sampler-generation","pool-generation","texture-base","sampler-base","full-generation","drop","first-use","mark","backward-job","missing-snapshot","deferred-UBD","bound-set-mismatch","ring-set-mismatch","new-submission","new-command-buffer","stale-bind-cache","ring-exhausted","ring-exhausted-marks","CPU-UBO-rebind","CPU-handle-bytes","CPU-deferred","mixed-CPU-and-pool","no-table","first-draw","ring-disabled","sampler-only","new-pass","retry-content","new-frame","deferred-generation","disabled","cache-disabled","visible-same-global-generation","stage-texture-generation","stage-sampler-generation"};
static void before_seed(int s){
 if(s==CPU_UBO_REBIND||s==CPU_BYTES||s==CPU_DEFERRED||s==MIXED_CPU)make_cpu_table();
 if(s==FIRST_USE||s==RETRY_CONTENT)ready[2]=0;
 if(s==MARK){marks_on=1;warm_id[2]=0;ready[2]=1;}
 if(s==NO_TABLE){S.sh[0]=S.sh[1]=NULL;}
 if(s==SAMPLER_ONLY){shaders[0].tbl[0]=0;shaders[1].tbl[0]=0;}
}
static void mutate(int s){
 switch(s){
 case REG_SAMEGEN:tex_version[2]++;registrations[nreg++]=(registration){2,job};texseq++;break;
 case FRAME:g_tex_frame++;break;
 case UBD_GEN:g_ubd_gen++;break;
 case DISABLED:g_table_fast_draw=0;break;
 case CACHE_DISABLED:g_x_nosetc_bits=8;break;
 case STAGE_TEX:g_tex_gen++;break;
 case STAGE_SAMP:g_samp_gen++;break;
 case VISIBLE_REG:tex_version[2]++;registrations[nreg++]=(registration){2,job};texseq++;g_tex_gen++;break;
 case FUTURE_REG:registrations[nreg++]=(registration){2,job+10};break;
 case SAMPLER_SEQ:sampseq++;break;
 case SAMPLER_GEN:sampler_version[3]++;g_samp_gen++;break;
 case POOL_GEN:pg++;break;
 case TEX_BASE:g_pool_tex_base=4;break;
 case SAMP_BASE:g_pool_samp_base=4;break;
 case FULL_GEN:tex_version[2]++;g_tex_gen_why[0]++;break;
 case DROP:tex_version[2]++;drops[ndrop++]=&images[2];dropseq=ndrop;break;
 case FIRST_USE:ready[2]=2;g_tex_gen_why[1]++;break;
 case MARK:warm_id[2]=1;mark_ids[nmark++]=2;markseq=nmark;break;
 case BACK_JOB:job--;break;
 case NO_SNAPSHOT:snapshot_ok=0;break;
 case DEFERRED:ubd_pending=1;break;
 case SET_MISMATCH:g_bc.tbl=120;break;
 case RING_MISMATCH:g_fd.tbl=g_bc.tbl=121;break;
 case NEW_SUB:g_set_epoch++;fence++;break;
 case NEW_CB:g_cmd_gen++;break;
 case STALE_BC:g_bc_stale=1;break;
 case EXHAUST:case EXHAUST_MARKS:
  tex_version[2]++;registrations[nreg++]=(registration){2,job};g_tex_gen++;texseq++;
  g_ring_one=0;for(int i=0;i<RING_N;i++)g_ring[i].fence=fence+1;
  if(s==EXHAUST_MARKS)marks_on=1;break;
 case CPU_UBO_REBIND:S.ubo[1][2].addr=(uint64_t)(uintptr_t)handle_words[1];break;
 case CPU_BYTES:handle_words[0][0]=5|(4<<20);break;
 case CPU_DEFERRED:ubd_pending=1;break;
 case MIXED_CPU:handle_words[0][0]=5|(4<<20);tex_version[3]++;registrations[nreg++]=(registration){3,job};g_tex_gen++;texseq++;break;
 case FIRST_DRAW:g_fd.ok=0;break;
 case NO_RING:g_ring_on=0;break;
 case NEW_PASS:g_sub_pass++;break;
 case RETRY_CONTENT:ready[2]=2;break;
 default:break;
 }
}
typedef struct {VkDescriptorSet set;VkDescriptorImageInfo descriptor[SET0_BINDINGS+1][NP];draw_arg draw;unsigned char ringmeta[offsetof(ring_slot,img)];uint64_t allocation_fence;int fast;uint64_t allocation,updates,reads,desc;} outcome;
static outcome run(int s,int accelerated,int queued,int ringone){
 reset_world(ringone);before_seed(s);remember(canonical());if(cpu_table_shader())CHECK(op_reads>0&&descriptors[g_fd.tbl][0][0].imageView!=vk_dummy_view(1,0,0,0,0));mutate(s);
 ring_slot prior_ring[RING_N];VkDescriptorImageInfo prior_contents[RING_N][SET0_BINDINGS+1][NP];
 memcpy(prior_ring,g_ring,sizeof prior_ring);for(int i=0;i<RING_N;i++)memcpy(prior_contents[i],descriptors[g_ring[i].set],sizeof prior_contents[i]);
 uint64_t writes0=op_updates,alloc0=op_allocs,reads0=op_reads,desc0=op_desc;
 int same=accelerated?fd_same(3,1,0):0;
 /* Validation itself must be read-only: no uploads, allocations or descriptor writes. */
 CHECK(op_updates==writes0&&op_allocs==alloc0&&op_reads==reads0&&op_desc==desc0);
 VkDescriptorSet table=same==1?g_fd.tbl:canonical();
 outcome o={0};o.fast=same==1;o.set=table;CHECK(table<SETS);
 if(s==EXHAUST||s==EXHAUST_MARKS){
  CHECK(!memcmp(prior_ring,g_ring,sizeof prior_ring));
  for(int i=0;i<RING_N;i++){CHECK(table!=g_ring[i].set);CHECK(!memcmp(prior_contents[i],descriptors[g_ring[i].set],sizeof prior_contents[i]));}
  CHECK(op_allocs==alloc0+1&&set_fence[table]==fence+1);
  CHECK(descriptors[table][POOL_B0][2].imageView==image_view[2]+tex_version[2]);
 }
 memcpy(o.descriptor,descriptors[table],sizeof o.descriptor);
 draw_arg arg={0};arg.size=sizeof arg;arg.n_sets=2;arg.indexed=1;arg.count=91;arg.first=3;arg.instances=2;arg.vertex_offset=-7;arg.first_instance=9;
 arg.ib=0x1122;arg.ib_off=UINT64_C(0xabc012345678);arg.index_type=VK_INDEX_TYPE_UINT32;
 arg.n_vb=2;arg.vb[0].buf=0x444;arg.vb[0].off=UINT64_C(0x123400001234);arg.vb[0].binding=2;
 arg.vb[1].buf=0x555;arg.vb[1].off=UINT64_C(0x567800005678);arg.vb[1].binding=7;
 for(unsigned i=0;i<2;i++){arg.u[i].set=i+1;arg.u[i].n=2;for(unsigned j=0;j<2;j++){arg.u[i].e[j].iova=UINT64_C(0xff0011223344)+i*4096+j*64;arg.u[i].e[j].binding=j+1;arg.u[i].e[j].range=256;}}
 if(g_ring_cur>=0)memcpy(o.ringmeta,&g_ring[g_ring_cur],sizeof o.ringmeta);o.allocation_fence=set_fence[table];
 g_dq_swapped=queued;vk_dq_call((VkCommandBuffer)(uintptr_t)0x123,xdraw_call,&arg,sizeof arg);
 memset(&arg,0xdd,sizeof arg);if(queued){CHECK(!nreceived);vk_dq_drain();}
 CHECK(nreceived==1);o.draw=received[0];o.allocation=op_allocs;o.updates=op_updates;o.reads=op_reads;o.desc=op_desc;
 return o;
}
static void late_tests(void){
 for(int kind=0;kind<5;kind++){
  cases++;reset_world(1);remember(canonical());CHECK(fd_same(3,1,0)==1);
  g_draw_binst=99;late_xubo_kind=kind;uint64_t w=op_updates,a=op_allocs;__typeof__(g_bc) bc_before=g_bc;
  int ok=native_table_gate();CHECK(ok==(kind==0));CHECK(op_updates==w&&op_allocs==a&&!npackets&&!nreceived&&!memcmp(&bc_before,&g_bc,sizeof g_bc));
  if(kind){CHECK(g_draw_binst==7);CHECK(canonical()!=0);}
 }
}

static void exhaust_ring(void){
 for(int i=0;i<RING_N;i++)g_ring[i].fence=fence+1;
}
static VkDescriptorSet overflow_seed(unsigned mask){
 reset_world(0);remember(canonical());mutate(VISIBLE_REG);exhaust_ring();
 VkDescriptorSet set=tbl_set(0,NULL,mask);
 CHECK(set&&g_tbl_overflow.slot.valid&&g_tbl_overflow.slot.set==set);
 for(int i=0;i<RING_N;i++)CHECK(set!=g_ring[i].set);
 remember(set);return set;
}
static void compare_current_full(VkDescriptorSet set,unsigned mask){
 /* The reference uses actual canonical full collection with every cache off. */
 int old=g_x_nosetc;g_x_nosetc=1;VkDescriptorSet full=tbl_set(0,NULL,mask);g_x_nosetc=old;
 for(unsigned k=0;k<POOL_TEX_SLOTS;k++)if(mask&(1u<<k))
  CHECK(!memcmp(descriptors[set][POOL_B0+k],descriptors[full][POOL_B0+k],sizeof descriptors[set][0]));
 if(mask&(1u<<POOL_TEX_SLOTS))CHECK(!memcmp(descriptors[set][POOL_SAMP_B],descriptors[full][POOL_SAMP_B],sizeof descriptors[set][0]));
}
static void overflow_tests(const char *only){
 const unsigned samps=1u<<POOL_TEX_SLOTS, mask=1u|samps;
 if(!only||!strcmp(only,"overflow-hit")){
  cases++;VkDescriptorSet set=overflow_seed(mask);uint64_t a=op_allocs,w=op_updates,d=op_desc;
  CHECK(tbl_set(0,NULL,mask)==set&&op_allocs==a&&op_updates==w&&op_desc==d);
  CHECK(g_tbl_overflow_hits==1&&fd_table_reuse_reason()==TFR_OK&&fd_same(3,1,0)==1);
  compare_current_full(set,mask);
 }
 if(!only||!strcmp(only,"overflow-kinds")){
  cases++;VkDescriptorSet set=overflow_seed(mask|2u);uint64_t a=op_allocs,w=op_updates,d=op_desc;
  CHECK(tbl_set(0,NULL,mask)==set&&op_allocs==a&&op_updates==w&&op_desc==d);
  CHECK(fd_table_reuse_reason()==TFR_OK);compare_current_full(set,mask);
  VkDescriptorImageInfo old[SET0_BINDINGS+1][NP];memcpy(old,descriptors[set],sizeof old);
  tbl_overflow_identity id;CHECK(tbl_overflow_identity_get(&id));
  CHECK(tbl_overflow_reuse_reason(set,mask|4u,&id)!=TFR_OK);
  VkDescriptorSet changed=tbl_set(0,NULL,mask|4u);CHECK(changed!=set);
  CHECK(!memcmp(old,descriptors[set],sizeof old));compare_current_full(changed,mask|4u);
 }
 const int drift[]={VISIBLE_REG,SAMPLER_SEQ,SAMPLER_GEN,POOL_GEN,TEX_BASE,SAMP_BASE,FULL_GEN,DROP,FIRST_USE,MARK,BACK_JOB,NEW_SUB,FRAME,NO_SNAPSHOT};
 if(!only||!strcmp(only,"overflow-drift"))for(unsigned k=0;k<sizeof drift/sizeof *drift;k++){
  cases++;VkDescriptorSet set=overflow_seed(mask);mutate(drift[k]);
  uint64_t a=op_allocs,w=op_updates,d=op_desc;tbl_overflow_identity now;
  int current=tbl_overflow_identity_get(&now);
  if(drift[k]==FRAME)CHECK(current&&tbl_overflow_reuse_reason(set,mask,&now)==TFR_OK&&fd_table_reuse_reason()==TFR_FRAME);
  else CHECK(!current||tbl_overflow_reuse_reason(set,mask,&now)!=TFR_OK);
  CHECK(op_allocs==a&&op_updates==w&&op_desc==d);
 }
 if(!only||!strcmp(only,"overflow-snapshot")){
  cases++;VkDescriptorSet set=overflow_seed(mask);VkDescriptorImageInfo old[SET0_BINDINGS+1][NP];memcpy(old,descriptors[set],sizeof old);
  /* Isolate exact snapshot identity: metadata drift alone must refuse, even
     if the generation counters have not changed. Compare actual contents. */
  texseq++;tex_version[2]++;tbl_overflow_identity now;CHECK(tbl_overflow_identity_get(&now));
  enum table_reuse_reason why=tbl_overflow_reuse_reason(set,mask,&now);
  VkDescriptorSet actual=why==TFR_OK?set:0;
  if(!actual){int oldcache=g_x_nosetc;g_x_nosetc=1;actual=tbl_set(0,NULL,mask);g_x_nosetc=oldcache;}
  CHECK(descriptors[actual][POOL_B0][2].imageView==image_view[2]+tex_version[2]);
  CHECK(why!=TFR_OK&&!memcmp(old,descriptors[set],sizeof old));
 }
 if(!only||!strcmp(only,"overflow-lease"))for(int field=0;field<4;field++){
  cases++;VkDescriptorSet set=overflow_seed(mask);tbl_overflow_identity now;CHECK(tbl_overflow_identity_get(&now));
  if(field==0)now.epoch++;if(field==1)now.ring.job++;if(field==2)now.ring.fence++;if(field==3)now.texseq++;
  CHECK(tbl_overflow_reuse_reason(set,mask,&now)!=TFR_OK);
 }
 if(!only||!strcmp(only,"overflow-fill"))for(int kind=1;kind<=7;kind++){
  cases++;reset_world(0);remember(canonical());mutate(VISIBLE_REG);exhaust_ring();
  fill_mutation=kind;VkDescriptorSet set=tbl_set(0,NULL,mask);
  CHECK(set&&fill_mutation==0&&!g_tbl_overflow.slot.valid&&g_tbl_overflow_changed==1);
  for(int i=0;i<RING_N;i++)CHECK(set!=g_ring[i].set);
 }
 if(!only||!strcmp(only,"overflow-future")){
  cases++;reset_world(0);remember(canonical());mutate(VISIBLE_REG);exhaust_ring();
  registrations[nreg++]=(registration){3,job+1};uint64_t visible=vk_reglog_visible_end(job);CHECK(visible<nreg);
  VkDescriptorSet set=tbl_set(0,NULL,mask);CHECK(g_tbl_overflow.slot.valid&&g_tbl_overflow.slot.logpos==visible);
  CHECK(tbl_set(0,NULL,mask)==set);
  VkDescriptorImageInfo old[SET0_BINDINGS+1][NP];memcpy(old,descriptors[set],sizeof old);
  job++;g_set_epoch++;texseq++;g_tex_gen++;tex_version[3]++;
  tbl_overflow_identity now;CHECK(tbl_overflow_identity_get(&now)&&tbl_overflow_reuse_reason(set,mask,&now)!=TFR_OK);
  VkDescriptorSet next=tbl_set(0,NULL,mask);CHECK(next!=set&&!memcmp(old,descriptors[set],sizeof old));
  CHECK(descriptors[next][POOL_B0][3].imageView==image_view[3]+tex_version[3]);compare_current_full(next,mask);
 }
}

int main(int argc,char **argv){
 for(int ringone=0;ringone<2;ringone++)for(int queued=0;queued<2;queued++)for(int s=0;s<SCENARIOS;s++){
  if(argc>1&&strcmp(argv[1],names[s]))continue;scenario=s;cases++;outcome ref=run(s,0,queued,ringone),got=run(s,1,queued,ringone);
  if(ref.set!=got.set||memcmp(ref.descriptor,got.descriptor,sizeof ref.descriptor)||memcmp(&ref.draw,&got.draw,sizeof ref.draw)||memcmp(ref.ringmeta,got.ringmeta,sizeof ref.ringmeta)||ref.allocation_fence!=got.allocation_fence){
   fprintf(stderr,"descriptor/draw mismatch %s ringone%d queued%d fast%d sets%"PRIu64"/%"PRIu64" contents-differ=%d\n",names[s],ringone,queued,got.fast,(uint64_t)ref.set,(uint64_t)got.set,memcmp(ref.descriptor,got.descriptor,sizeof ref.descriptor)!=0);CHECK(0);
  }
  if(s==UNCHANGED||s==NO_TABLE)CHECK(got.fast);
  else if(s!=FUTURE_REG&&s!=RETRY_CONTENT)CHECK(!got.fast);
  /* Pending entries alone are canonically current: no invented refresh policy. */
  if(s==RETRY_CONTENT)CHECK(got.fast);
 }
 if(argc==1||!strcmp(argv[1],"late"))late_tests();
 if(argc==1||!strncmp(argv[1],"overflow-",9))overflow_tests(argc==1?NULL:argv[1]);
 reset_world(1);
 printf("PASS actual fd_same/table-ring: %u scenarios/queue/ring combinations, %u checks; full canonical descriptor arrays + draw payloads equal, validator side-effect-free.\n",cases,checks);
 return 0;
}
'''
# This append point is finalized after production helper declarations stabilize.
translation=prefix+model+guard_globals+"".join(production[n] for n in production_names)+native_wrapper+dqpart+tests
variants={"correct":(translation,None)}
variants["missing_table_guard"]=(translation.replace(production["fd_same"],production["fd_same"].replace("enum table_reuse_reason reason = fd_table_reuse_reason();","enum table_reuse_reason reason = TFR_OK;",1),1),"CPU-handle-bytes")
for name,old,new,case in [
 ("sampler_snapshot","r->sampseq != id->sampseq","0","sampler-snapshot"),
 ("registration","vk_reglog_pending(r->logpos, id->job)","0","visible-same-global-generation"),
 ("drop","r->dropseq != id->dropseq","0","drop")]:
 bad=production["tbl_ring_reuse_reason"].replace("tbl_ring_reuse_reason(","tbl_ring_reuse_reason_bad(",1).replace(old,new,1)
 guard=production["fd_table_reuse_reason"].replace("tbl_ring_reuse_reason(","tbl_ring_reuse_reason_bad(",1)
 variants[name]=(translation.replace(production["fd_table_reuse_reason"],bad+guard,1),case)
variants["missing_late_recheck"]=(translation.replace(native_wrapper,native_wrapper.replace("if (reason != TFR_OK)","if (0)",1),1),"late")
# Exact removed marked-stale branch, prechange exec e000d2a2f284f9943d466ff9bd56ca6a3e7c95884be9d0f1b396d92e83ac6b4c.
old_stale=r"""
        if (g_ring_cur >= 0 && pool_mark_ready()) { ring_slot *c = &g_ring[g_ring_cur];
            if (c->valid && c->fence == f && c->tex_base == g_pool_tex_base && c->samp_base == g_pool_samp_base && c->jobpos <= jp) { g_ring_stale++; g_ring_ns += tick() - t0; return c->set; } }
"""
bad_ring=production["tbl_ring"].replace("if (pick < 0) { g_ring_none++;","if (pick < 0) { g_ring_none++;"+old_stale,1)
variants["old_exhausted_stale_set"]=(translation.replace(production["tbl_ring"],bad_ring,1),"ring-exhausted-marks")

bad_overflow=production["tbl_overflow_reuse_reason"].replace("return tbl_overflow_identity_equal(&g_tbl_overflow.id, now) ? TFR_OK : TFR_CONTEXT;","return TFR_OK;",1)
assert bad_overflow!=production["tbl_overflow_reuse_reason"]
variants["overflow_missing_snapshot"]=(translation.replace(production["tbl_overflow_reuse_reason"],bad_overflow,1),"overflow-snapshot")
bad_save=production["tbl_overflow_save"].replace("if (!tbl_overflow_identity_get(&after) || !tbl_overflow_identity_equal(before, &after))", "if (!tbl_overflow_identity_get(&after))",1).replace("if (tbl_ring_reuse_reason(&slot, &after.ring) != TFR_OK)","if (0)",1)
assert bad_save!=production["tbl_overflow_save"]
variants["overflow_unstable_publish"]=(translation.replace(production["tbl_overflow_save"],bad_save,1),"overflow-fill")

results={};commands=[]
for name,(code,case) in variants.items():
 c=out/("table-fast-draw-"+name+".c");binary=out/("table-fast-draw-"+name);c.write_text(code)
 cmd=["cc","-std=gnu11","-g","-O1","-Wall","-Wextra","-Werror","-Wno-missing-field-initializers",
  "-Wno-unused-variable","-Wno-unused-function","-Wno-misleading-indentation","-Wno-sign-compare",
  "-fsanitize=address,undefined","-fno-omit-frame-pointer"]
 for path in [a.vulkan_include,src,repo/"nxnative/dm/gfx/nvn",repo/"nxnative/dm/gfx/nvn/include"]:cmd+=["-I"+str(path)]
 cmd += [str(c),"-o",str(binary)];commands.append(cmd);subprocess.run(cmd,check=True)
 r=subprocess.run([str(binary)]+([case] if case else []),capture_output=True,text=True);log=r.stdout+r.stderr
 (out/("table-fast-draw-"+name+".log")).write_text(log);results[name]={"returncode":r.returncode,"output":log}
 if name=="correct":
  print(log,end="")
  if r.returncode:raise SystemExit(r.returncode)
 else:
  if r.returncode!=1 or "FAIL case" not in log:raise RuntimeError("control did not fail semantically: "+name+"\n"+log)
  if name not in ("missing_late_recheck","old_exhausted_stale_set") and not name.startswith("overflow_") and "contents-differ=1" not in log:raise RuntimeError("control did not detect descriptor content divergence: "+name)
  print("PASS negative control "+name+": "+log.strip())
(out/"table-fast-draw-manifest.json").write_text(json.dumps({"exec_sha256":hashlib.sha256(exe.encode()).hexdigest(),
 "dq_sha256":hashlib.sha256(dq.encode()).hexdigest(),"extracted":production_names+["native lane UBO resolution/final recheck","xdraw_t","xdraw_call","vk_dq_call","put","OP_DQCALL decoder"],
 "commands":commands,"results":results,"limits":"External registry/resources/Vulkan writes and DQ allocation modeled. Actual table build/patch/selection, fast-draw guard and DQ packing. Persistent-table allocator lease path explicitly disabled; no GPU/performance claim."},indent=2)+"\n")
