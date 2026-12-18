#include "tu_cmd_buffer.h"
#include "tu_shader.h"
#include "tu_knl.h"
#include "tu_query_pool.h"
#include <vector>
extern "C" int chunk_check(VkCommandBuffer, VkPipeline, VkDescriptorSet, unsigned, unsigned, const char *);
extern "C" int chunk_check_queries(VkCommandBuffer, VkPipeline, VkQueryPool, const unsigned *, unsigned, const char *);
static std::vector<tu_bo *> capture_bos;
extern "C" void chunk_track_capture(VkCommandBuffer);
extern "C" void chunk_track_capture(VkCommandBuffer cb){auto c=tu_cmd_buffer_from_handle(cb);for(auto cs:{&c->sub_cs}){for(auto array:{&cs->read_only,&cs->read_write})for(unsigned i=0;i<array->bo_count;i++)capture_bos.push_back(array->bos[i]);if(cs->refcount_bo)capture_bos.push_back(cs->refcount_bo);}}
struct model {
  tu_cmd_buffer *cmd; tu_pipeline *pipe;
  struct group { uint64_t a; uint32_t n, flags; bool pending; } g[64] = {};
  uint32_t reg_value[65536] = {};
  struct query_event {uint64_t address;uint32_t flags,draws,counter_writes;};
  std::vector<query_event> events;
  std::vector<uint32_t> query_draws;
  unsigned counter_writes=0;
  bool query_active=false;
  unsigned draws=0, missing=0; std::vector<uint64_t> tables,vertices;
  const uint32_t *in_bo(tu_bo *bo,uint64_t a,unsigned n) { if(bo&&bo->map&&a>=bo->iova&&a+4ull*n<=bo->iova+bo->size) return (uint32_t*)((char*)bo->map+(a-bo->iova)); return nullptr; }
  const uint32_t *resolve(uint64_t a,unsigned n) {
    const uint32_t *p=in_bo(pipe->bo.bo,a,n); if(p)return p;
    for(unsigned i=0;i<MESA_SHADER_MESH_STAGES;i++) if(pipe->shaders[i]) { p=in_bo(pipe->shaders[i]->bo.bo,a,n); if(p)return p; }
    if(cmd->state.shaders[MESA_SHADER_COMPUTE]) {p=in_bo(cmd->state.shaders[MESA_SHADER_COMPUTE]->bo.bo,a,n);if(p)return p;}
    tu_cs *css[]={&cmd->sub_cs,&cmd->draw_cs,&cmd->cs};
    for(tu_cs *cs:css) { tu_bo_array *arrays[]={&cs->read_only,&cs->read_write}; for(tu_bo_array *ar:arrays) for(unsigned i=0;i<ar->bo_count;i++) {p=in_bo(ar->bos[i],a,n);if(p)return p;} p=in_bo(cs->refcount_bo,a,n);if(p)return p; }
    util_dynarray_foreach(&cmd->device->dump_bo_list,tu_bo *,bo){p=in_bo(*bo,a,n);if(p)return p;}
    for(auto bo:capture_bos){p=in_bo(bo,a,n);if(p)return p;}
    fprintf(stderr,"unresolved IB %llx words=%u\n",(unsigned long long)a,n); abort();
  }
  void reg_write(uint32_t reg,uint32_t value){if(reg<65536)reg_value[reg]=value;if(reg==REG_A6XX_RB_SAMPLE_COUNTER_CNTL)counter_writes++;}
  void check() {
    if(query_active){
      query_draws.push_back(draws);
      unsigned mode=reg_value[REG_A8XX_GRAS_SU_DEPTH_PLANE_CNTL]&A8XX_GRAS_SU_DEPTH_PLANE_CNTL_Z_MODE__MASK;
      if(mode!=A6XX_LATE_Z){fprintf(stderr,"FAIL query draw %u zmode=%u expected LATE_Z=%u\n",draws,mode,A6XX_LATE_Z);missing++;}
      if(reg_value[REG_A6XX_RB_SAMPLE_COUNTER_CNTL]&A6XX_RB_SAMPLE_COUNTER_CNTL_DISABLE){fprintf(stderr,"FAIL query counter disabled at draw %u\n",draws);missing++;}
    }
    unsigned base=__SP_GFX_BINDLESS_BASE_DESCRIPTOR<A8XX>(0, {}).reg;
    tables.push_back(reg_value[base]|(uint64_t)reg_value[base+1]<<32);
    unsigned vb=REG_A6XX_VFD_VERTEX_BUFFER_BASE(0);vertices.push_back(reg_value[vb]|(uint64_t)reg_value[vb+1]<<32);
  }
  void execute(const uint32_t *w,unsigned n,unsigned depth=0) {
    if(depth>8)abort();
    for(unsigned i=0;i<n;) { uint32_t h=w[i++], type=h>>28, cnt=0, reg=0, op=0;
      if(type==4){cnt=h&0x7f;reg=(h>>8)&0x3ffff;}
      else if(type==7){cnt=h&0x3fff;op=(h>>16)&0x7f;}
      else {fprintf(stderr,"bad packet %08x at %u/%u depth%u\n",h,i-1,n,depth);for(unsigned k=i>16?i-16:0;k<n;k++)fprintf(stderr,"%u:%08x ",k,w[k]);fprintf(stderr,"\n");abort();}
      if(i+cnt>n)abort(); const uint32_t *p=w+i; i+=cnt;
      if(type==4){for(unsigned j=0;j<cnt;j++)reg_write(reg+j,p[j]);continue;}
      if(op==CP_CONTEXT_REG_BUNCH){for(unsigned j=0;j+1<cnt;j+=2)reg_write(p[j],p[j+1]);continue;}
      if(op==CP_SET_DRAW_STATE){ for(unsigned j=0;j<cnt;j+=3) {uint32_t flags=p[j], id=(flags>>24)&63, sz=flags&65535;uint64_t a=p[j+1]|(uint64_t)p[j+2]<<32;
        if(flags&CP_SET_DRAW_STATE__0_DISABLE_ALL_GROUPS)for(auto &x:g)x={};
        if(flags&CP_SET_DRAW_STATE__0_DISABLE) {if(id==15||id==16){fprintf(stderr,"FAIL disabled pass-owned input group %u\n",id);missing++;}g[id]={};continue;}
        if(flags&CP_SET_DRAW_STATE__0_LOAD_IMMED){if(sz)execute(resolve(a,sz),sz,depth+1);continue;}
        g[id]={a,sz,flags,true};
      }}
      else if(op==CP_EVENT_WRITE7&&cnt>=3&&(p[0]&CP_EVENT_WRITE7_0_WRITE_SAMPLE_COUNT)){
        if((p[0]&CP_EVENT_WRITE7_0_EVENT__MASK)!=ZPASS_DONE){fprintf(stderr,"FAIL unexpected sample-count event\n");missing++;}
        bool end=p[0]&CP_EVENT_WRITE7_0_SAMPLE_COUNT_END_OFFSET;
        if(query_active==!end){fprintf(stderr,"FAIL duplicate/unmatched query event\n");missing++;}
        query_active=!end;
        events.push_back({p[1]|(uint64_t)p[2]<<32,p[0],draws,counter_writes});
      }
      else if(op==CP_INDIRECT_BUFFER){if(cnt>=3)execute(resolve(p[0]|(uint64_t)p[1]<<32,p[2]),p[2],depth+1);}
      else if(op==CP_DRAW_INDX_OFFSET||op==CP_DRAW_INDIRECT||op==CP_DRAW_INDX_INDIRECT||op==CP_DRAW_INDIRECT_MULTI){draws++;for(auto &x:g)if(x.pending&&(x.flags&CP_SET_DRAW_STATE__0_SYSMEM)){x.pending=false;if(x.n)execute(resolve(x.a,x.n),x.n,depth+1);}check();}
    }
  }
  void all(){auto cs=&cmd->draw_cs;for(unsigned i=0;i<cs->entry_count;i++){auto e=cs->entries[i];execute((const uint32_t*)((const char*)e.bo->map+e.offset),e.size/4);}execute(cs->start,cs->cur-cs->start);}
};

extern "C" int chunk_check(VkCommandBuffer cb,VkPipeline ph,VkDescriptorSet table,unsigned draws,unsigned tail,const char *label){
 model m;m.cmd=tu_cmd_buffer_from_handle(cb);m.pipe=tu_pipeline_from_handle(ph);fprintf(stderr,"check %s entries=%u tailwords=%td\n",label,m.cmd->draw_cs.entry_count,m.cmd->draw_cs.cur-m.cmd->draw_cs.start);m.all();
 auto set=tu_descriptor_set_from_handle(table);
 uint64_t expected=set ? set->va | BINDLESS_DESCRIPTOR_64B : 0;
 if(m.draws!=draws){fprintf(stderr,"FAIL draw count %s got=%u expected=%u\n",label,m.draws,draws);m.missing++;}
 if(m.tables.size()<tail){m.missing++;}else for(unsigned i=m.tables.size()-tail;i<m.tables.size();i++)if(m.tables[i]!=expected){fprintf(stderr,"FAIL set0 %s draw=%u got=%llx expected=%llx\n",label,i,(unsigned long long)m.tables[i],(unsigned long long)expected);m.missing++;}
 if(m.vertices.size()>=tail&&tail==2){auto n=m.vertices.size();if(m.vertices[n-2]!=m.vertices[0]||m.vertices[n-1]!=m.vertices[0]+256){fprintf(stderr,"FAIL captured vertex state %s\n",label);m.missing++;}}
 if(tail==1&&m.vertices.back()!=m.cmd->state.vb[0].base){fprintf(stderr,"FAIL ordinary vertex restore\n");m.missing++;}
 printf("chunk model %s: draws=%u last-table=%llx errors=%u\n",label,m.draws,(unsigned long long)(m.tables.empty()?0:m.tables.back()),m.missing);
 return m.missing!=0;
}

extern "C" int chunk_check_queries(VkCommandBuffer cb,VkPipeline ph,VkQueryPool qh,const unsigned *slots,unsigned pairs,const char *label){
 model m;m.cmd=tu_cmd_buffer_from_handle(cb);m.pipe=tu_pipeline_from_handle(ph);m.all();
 auto pool=tu_query_pool_from_handle(qh);
 if(m.events.size()!=pairs*2||m.counter_writes!=pairs*2||m.query_active){
   fprintf(stderr,"FAIL %s query events=%zu expected=%u counter writes=%u expected=%u active=%u\n",label,m.events.size(),pairs*2,m.counter_writes,pairs*2,m.query_active);m.missing++;
 }
 unsigned expected_draws=0;
 for(unsigned i=0;i<pairs;i++){
   unsigned n=slots[i]==3?1:2;expected_draws+=n;
   if(i*2+1>=m.events.size())continue;
   // tu_query_pool.cc's occlusion_query_slot: available,padding,begin,result,end,padding.
   uint64_t address=pool->bo->iova+pool->query_stride*slots[i]+16;
   auto b=m.events[i*2],e=m.events[i*2+1];
   uint32_t begin_flags=CP_EVENT_WRITE7_0_EVENT(ZPASS_DONE)|CP_EVENT_WRITE7_0_WRITE_SAMPLE_COUNT;
   uint32_t end_flags=begin_flags|CP_EVENT_WRITE7_0_SAMPLE_COUNT_END_OFFSET|CP_EVENT_WRITE7_0_WRITE_ACCUM_SAMPLE_COUNT_DIFF;
   if(b.address!=address||e.address!=address||b.flags!=begin_flags||e.flags!=end_flags||e.draws-b.draws!=n||b.counter_writes!=i*2+1||e.counter_writes!=i*2+2){
      fprintf(stderr,"FAIL %s query slot%u begin=%llx end=%llx expected=%llx flags=%x/%x drawdelta=%u expected=%u\n",label,slots[i],(unsigned long long)b.address,(unsigned long long)e.address,(unsigned long long)address,b.flags,e.flags,e.draws-b.draws,n);m.missing++;
   }
 }
 if(m.query_draws.size()!=expected_draws){fprintf(stderr,"FAIL %s active draws=%zu expected=%u\n",label,m.query_draws.size(),expected_draws);m.missing++;}
 printf("query model %s: begin/end pairs=%u current-address checks=%zu counter writes=%u active late-Z draws=%zu errors=%u\n",label,pairs,m.events.size(),m.counter_writes,m.query_draws.size(),m.missing);
 return m.missing!=0;
}
