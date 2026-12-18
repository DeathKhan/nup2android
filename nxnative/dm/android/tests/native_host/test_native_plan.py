from pathlib import Path
import subprocess
import argparse
ap=argparse.ArgumentParser(description="Exercise actual native plan analysis with deterministic resource lookups.")
ap.add_argument("--vulkan-include",type=Path,required=True,help="Directory containing vulkan/vulkan.h")
args=ap.parse_args()
repo=Path(__file__).resolve().parents[5];src=repo/"nxnative/dm/android";out=repo/"dist/native-host-test"
out.mkdir(parents=True,exist_ok=True)
core=(src/"gfx_vk_core.c").read_text()
overlaps=next(line for line in core.splitlines() if line.startswith("int vk_ubd_overlaps("))+"\n"+next(line for line in core.splitlines() if line.startswith("int vk_ubd_pending("))

cache=(src/"gfx_vk_native_cache.inc").read_text(); exe=(src/"gfx_vk_exec.c").read_text();header=(src/"gfx_vk.h").read_text()
state=exe[exe.index("static struct {\n    const prog_t *prog"):exe.index("static p_tf_bind")]
kinds=header[header.index("enum { RK_SUPPORT"):header.index("typedef struct {",header.index('_Static_assert(sizeof(dmsv_bind)'))]
helpers=exe[exe.index("static uint64_t key64"):exe.index("typedef struct {\n    uint64_t key[3]")];helpers=helpers[helpers.index("static uint64_t key64"):];helpers=helpers[:helpers.index("static void bind_program")]+helpers[helpers.index("static void bind_program"):] if False else helpers
# key64->bind_program includes shader_dump, use only actual key64 + actual bind_program.
key=exe[exe.index("static uint64_t key64"):exe.index("\n",exe.index("static uint64_t key64"))]
bind=exe[exe.index("static void bind_program"):exe.index("typedef struct {\n    uint64_t key[3]")]
push=exe[exe.index("static void push_constants"):exe.index("static int memo_buffer")]
handles=exe[exe.index("static void bind_handles_rec"):exe.index("uint32_t g_sub_ops")]
sig=exe[exe.index("static inline uint64_t bind_sig_of"):exe.index("\n",exe.index("static inline uint64_t bind_sig_of"))]
plan=cache[cache.index("static void nc_mark_write"):cache.index("static uint32_t nc_pack")]
pre=r'''
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <assert.h>
#include "nvn_obj.h"
#include "gfx_vk_slot.h"
#define VKRED_ONCE(...) ((void)0)
enum { TBL_SLOTS=3 };
'''
stub=r'''
typedef struct vkimg {int unused;} vkimg_t;
typedef struct vkshader {int xfb,mesh_kind,fwmesh,pv_gs,gs_claim_invocations,ntbl,nbind,depth_repl;dmsv_bind b[16];uint8_t tbl[16];int writes;uint64_t key;} vkshader_t;
typedef struct {uint64_t lo,hi;} vkpool_t;
static struct {uint64_t lo,hi;} g_ubd[16];static int g_nubd;
static vkpool_t pool={0x1000,0x100000};
static vkpool_t *vk_pool_peek(uint64_t a,uint64_t n){return a>=pool.lo&&a+n<=pool.hi?&pool:NULL;}
static int shader_wmem(vkshader_t *s){return s->writes;}
static int set_memo_ok(vkshader_t *s){(void)s;return 1;}
static unsigned tbl_kinds(vkshader_t *s){(void)s;return 0;}
static vkshader_t shaders[8];
int prog_key(const prog_t *p,unsigned i,uint8_t key[8]){if(i)return 0;memset(key,0,8);key[7]=(uint8_t)(uintptr_t)p;return 1;}
int vk_shader_stage(uint64_t k){return k==2?1:k==1?0:-1;}
static vkshader_t *vk_shader(uint64_t k,int st){(void)st;return &shaders[k];}
static vkshader_t *vk_shader_pv_gs(vkshader_t *s){(void)s;return NULL;}
void vk_shader_missing(uint64_t k){(void)k;}
static void shader_dump(const prog_t *p,unsigned i,uint64_t k){(void)p;(void)i;(void)k;}
static uint64_t g_bind_gen[6],g_ubo_gen[6],g_ssbo_gen[6],g_memo_push=1;
static uint8_t P_alias[8],P_alias_views[8];

static void color_alias_map(int n,const void *v,uint32_t m,uint8_t *out){(void)n;(void)v;(void)m;memcpy(out,P_alias,8);}
'''
types=cache[cache.index("enum { NC_STATE"):cache.index("typedef struct {\n    VkFormat color")]
uniform_current='typedef struct {uint32_t nuniform;nc_uniform *uniform;} nc_entry;\n'+cache[cache.index("static int nc_uniforms_current("):cache.index("static int nc_matches(")]
tests=r'''
static _Alignas(8) uint8_t rec[4096];static size_t size;
static void append(uint32_t op,const void *data,size_t n){size_t z=(n+15)&~7ul;assert(size+z<=sizeof rec);op_hdr h={op,z};memcpy(rec+size,&h,8);memcpy(rec+size+8,data,n);memset(rec+size+8+n,0,z-8-n);size+=z;}
static void draw(void){p_draw d={.prim=4,.count=3,.instances=1};append(OP_DRAW,&d,sizeof d);}
static nc_plan *analyze(int expected){nc_plan *p=calloc(1,sizeof *p);__typeof__(S) old=S;uint64_t bg[6],ug[6],sg[6],gp=g_memo_push;memcpy(bg,g_bind_gen,sizeof bg);memcpy(ug,g_ubo_gen,sizeof ug);memcpy(sg,g_ssbo_gen,sizeof sg);assert(nc_analyze(rec,size,p)==expected);assert(!memcmp(&old,&S,sizeof S));assert(!memcmp(bg,g_bind_gen,sizeof bg)&&!memcmp(ug,g_ubo_gen,sizeof ug)&&!memcmp(sg,g_ssbo_gen,sizeof sg)&&gp==g_memo_push);return p;}
#define AT(f) offsetof(__typeof__(S),f)
int main(void){
 shaders[1].nbind=3;shaders[1].b[0]=(dmsv_bind){.kind=RK_CBUF,.reg=0,.count=1};shaders[1].b[1]=(dmsv_bind){.kind=RK_DRV,.reg=0,.count=1};shaders[1].b[2]=(dmsv_bind){.kind=RK_DRV,.reg=DMSH_PUSH_BANK,.count=1};
 S.sh[0]=&shaders[1];S.sh[1]=&shaders[2];S.prog_ok=1;S.ubo[0][0]=(p_bind_buf){.addr=0x2000,.size=256};S.ssbo[0][3]=(p_bind_buf){.addr=0x3000,.size=256};
 p_bind_buf u={.stage=0,.index=0,.addr=0x4000,.size=256};nc_plan *p;
 size=0;draw();draw();p=analyze(1);assert(p->nuniform==1&&p->uniform[0].address==0x2000&&p->uniform[0].bytes==256);assert(p->read[AT(ubo[0][0])]&&p->read[AT(ssbo[0][3])]&&p->read[AT(sh[2])]);free(p);
 size=0;append(OP_BIND_UBO,&u,sizeof u);draw();draw();p=analyze(1);assert(p->nuniform==1&&p->uniform[0].address==0x4000&&p->uniform[0].bytes==256);assert(p->write[AT(ubo[0][0])]&&!p->read[AT(ubo[0][0])]);free(p);
 size=0;draw();append(OP_BIND_UBO,&u,sizeof u);draw();p=analyze(1);assert(p->nuniform==2&&p->uniform[0].address==0x2000&&p->uniform[1].address==0x4000);assert(p->read[AT(ubo[0][0])]&&p->write[AT(ubo[0][0])]);free(p);
 // Pending updates only exclude actual frozen uniform ranges, with half-open endpoints.
 g_nubd=1;g_ubd[0].lo=0x8000;g_ubd[0].hi=0x8100;size=0;draw();p=analyze(1);free(p);
 g_ubd[0].lo=0x2100;g_ubd[0].hi=0x2200;p=analyze(1);free(p);
 g_ubd[0].lo=0x1f00;g_ubd[0].hi=0x2000;p=analyze(1);free(p);
 g_ubd[0].lo=0x20ff;g_ubd[0].hi=0x2200;p=analyze(0);free(p);
 nc_uniform deps[]={{0x2000,256},{0x4000,256}};nc_entry entry={2,deps};
 g_ubd[0].lo=0x8000;g_ubd[0].hi=0x8100;assert(nc_uniforms_current(&entry));
 g_ubd[0].lo=0x2100;g_ubd[0].hi=0x4000;assert(nc_uniforms_current(&entry));
 g_ubd[0].lo=0x4080;g_ubd[0].hi=0x4100;assert(!nc_uniforms_current(&entry));
 g_nubd=0;assert(nc_uniforms_current(&entry));g_nubd=1;
 g_ubd[0].lo=0x4080;g_ubd[0].hi=0x4100;size=0;append(OP_BIND_UBO,&u,sizeof u);draw();p=analyze(0);free(p);g_nubd=0;
 u=S.ubo[0][0];u.stage=0;u.index=0;size=0;append(OP_BIND_UBO,&u,sizeof u);draw();p=analyze(1);assert(p->write[AT(ubo[0][0])]&&!p->read[AT(ubo[0][0])]);free(p);
 p_bind_vbuf vb={.first=2,.n=1};vb.r[0].address=0x5000;vb.r[0].size=128;size=0;append(OP_BIND_VBUF,&vb,sizeof vb);draw();p=analyze(1);assert(p->write[AT(vbuf[2])]&&!p->read[AT(vbuf[2])]&&p->read[AT(vbuf[3])]);free(p);
 struct {uint16_t compute,offset;uint32_t size;uint8_t data[256];} pushrec={.offset=4,.size=4};size=0;append(OP_PUSH_CONST,&pushrec,offsetof(p_push_const,data)+4);draw();p=analyze(1);assert(p->write[AT(push[0])+4]&&!p->read[AT(push[0])+4]&&p->read[AT(push[0])]);free(p);

 p_bind_handles hb={.stage=0,.first=5,.n=1,.sseq=7};hb.h[0]=123;
 S.tex[0][5]=99;S.bind_sig[0]=bind_sig_of(OP_BIND_TEX,5,99,0);
 size=0;append(OP_BIND_TEX,&hb,sizeof hb);draw();p=analyze(1);
 assert(p->read[AT(bind_sig[0])]&&p->write[AT(bind_sig[0])]&&p->read[AT(tex[0][5])]&&p->write[AT(tex[0][5])]&&!p->write[AT(tex[0][4])]);free(p);
 p_stencil stencil={.face=1,.ref=91,.which=2};p_vp_swizzle sw={.first=2,.n=1};sw.sw[0][0]=1;
 size=0;append(OP_STENCIL,&stencil,sizeof stencil);append(OP_VP_SWIZZLE,&sw,sizeof sw);draw();p=analyze(1);
 assert(p->write[AT(sref[0])]&&!p->read[AT(sref[0])]&&p->read[AT(sref[1])]&&p->write[AT(vp_sw[2])]&&!p->read[AT(vp_sw[2])]&&p->read[AT(vp_sw[3])]);free(p);
 // A fragment-only program bind implicitly removes its previous generated GS.
 S.sh[2]=&shaders[3];shaders[3].pv_gs=1;p_bind_program bp={.prog=(const prog_t*)2,.stages=2};size=0;append(OP_BIND_PROGRAM,&bp,sizeof bp);draw();p=analyze(1);assert(p->read[AT(sh[2])]&&p->write[AT(sh[2])]);free(p);
 shaders[3].pv_gs=0;bp.stages=4;size=0;append(OP_BIND_PROGRAM,&bp,sizeof bp);draw();p=analyze(1);assert(!p->read[AT(sh[2])]&&p->write[AT(sh[2])]);free(p);
 size=0;draw();p=analyze(0);free(p);S.sh[2]=NULL;

 S.sh[2]=NULL;
 shaders[2].nbind=1;shaders[2].b[0]=(dmsv_bind){.kind=RK_TEX,.desc=RD_SAMPLED,.samp=RS_TEX,.count=1,.reg=5,.binding=4,.dim=1};
 S.tex[1][5]=123;S.tex_sseq[1][5]=9;
 size=0;draw();draw();p=analyze(1);assert(p->ntex==1&&p->texture[0].handle==123&&p->texture[0].sequence==9&&p->texture[0].stage==1&&p->read[AT(tex[1][5])]&&p->read[AT(tex_sseq[1][5])]);free(p);
 hb=(p_bind_handles){.stage=1,.first=5,.n=1,.sseq=11};hb.h[0]=456;
 size=0;append(OP_BIND_TEX,&hb,sizeof hb);draw();p=analyze(1);assert(p->ntex==1&&p->texture[0].handle==456&&p->texture[0].sequence==11&&p->write[AT(tex[1][5])]);free(p);
 hb.h[0]=123;size=0;draw();append(OP_BIND_TEX,&hb,sizeof hb);draw();p=analyze(1);assert(p->ntex==2&&p->texture[0].sequence==9&&p->texture[1].sequence==11);free(p);
 shaders[2].b[0].samp=RS_SLOT;size=0;draw();p=analyze(0);free(p);shaders[2].b[0].samp=RS_TEX;
 shaders[2].b[0].count=2;p=analyze(0);free(p);shaders[2].b[0].count=1;
 shaders[2].b[0].desc=RD_STORAGE;p=analyze(0);free(p);shaders[2].b[0].desc=RD_SAMPLED;
 p=calloc(1,sizeof *p);p->ntex=NC_TEX_LIMIT;for(unsigned i=0;i<NC_TEX_LIMIT;i++)p->texture[i].stage=2;assert(!nc_shader(p,1)&&p->ntex==NC_TEX_LIMIT);free(p);
 shaders[2].nbind=0;
 uint64_t update[3]={0x2000,8,7};size=0;append(OP_UPDATE_UB,update,sizeof update);draw();p=analyze(0);free(p);
 S.ubo[0][0].addr=pool.hi-128;size=0;draw();p=analyze(0);free(p);
 printf("PASS native plan actual analysis: uniform range dedup/overlap/endpoints and cache-hit rechecks, inherited reads, explicit/equal writes, read-before-write, partial vertex/push/stencil/swizzle state, handle-signature dependencies, implicit GS replacement, scalar sampled texture dedup/handle/sequence and unsupported sampler/array/storage/overflow refusals, unsupported effects, cross-chunk refusal, state/generation restoration.\n");
 return 0;
}
'''
translation=out/"native_plan.c";translation.write_text(pre+kinds+stub+overlaps+"\n"+state+key+bind+push+sig+handles+types+uniform_current+plan+tests)
cmd=["cc","-std=gnu11","-g","-O1","-Wall","-Wextra","-Werror","-Wno-missing-field-initializers","-Wno-misleading-indentation","-fsanitize=address,undefined","-fno-omit-frame-pointer"]
for p in [src,args.vulkan_include,repo/"nxnative/dm/gfx/nvn",repo/"nxnative/dm/gfx/nvn/include"]:cmd+=["-I"+str(p)]
subprocess.run(cmd+[str(translation),"-o",str(out/"native_plan")],check=True);subprocess.run([str(out/"native_plan")],check=True)

