#!/usr/bin/env python3
"""Actual XUBO eligibility, descriptor collection/memo and graphics override regression."""
from pathlib import Path
import argparse,hashlib,json,re,subprocess
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--vulkan-include",type=Path,required=True)
a=ap.parse_args();repo=Path(__file__).resolve().parents[5];src=repo/"nxnative/dm/android"
out=repo/"dist/native-host-test";out.mkdir(parents=True,exist_ok=True)
exe=(src/"gfx_vk_exec.c").read_text();hdr=(src/"gfx_vk.h").read_text()
fixture=Path(__file__).with_name("fast_storage_fixture.c").read_text()
def function(name):
 m=re.search(r"(?:^|\n)(?:static\s+)?(?:inline\s+)?[A-Za-z_][\w\s*]*\b"+name+r"\s*\([^;{}]*\)\s*\{",exe)
 if not m:raise ValueError("missing "+name)
 start=m.start();i=m.end();depth=1;state="code"
 while depth:
  c=exe[i];n=exe[i+1:i+2]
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
 return exe[start:i].strip()+"\n"
types=hdr[hdr.index("enum { RK_SUPPORT"):hdr.index("} vkshader_t;")+len("} vkshader_t;")]
state=exe[exe.index("static struct {\n    const prog_t *prog"):exe.index("static p_tf_bind")]
end=exe.index("} pkey;")+len("} pkey;");pkey=exe[exe.rfind("typedef struct {",0,end):end]
memo=exe[exe.index("enum { MEMO_CB ="):exe.index("// A cached shader may be rebound")]
prefix=fixture.split("/* PRODUCTION INSERT */")[0]+types+"\n"+state+pkey+"\n"
prefix+="\n".join(x for x in exe.splitlines() if x.startswith("static int g_fast_storage,") or x.startswith("static uint64_t g_fstorage_verify_hash["))+"\n"
environment=fixture.split("/* PRODUCTION INSERT */")[1].split("/* MEMO INSERT */")[0]
environment=environment.replace("resources[3][96]","resources[6][96]")
environment=environment.replace("(void)s;resource_calls++;*d=resources[st][b->binding];", "(void)s;resource_calls++;if(b->reg<0||b->reg>=16){*d=(VkDescriptorBufferInfo){vk_zero_buffer(),0,65536};return;}*d=resources[st][b->binding];",1)
environment+=r'''
static VkDeviceAddress vkGetBufferDeviceAddress(VkDevice dev,const VkBufferDeviceAddressInfo *i){
 (void)dev;return i->buffer==vk_zero_buffer()?0:(VkDeviceAddress)i->buffer<<32;
}
'''
names=["storage_dynamic_offset","fnv","memo_buffer","set_memo_ok","xubo_dyn","set_memo_get","stage_set","xubo_buf_addr","xubo_sets"]
prod={n:function(n) for n in names}
xutypes="\n".join(x.split("//")[0] for x in exe.splitlines() if x.startswith("typedef struct { uint64_t iova; uint32_t binding, range; } xubo_e;") or x.startswith("typedef struct { uint32_t set, n; xubo_e e[16]; } xubo_set;"))+"\n"
test=r'''
static unsigned cases,checks,shader_n;
#define CHECK(x) do{checks++;if(!(x)){fprintf(stderr,"FAIL case%u line%d: %s\n",cases,__LINE__,#x);exit(1);}}while(0)
static vkshader_t test_sh[128];static dmsv_bind test_bind[128];
static void reset_case(void){
 memset(&S,0,sizeof S);memset(g_smt,0,sizeof g_smt);memset(g_setc,0,sizeof g_setc);memset(sets,0,sizeof sets);
 memset(g_smcur,0,sizeof g_smcur);memset(g_smown,0,sizeof g_smown);memset(g_smsaved,0,sizeof g_smsaved);
 memset(g_stn,0,sizeof g_stn);memset(resources,0,sizeof resources);
 memset(g_ubo_gen,0,sizeof g_ubo_gen);memset(g_ssbo_gen,0,sizeof g_ssbo_gen);memset(g_bind_gen,0,sizeof g_bind_gen);
 next_set=1;g_set_epoch++;g_ubd_gen++;g_tex_gen++;g_samp_gen++;pool_generation++;
 g_buffer_memo=1;g_x_nosetmemo=g_x_setverify=g_x_nosetc=g_x_nodrvc=g_var_now=g_tracing=0;
 g_coll_st=-1;drift=0;resource_calls=collected_sets=0;g_fstorage_collecting=0;g_mrt_active=0;
 V.props.limits.minStorageBufferOffsetAlignment=256;
}
static unsigned read_byte(VkBuffer b,uint64_t off){
 return b==vk_zero_buffer()?0:(unsigned)((b*131+off*17)%251)+1;
}
static uint64_t read_hash(VkBuffer b,uint64_t off,uint64_t range){
 uint64_t h=0xcbf29ce484222325ull;uint64_t n=range<64?range:64;
 for(uint64_t i=0;i<n;i++)h=(h^read_byte(b,off+i))*0x100000001b3ull;
 return h;
}
static void check_effective(int slot,vkshader_t *s,VkDescriptorSet set,uint32_t *offsets,int eligible){
 descriptor got=sets[set][5];VkDescriptorBufferInfo want=resources[slot][5];if(s->b[0].reg<0||s->b[0].reg>=16)want=(VkDescriptorBufferInfo){vk_zero_buffer(),0,65536};
 CHECK(got.type==(s->dyn[0]?VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC:VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER));
 if(!eligible){
  uint64_t off=got.buffer.offset+(s->dyn[0]?offsets[0]:0);
  if(got.buffer.buffer!=want.buffer||off!=want.offset||got.buffer.range!=want.range)
   fprintf(stderr,"CBUF CONTENT WRONG shader-stage%d host-slot%d: descriptor buffer%llu offset%llu range%llu; expected buffer%llu offset%llu range%llu; zero-placeholder=%d\n",s->stage,slot,(unsigned long long)got.buffer.buffer,(unsigned long long)off,(unsigned long long)got.buffer.range,(unsigned long long)want.buffer,(unsigned long long)want.offset,(unsigned long long)want.range,got.buffer.buffer==vk_zero_buffer());
  CHECK(got.buffer.buffer==want.buffer&&off==want.offset&&got.buffer.range==want.range);
  CHECK(read_hash(got.buffer.buffer,off,got.buffer.range)==read_hash(want.buffer,want.offset,want.range));
  xubo_set u[3];CHECK(xubo_sets(0,u)==0); /* no later graphics fixup for these stages */
 }else{
  CHECK(got.buffer.buffer==vk_zero_buffer()&&got.buffer.offset==0&&got.buffer.range==65536&&offsets[0]==0);
  xubo_set u[3];memset(u,0,sizeof u);int n=xubo_sets(0,u);CHECK(n==1&&u[0].set==(uint32_t)s->set&&u[0].n==1);
  CHECK(u[0].e[0].binding==5&&u[0].e[0].iova==((uint64_t)want.buffer<<32)+want.offset&&u[0].e[0].range==want.range);
  VkBuffer b=(VkBuffer)(u[0].e[0].iova>>32);uint64_t off=u[0].e[0].iova&UINT32_MAX;
  CHECK(read_hash(b,off,u[0].e[0].range)==read_hash(want.buffer,want.offset,want.range));
  if(slot==1)CHECK(xubo_sets(1,u)==0); /* raster discard excludes fragment override */
 }
}
static void run_case(int stage,int slot,int flag,int reg,int dynamic){
 cases++;reset_case();CHECK(shader_n<128);unsigned id=shader_n++;
 vkshader_t *s=&test_sh[id];dmsv_bind *b=&test_bind[id];memset(s,0,sizeof *s);
 *b=(dmsv_bind){.kind=RK_CBUF,.desc=RD_UBO,.binding=5,.count=1,.reg=(int16_t)reg};
 s->stage=stage;s->key=id+1;s->dsl=id+20;s->set=slot<3?slot+1:0;s->nbind=1;s->b=b;s->dyn[0]=dynamic;s->ndyn=dynamic?1:0;
 V.tu_x_ubos=flag;S.sh[slot]=s;
 int eligible=flag&&stage>=0&&stage<=2&&reg>=0&&reg<16&&dynamic==1;
 CHECK(xubo_dyn(s,0)==eligible);
 resources[slot][5]=(VkDescriptorBufferInfo){10u+(unsigned)slot,256,128};
 if(reg>=0&&reg<16)S.ubo[slot][reg]=(p_bind_buf){.stage=slot,.index=reg,.addr=0x100000+slot*0x10000,.size=128};
 uint32_t ofs[96]={0};VkDescriptorSet set=stage_set(slot,s,ofs,NULL);check_effective(slot,s,set,ofs,eligible);
 uint64_t hit0=g_set_memo;VkDescriptorSet again=stage_set(slot,s,ofs,NULL);check_effective(slot,s,again,ofs,eligible);
 if(slot<3)CHECK(g_set_memo>hit0); /* existing graphics memo remains operative */
 else CHECK(g_set_memo==hit0); /* compute/task/mesh intentionally collect again */
 /* Address-only change: dynamic offset refresh or address override. */
 resources[slot][5].offset+=256;g_ubo_gen[slot]++;
 if(reg>=0&&reg<16)S.ubo[slot][reg].addr+=256;
 again=stage_set(slot,s,ofs,NULL);check_effective(slot,s,again,ofs,eligible);
 /* New backing and range: memo must miss if it owns the real descriptor. */
 resources[slot][5].buffer+=100;resources[slot][5].range=96;g_ubo_gen[slot]++;
 if(reg>=0&&reg<16)S.ubo[slot][reg].size=96;
 again=stage_set(slot,s,ofs,NULL);check_effective(slot,s,again,ofs,eligible);
 /* Deferred shadow version/pool/epoch changes still reach real descriptor/address. */
 resources[slot][5].buffer+=100;resources[slot][5].offset+=128;g_ubd_gen++;pool_generation++;
 again=stage_set(slot,s,ofs,NULL);check_effective(slot,s,again,ofs,eligible);
 g_set_epoch++;resources[slot][5].offset+=256;
 again=stage_set(slot,s,ofs,NULL);check_effective(slot,s,again,ofs,eligible);
}
int main(int argc,char **argv){
 if(argc>1&&!strcmp(argv[1],"compute")){run_case(5,5,1,0,1);return 0;}
 if(argc>1&&!strcmp(argv[1],"invalid-reg")){run_case(0,0,1,16,1);return 0;}
 for(int flag=0;flag<2;flag++)for(int stage=0;stage<8;stage++){
  int slot=stage==6?3:stage==7?4:stage;
  run_case(stage,slot,flag,0,1);
  run_case(stage,slot,flag,0,0);
 }
 for(int st=0;st<3;st++){run_case(st,st,1,-1,1);run_case(st,st,1,16,1);}
 /* Shader-stage eligibility governs even a non-graphics shader temporarily
    presented in a graphics host slot: its real descriptor remains memo-tracked. */
 run_case(5,0,1,0,1);run_case(6,1,1,0,1);run_case(7,2,1,0,1);
 /* Generated mesh pass-through shader is a real stage0 VS. */
 run_case(0,0,1,15,1);
 printf("PASS actual XUBO stage contract: %u cases / %u checks; stage_set and memo real descriptors/offset refresh for non-graphics and invalid registers; graphics placeholders replaced by exact xubo_sets GPU addresses/ranges; flag-off/static paths preserved.\n",cases,checks);
 return 0;
}
'''
code=prefix+environment+memo+xutypes+"".join(prod[n] for n in names)+test
old="static inline int xubo_dyn(const vkshader_t *s, int i) { return V.tu_x_ubos && s->dyn[i] == 1 && s->b[i].kind == RK_CBUF; }\n"
variants={"correct":(code,None),"old_compute":(code.replace(prod["xubo_dyn"],old,1).replace("CHECK(xubo_dyn(s,0)==eligible);","/* exercise collection rather than stop at eligibility */",1),"compute")}
commands=[];results={}
for name,(text,arg) in variants.items():
 c=out/("xubo-stages-"+name+".c");binary=out/("xubo-stages-"+name);c.write_text(text)
 cmd=["cc","-std=gnu11","-g","-O1","-Wall","-Wextra","-Werror","-Wno-missing-field-initializers","-Wno-unused-variable","-Wno-unused-function","-Wno-misleading-indentation","-Wno-sign-compare","-fsanitize=address,undefined","-fno-omit-frame-pointer"]
 for p in [a.vulkan_include,src,repo/"nxnative/dm/gfx/nvn",repo/"nxnative/dm/gfx/nvn/include"]:cmd+=["-I"+str(p)]
 cmd += [str(c),"-o",str(binary)];commands.append(cmd);subprocess.run(cmd,check=True)
 r=subprocess.run([str(binary)]+([arg] if arg else []),text=True,capture_output=True);log=r.stdout+r.stderr
 (out/("xubo-stages-"+name+".log")).write_text(log);results[name]={"returncode":r.returncode,"output":log}
 if name=="correct":
  print(log,end="")
  if r.returncode:raise SystemExit(r.returncode)
 else:
  if r.returncode!=1 or "FAIL case" not in log or "zero-placeholder=1" not in log:raise RuntimeError("negative control did not fail semantically: "+name+"\n"+log)
  print("PASS negative "+name+": "+log.strip())
(out/"xubo-stages-manifest.json").write_text(json.dumps({"exec_sha256":hashlib.sha256(exe.encode()).hexdigest(),
 "extracted":names,"commands":commands,"results":results,
 "old_predicate":"Exact pre-fix one-line xubo_dyn, formerly exec3391",
 "limits":"Resource callbacks and descriptor writes modeled. Actual eligibility, collection/memo and graphics address packet generation. No driver execution, pixels or device performance."},indent=2)+"\n")

