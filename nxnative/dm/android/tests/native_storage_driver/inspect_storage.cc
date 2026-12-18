#include "tu_cmd_buffer.h"
#include "tu_shader.h"
#include "tu_knl.h"
#include "tu_query_pool.h"
#include <vector>
#include "fixture.h"
#include <set>
#include <array>
struct model {
  tu_cmd_buffer *cmd;tu_pipeline *pipe;const expected_draw *expected;const expected_vb_draw *expected_vb=nullptr;unsigned count,mode;
  struct group{uint64_t address;uint32_t words,flags;bool pending;}groups[64]={};
  uint32_t registers[65536]={};unsigned draws=0,errors=0;
  std::vector<std::vector<uint32_t>> snapshots;
  std::set<tu_bo*> descriptor_bos;
  const uint32_t *in_bo(tu_bo *bo,uint64_t address,unsigned words){
    if(bo&&bo->map&&address>=bo->iova&&address+4ull*words<=bo->iova+bo->size){
      if(address==descriptor_base)descriptor_bos.insert(bo);
      return(const uint32_t*)((const char*)bo->map+address-bo->iova);
    }return nullptr;
  }
  uint64_t descriptor_base=0;
  const uint32_t *resolve(uint64_t address,unsigned words){
    const uint32_t *p=in_bo(pipe->bo.bo,address,words);if(p)return p;
    for(unsigned i=0;i<MESA_SHADER_MESH_STAGES;i++)if(pipe->shaders[i]){p=in_bo(pipe->shaders[i]->bo.bo,address,words);if(p)return p;}
    for(auto cs:{&cmd->sub_cs,&cmd->draw_cs,&cmd->cs}){
      for(auto a:{&cs->read_only,&cs->read_write})for(unsigned i=0;i<a->bo_count;i++){p=in_bo(a->bos[i],address,words);if(p)return p;}
      p=in_bo(cs->refcount_bo,address,words);if(p)return p;
    }
    fprintf(stderr,"unresolved address %llx words=%u\n",(unsigned long long)address,words);abort();
  }
  void check(){
    if(draws>=count){errors++;return;}
    if(expected_vb){
      std::vector<uint32_t> snapshot;
      for(unsigned slot=0;slot<17;slot++){
        unsigned reg=REG_A6XX_VFD_VERTEX_BUFFER_BASE(slot);
        uint64_t base=registers[reg]|uint64_t(registers[reg+1])<<32;
        uint32_t size=registers[reg+2];
        snapshot.insert(snapshot.end(),registers+reg,registers+reg+3);
        if(base!=expected_vb[draws].base[slot]||size!=expected_vb[draws].size[slot]){
          if(errors<8)fprintf(stderr,"FAIL VB mode%x draw%u slot%u actual %llx+%x expected %llx+%x\n",mode,draws,slot,(unsigned long long)base,size,(unsigned long long)expected_vb[draws].base[slot],expected_vb[draws].size[slot]);
          errors++;
        }
      }
      snapshots.push_back(snapshot);draws++;return;
    }
    auto ds=&cmd->descriptors[VK_PIPELINE_BIND_POINT_GRAPHICS];
    unsigned reg=__SP_GFX_BINDLESS_BASE_DESCRIPTOR<A8XX>(cmd->device->physical_device->reserved_set_idx,{}).reg;
    descriptor_base=(registers[reg]|uint64_t(registers[reg+1])<<32)&~uint64_t(63);
    auto base=resolve(descriptor_base,ds->max_dynamic_offset_size/4);
    std::vector<uint32_t> snapshot;
    for(unsigned st=0;st<2;st++)for(unsigned binding=0;binding<3;binding++){
      auto layout=&ds->sets[st+1]->layout->binding[binding];
      auto words=base+((st+1)*TU_X_DYN_SLOT_BYTES+layout->dynamic_offset_offset)/4;
      unsigned n=binding<2?2:layout->size/4;
      snapshot.insert(snapshot.end(),words,words+n);
      uint64_t want=expected[draws].addr[st][binding];
      if(binding<2){
        uint32_t d0=A6XX_UBO_0_BASE_LO(want),d1=A6XX_UBO_1_BASE_HI(want>>32)|A6XX_UBO_1_SIZE(4096/16);
        if(words[0]!=d0||words[1]!=d1){if(errors<8)fprintf(stderr,"FAIL mode%x draw%u stage%u binding%u UBO actual %08x:%08x expected %08x:%08x\n",mode,draws,st,binding,words[1],words[0],d1,d0);errors++;}
      }else for(unsigned d=0;d<n;d+=FDL6_TEX_CONST_DWORDS){
        uint32_t desc[FDL6_TEX_CONST_DWORDS];memcpy(desc,words+d,sizeof desc);uint64_t got=tu_desc_get_buffer_addr<A8XX>(desc);
        if(got!=want){if(errors<8)fprintf(stderr,"FAIL mode%x draw%u stage%u SSBO descriptor%u actual %llx expected %llx\n",mode,draws,st,d/FDL6_TEX_CONST_DWORDS,(unsigned long long)got,(unsigned long long)want);errors++;}
      }
    }
    snapshots.push_back(snapshot);draws++;
  }
  void execute(const uint32_t*w,unsigned n,unsigned depth=0){
    if(depth>8)abort();
    for(unsigned i=0;i<n;){uint32_t h=w[i++],type=h>>28,cnt,reg=0,op=0;
      if(type==4){cnt=h&127;reg=(h>>8)&0x3ffff;}else if(type==7){cnt=h&0x3fff;op=(h>>16)&127;}else{fprintf(stderr,"bad packet %08x\n",h);abort();}
      if(i+cnt>n)abort();const uint32_t*p=w+i;i+=cnt;
      if(type==4){for(unsigned j=0;j<cnt;j++)if(reg+j<65536)registers[reg+j]=p[j];continue;}
      if(op==CP_CONTEXT_REG_BUNCH){for(unsigned j=0;j+1<cnt;j+=2)if(p[j]<65536)registers[p[j]]=p[j+1];continue;}
      if(op==CP_SET_DRAW_STATE){for(unsigned j=0;j<cnt;j+=3){uint32_t flags=p[j],id=(flags>>24)&63,sz=flags&65535;uint64_t a=p[j+1]|uint64_t(p[j+2])<<32;
        if(flags&CP_SET_DRAW_STATE__0_DISABLE_ALL_GROUPS)for(auto&g:groups)g={};
        if(flags&CP_SET_DRAW_STATE__0_DISABLE){groups[id]={};continue;}
        groups[id]={a,sz,flags,true};
      }}else if(op==CP_INDIRECT_BUFFER){if(cnt>=3)execute(resolve(p[0]|uint64_t(p[1])<<32,p[2]),p[2],depth+1);}
      else if(op==CP_DRAW_INDX_OFFSET){for(auto&g:groups)if(g.pending&&(g.flags&mode)){g.pending=false;if(g.words)execute(resolve(g.address,g.words),g.words,depth+1);}check();}
    }
  }
  void all(){auto cs=&cmd->draw_cs;for(unsigned i=0;i<cs->entry_count;i++){auto e=cs->entries[i];execute((const uint32_t*)((const char*)e.bo->map+e.offset),e.size/4);}execute(cs->start,cs->cur-cs->start);if(draws!=count){fprintf(stderr,"FAIL draws=%u expected=%u\n",draws,count);errors++;}}
};
extern "C" int storage_check(const VkCommandBuffer*cb,VkPipeline ph,const expected_draw*expected,unsigned count,unsigned require_rollover){
 unsigned failures=0;
 for(unsigned mode:{CP_SET_DRAW_STATE__0_BINNING,CP_SET_DRAW_STATE__0_GMEM,CP_SET_DRAW_STATE__0_SYSMEM}){
   model baseline;baseline.cmd=tu_cmd_buffer_from_handle(cb[0]);baseline.pipe=tu_pipeline_from_handle(ph);baseline.expected=expected;baseline.count=count;baseline.mode=mode;baseline.all();
   model native;native.cmd=tu_cmd_buffer_from_handle(cb[1]);native.pipe=tu_pipeline_from_handle(ph);native.expected=expected;native.count=count;native.mode=mode;native.all();
   if(baseline.snapshots!=native.snapshots){fprintf(stderr,"FAIL mode%x canonical/native descriptor bytes differ\n",mode);failures++;}
   if(require_rollover&&(baseline.descriptor_bos.size()<2||native.descriptor_bos.size()<2)){fprintf(stderr,"FAIL no descriptor allocation rollover\n");failures++;}
   failures+=baseline.errors+native.errors;
   uint64_t hash=1469598103934665603ull;
   for(const auto&snapshot:baseline.snapshots)for(uint32_t word:snapshot){hash^=word;hash*=1099511628211ull;}
   printf("semantic checksum mode%x=%016llx\n",mode,(unsigned long long)hash);
   printf("storage model mode=%x draws=%u/%u descriptor-BOs=%zu/%zu snapshots=%s errors=%u/%u\n",mode,baseline.draws,native.draws,baseline.descriptor_bos.size(),native.descriptor_bos.size(),baseline.snapshots==native.snapshots?"equal":"different",baseline.errors,native.errors);
 }
 return failures!=0;
}

extern "C" storage_metrics storage_get_metrics(VkCommandBuffer cb) {
  auto cmd=tu_cmd_buffer_from_handle(cb);storage_metrics out={};std::set<tu_bo*> bos;
  for(auto cs:{&cmd->cs,&cmd->draw_cs,&cmd->sub_cs}){
    auto a=cs->writeable?&cs->read_write:&cs->read_only;uint64_t words=0;
    for(unsigned i=0;i+1<a->bo_count;i++)words+=a->bos[i]->size/4;
    if(a->bo_count&&cs->cur)words+=cs->cur-(uint32_t*)a->bos[a->bo_count-1]->map;
    if(cs==&cmd->sub_cs)out.suballoc_words+=words;else out.command_words+=words;
    for(auto list:{&cs->read_only,&cs->read_write})for(unsigned i=0;i<list->bo_count;i++)bos.insert(list->bos[i]);
  }
  for(auto bo:bos)out.owned_bo_bytes+=bo->size;out.owned_bos=bos.size();return out;
}

extern "C" int vertex_binding_check(const VkCommandBuffer*cb,VkPipeline ph,const expected_vb_draw*expected,unsigned count){
  unsigned errors=0;
  for(unsigned mode:{CP_SET_DRAW_STATE__0_BINNING,CP_SET_DRAW_STATE__0_GMEM,CP_SET_DRAW_STATE__0_SYSMEM}){
    model singles,batches; model *arms[2]={&singles,&batches};
    for(unsigned arm=0;arm<2;arm++){
      auto m=arms[arm];m->cmd=tu_cmd_buffer_from_handle(cb[arm]);m->pipe=tu_pipeline_from_handle(ph);
      m->expected=nullptr;m->expected_vb=expected;m->count=count;m->mode=mode;m->all();errors+=m->errors;
      if(m->cmd->state.max_vbs_bound!=17||m->cmd->state.vertex_buffers.size!=68){fprintf(stderr,"FAIL VB highwater/snapshot size\n");errors++;}
      for(unsigned slot=0;slot<17;slot++)if(m->cmd->state.vb[slot].base!=expected[count-1].base[slot]||m->cmd->state.vb[slot].size!=expected[count-1].size[slot]){
        fprintf(stderr,"FAIL VB final CPU shadow slot%u\n",slot);errors++;
      }
    }
    bool same=singles.snapshots==batches.snapshots;if(!same){fprintf(stderr,"FAIL VB singleton/batched packet state differs\n");errors++;}
    uint64_t hash=1469598103934665603ull;for(const auto&snapshot:singles.snapshots)for(uint32_t word:snapshot){hash^=word;hash*=1099511628211ull;}
    printf("vertex model mode%x draws=%u/%u slots=17 snapshots=%s checksum=%016llx errors=%u/%u\n",mode,singles.draws,batches.draws,same?"equal":"different",(unsigned long long)hash,singles.errors,batches.errors);
  }
  return errors!=0;
}
