// Extension of the existing real-driver fixture: same draw/resource state in
// both arms, only singleton versus production contiguous-run VB calls differs.
static PFN_vkCmdBindVertexBuffers vb_dispatch;
static int vb_skip_slot16; // negative control only, resolved once outside recording
#define vkCmdBindVertexBuffers vb_dispatch
#include "vb_bind_runs_fixture.h"
#undef vkCmdBindVertexBuffers
typedef struct {uint32_t mask,nslots,slots[17];VkDeviceSize offsets[17];expected_vb_draw expected;} vb_step;
static vb_step vb_trace[DRAW_COUNT];
static void make_vb_trace(uint64_t address,unsigned count,unsigned shape){
  VkDeviceSize offsets[17];for(unsigned slot=0;slot<17;slot++)offsets[slot]=slot*65536;
  static const uint32_t mixed[]={0,1,3,7,15,0x10000,0x10001,0x18000,0x15555,0x1ffff,0xe,0xc3};
  for(unsigned i=0;i<count;i++){
    vb_step*t=&vb_trace[i];t->mask=shape==0?mixed[i%(sizeof mixed/sizeof mixed[0])]:shape==5?0x15:((1u<<shape)-1u);
    t->nslots=0;for(unsigned slot=0;slot<17;slot++)if(t->mask&(1u<<slot))t->slots[t->nslots++]=slot;
    for(unsigned slot=0;slot<17;slot++){
      if(t->mask&(1u<<slot))offsets[slot]=slot*65536+(i+1)*4096;
      t->offsets[slot]=offsets[slot];t->expected.base[slot]=address+offsets[slot];
      t->expected.size[slot]=(8u<<20)-(uint32_t)offsets[slot];
    }
  }
}
static int record_vb_batch(fixture*f,VkCommandBuffer c,unsigned path,unsigned count,int finish,uint64_t*calls){
  if(vkResetCommandBuffer(c,0))return 2;
  VkCommandBufferBeginInfo bi={VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};if(vkBeginCommandBuffer(c,&bi))return 2;
  VkRenderingAttachmentInfo ca[2]={{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,NULL,f->iv[0],VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,0,VK_NULL_HANDLE,0,VK_ATTACHMENT_LOAD_OP_LOAD,VK_ATTACHMENT_STORE_OP_STORE},{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,NULL,f->iv[1],VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,0,VK_NULL_HANDLE,0,VK_ATTACHMENT_LOAD_OP_LOAD,VK_ATTACHMENT_STORE_OP_STORE}};
  VkRenderingAttachmentInfo da={VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,NULL,f->iv[2],VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL,0,VK_NULL_HANDLE,0,VK_ATTACHMENT_LOAD_OP_LOAD,VK_ATTACHMENT_STORE_OP_STORE};
  VkRenderingInfo ri={VK_STRUCTURE_TYPE_RENDERING_INFO,NULL,0,{{0,0},{32,32}},1,0,2,ca,&da,NULL};vkCmdBeginRendering(c,&ri);
  VkViewport vp={0,0,32,32,0,1};VkRect2D sc={{0,0},{32,32}};
  vkCmdSetViewport(c,0,1,&vp);vkCmdSetScissor(c,0,1,&sc);vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_GRAPHICS,f->p);
  VkBuffer buffers[17];VkDeviceSize initial[17];for(unsigned slot=0;slot<17;slot++){buffers[slot]=f->buf;initial[slot]=slot*65536;}
  // Common initial state includes the high binding16; all later snapshots are68 DWORDs.
  f->bind_vb(c,0,17,buffers,initial);uint32_t offsets[6]={0};
  f->bind(c,VK_PIPELINE_BIND_POINT_GRAPHICS,f->pl,0,3,f->sets[0],6,offsets);
  xdraw_args draw={0};draw.size=sizeof draw;draw.count=3;draw.instances=1; // n_vb=0, n_sets=0 in BOTH arms.
  for(unsigned i=0;i<count;i++){
    const vb_step*t=&vb_trace[i];
    if(path)*calls+=vb_bind_runs(c,vb_skip_slot16?t->mask&~(1u<<16):t->mask,buffers,t->offsets);
    else for(unsigned j=0;j<t->nslots;j++){unsigned slot=t->slots[j];f->bind_vb(c,slot,1,buffers+slot,t->offsets+slot);(*calls)++;}
    f->xdraw(c,&draw);
  }
  return finish?finish_batch(c):0;
}
static int verify_vb_pair(fixture*f,VkCommandBuffer cb[2],unsigned count,unsigned shape){
  expected_vb_draw expected[DRAW_COUNT];for(unsigned i=0;i<count;i++)expected[i]=vb_trace[i].expected;
  uint64_t calls[2]={0};storage_metrics metrics[2];
  for(unsigned path=0;path<2;path++)if(record_vb_batch(f,cb[path],path,count,0,&calls[path]))return 2;
  int failed=vertex_binding_check(cb,f->p,expected,count);
  for(unsigned path=0;path<2;path++){
    metrics[path]=storage_get_metrics(cb[path]);
    printf("vertex record path=%s shape=%u count=%u calls=%llu command-words=%llu suballoc-words=%llu owned-BOs=%u bytes=%llu\n",path?"batched":"singletons",shape,count,(unsigned long long)calls[path],(unsigned long long)metrics[path].command_words,(unsigned long long)metrics[path].suballoc_words,metrics[path].owned_bos,(unsigned long long)metrics[path].owned_bo_bytes);
  }
  if(metrics[0].command_words!=metrics[1].command_words){fprintf(stderr,"FAIL VB command word count changed\n");failed=1;}
  if(calls[0]>calls[1]&&metrics[0].suballoc_words<=metrics[1].suballoc_words){fprintf(stderr,"FAIL VB no suballocation reduction\n");failed=1;}
  if(calls[0]==calls[1]&&metrics[0].suballoc_words!=metrics[1].suballoc_words){fprintf(stderr,"FAIL VB singleton-equivalent allocation changed\n");failed=1;}
  printf("vertex allocation saved-words=%lld ideal-state-words=%llu (allocator alignment and BO tails can affect totals)\n",(long long)(metrics[0].suballoc_words-metrics[1].suballoc_words),(unsigned long long)((calls[0]-calls[1])*68));
  for(unsigned path=0;path<2;path++)if(finish_batch(cb[path]))return 2;
  return failed;
}
static int vertex_binding_suite(fixture*f,VkCommandBuffer cb[2],uint64_t address,int perf){
  vb_dispatch=f->bind_vb;vb_skip_slot16=getenv("VB_BAD_SLOT")!=NULL;
  puts("VERTEX BINDING: actual Turnip streams, same shader/resources/draws and device-PFN bind on both arms; tu_x_draw n_vb=0. No queue submit.");
  for(unsigned shape=0;shape<=5;shape++){
    unsigned count=shape?32:128;make_vb_trace(address,count,shape);
    if(verify_vb_pair(f,cb,count,shape))return 1;
    // A second reset/re-record verifies retained BO reuse without stale state.
    if(verify_vb_pair(f,cb,count,shape))return 1;
  }
  if(!perf)return 0;
  puts("VB CPU RECORDING ONLY: timed reset/begin/state/bind/draw/end; checks outside timing; no GPU submit or performance claim.");
  const unsigned count=256,batches=512;
  for(unsigned shape=1;shape<=5;shape++){
    make_vb_trace(address,count,shape);if(verify_vb_pair(f,cb,count,shape))return 1;
    uint64_t calls=0;for(unsigned warm=0;warm<8;warm++)for(unsigned path=0;path<2;path++)if(record_vb_batch(f,cb[path],path,count,1,&calls))return 2;
    for(unsigned cycle=0;cycle<2;cycle++)for(unsigned slot=0;slot<4;slot++){
      unsigned path=slot==1||slot==2;calls=0;uint64_t wall=ns(CLOCK_MONOTONIC_RAW),cpu=ns(CLOCK_THREAD_CPUTIME_ID);
      for(unsigned b=0;b<batches;b++)if(record_vb_batch(f,cb[path],path,count,1,&calls))return 2;
      cpu=ns(CLOCK_THREAD_CPUTIME_ID)-cpu;wall=ns(CLOCK_MONOTONIC_RAW)-wall;
      printf("VB ABBA cycle=%u slot=%u path=%s bindings=%u sparse=%u draws/CB=%u total-draws=%u cpu-ns/draw=%.2f wall-ns/draw=%.2f calls=%llu\n",cycle,slot,path?"batched":"singletons",shape==5?3:shape,shape==5,count,batches*count,(double)cpu/(batches*count),(double)wall/(batches*count),(unsigned long long)calls);
    }
    if(verify_vb_pair(f,cb,count,shape))return 1;
  }
  return 0;
}
