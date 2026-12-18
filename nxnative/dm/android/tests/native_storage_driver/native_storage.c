// Mixed CBUF/c0/SSBO descriptor ordering, derived from native_chunk setup.
// Records real Turnip command streams; never submits to hardware.
#include <vulkan/vulkan.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include <dlfcn.h>
#define MAXID 400000
typedef struct { uint32_t op, a[8]; int n; } Ty;
static Ty *ty; static int32_t *dset, *dbind; static uint8_t *dblock; static uint32_t *cval;
static VkDescriptorSetLayoutBinding B[8][128]; static int NB[8]; static int maxset = -1; static int g_dyn = 0;
#include "fixture.h"
struct mapped_regs { VkStructureType sType; const void *pNext; uint32_t n; uint8_t binding[32], reg[32]; };
static uint32_t *rd(const char *p, size_t *nw) { FILE *f = fopen(p, "rb"); if (!f) return NULL; fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET); uint32_t *w = malloc(n); if (fread(w, 1, n, f) != (size_t)n) { fclose(f); free(w); return NULL; } fclose(f); *nw = n / 4; return w; }
// reflects one module: its execution model, its bindings into B (sets moved), its vertex input locations (a vertex module) and whether it has push constants
static int reflect(uint32_t *w, size_t nw, int m, VkShaderStageFlagBits *stage, char *ename, uint32_t *inlocs, int *pc) {
    uint32_t bound = w[3]; if (bound > MAXID) return 0;
    memset(ty, 0, bound * sizeof *ty); memset(dset, 0xff, bound * 4); memset(dbind, 0xff, bound * 4); memset(dblock, 0, bound); memset(cval, 0, bound * 4);
    int32_t *loc = malloc(bound * 4); memset(loc, 0xff, bound * 4); uint32_t model = 99;
    for (size_t i = 5; i < nw;) { uint32_t op = w[i] & 0xffff, len = w[i] >> 16; if (!len) break; uint32_t *o = w + i;
        if (op == 15) { model = o[1]; snprintf(ename, 64, "%s", (char *)(o + 3)); }
        else if (op == 71) { if (o[2] == 34) { /* preserve explicit test shader set numbering */ dset[o[1]] = (int32_t)o[3]; } else if (o[2] == 33) dbind[o[1]] = (int32_t)o[3]; else if (o[2] == 2) dblock[o[1]] = 1; else if (o[2] == 3) dblock[o[1]] = 2; else if (o[2] == 30) loc[o[1]] = (int32_t)o[3]; }
        else if (op == 43) cval[o[2]] = o[3];
        else if (op >= 25 && op <= 30) { Ty *t = &ty[o[1]]; t->op = op; t->n = len - 2 > 8 ? 8 : (int)len - 2; memcpy(t->a, o + 2, (size_t)t->n * 4); }
        else if (op == 32) { Ty *t = &ty[o[1]]; t->op = 32; t->a[0] = o[2]; t->a[1] = o[3]; }
        else if (op == 59) { uint32_t id = o[2], sc = o[3], t = ty[o[1]].a[1], cnt = 1;
            if (sc == 9) *pc = 1;
            if (sc == 1 && model == 0 && loc[id] >= 0 && loc[id] < 32) *inlocs |= 1u << loc[id];
            if ((sc == 0 || sc == 2 || sc == 12) && dset[id] >= 0 && dset[id] < 8 && NB[dset[id]] < 128) {
                while (ty[t].op == 28 || ty[t].op == 29) { cnt *= ty[t].op == 28 ? cval[ty[t].a[1]] : 64; t = ty[t].a[0]; }
                VkDescriptorType dt;
                if (sc == 12 || (sc == 2 && dblock[t] == 2)) dt = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC;
                else if (sc == 2) { int nd = 0; for (int q = 0; q < NB[dset[id]]; q++) nd += B[dset[id]][q].descriptorType == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC; dt = g_dyn && nd < 8 && cnt == 1 ? VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC : VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER; }
                else if (ty[t].op == 27) dt = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
                else if (ty[t].op == 26) dt = VK_DESCRIPTOR_TYPE_SAMPLER;
                else if (ty[t].op == 25) { uint32_t dim = ty[t].a[1], smp = ty[t].a[5]; dt = dim == 5 ? (smp == 2 ? VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER : VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER) : smp == 2 ? VK_DESCRIPTOR_TYPE_STORAGE_IMAGE : VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE; }
                else dt = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
                int s = dset[id]; B[s][NB[s]++] = (VkDescriptorSetLayoutBinding){(uint32_t)dbind[id], dt, cnt, VK_SHADER_STAGE_ALL_GRAPHICS, NULL}; if (s > maxset) maxset = s; } }
        i += len; }
    free(loc);
    *stage = model == 0 ? VK_SHADER_STAGE_VERTEX_BIT : model == 3 ? VK_SHADER_STAGE_GEOMETRY_BIT : model == 4 ? VK_SHADER_STAGE_FRAGMENT_BIT : 0;
    return *stage != 0;
}

typedef struct {
 VkDevice dev;VkPipeline p,p2;VkPipelineLayout pl,alt;VkBuffer buf;VkImageView iv[3];VkDescriptorSet sets[2][3];
 PFN_vkCmdBindVertexBuffers bind_vb;PFN_vkCmdBindDescriptorSets bind;bind_offsets_fn bind_offsets;void(*xdraw)(VkCommandBuffer,const void*);void(*xubo)(VkCommandBuffer,uint32_t,uint32_t,const void*);
} fixture;
typedef struct {uint32_t offsets[6],version;VkPipelineLayout layout;xdraw_args draw;expected_draw expected;} trace_step;
typedef struct {uint64_t native,canonical;} coverage;
static trace_step trace[DRAW_COUNT];
static uint64_t ns(clockid_t which){struct timespec t;clock_gettime(which,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static void make_trace(fixture*f,uint64_t address,unsigned count,int single,int alternate_layout){
 for(unsigned i=0;i<count;i++){
  trace_step*t=&trace[i];memset(t,0,sizeof*t);t->version=i>=count/2;t->layout=alternate_layout&&((i/128)&1)?f->alt:f->pl;
  t->draw.size=sizeof t->draw;t->draw.n_sets=2;t->draw.count=3;t->draw.instances=1;
  for(unsigned st=0;st<2;st++){
   unsigned step=single&&st==1?0:i/2;
   t->offsets[3*st+1]=65536+((step+st)%19)*4096;t->offsets[3*st+2]=262144+((step+st)%23)*4096;
   t->expected.addr[st][0]=address+2097152+st*262144+(i/97)*4096;
   t->expected.addr[st][1]=address+t->version*1048576+t->offsets[3*st+1];
   t->expected.addr[st][2]=address+t->version*1048576+t->offsets[3*st+2];
   t->draw.u[st].set=st+1;t->draw.u[st].n=1;t->draw.u[st].e[0]=(xubo_entry){t->expected.addr[st][0],0,4096};
  }
 }
}
static int finish_batch(VkCommandBuffer c){vkCmdEndRendering(c);return vkEndCommandBuffer(c)!=VK_SUCCESS;}
static int record_batch(fixture*f,VkCommandBuffer c,unsigned path,unsigned count,int single,int bad,int finish,coverage*out){
 if(vkResetCommandBuffer(c,0))return 2;
 VkCommandBufferBeginInfo bi={VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};if(vkBeginCommandBuffer(c,&bi))return 2;
 VkRenderingAttachmentInfo ca[2]={{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,NULL,f->iv[0],VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,0,VK_NULL_HANDLE,0,VK_ATTACHMENT_LOAD_OP_LOAD,VK_ATTACHMENT_STORE_OP_STORE},{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,NULL,f->iv[1],VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,0,VK_NULL_HANDLE,0,VK_ATTACHMENT_LOAD_OP_LOAD,VK_ATTACHMENT_STORE_OP_STORE}};
 VkRenderingAttachmentInfo da={VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO,NULL,f->iv[2],VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL,0,VK_NULL_HANDLE,0,VK_ATTACHMENT_LOAD_OP_LOAD,VK_ATTACHMENT_STORE_OP_STORE};
 VkRenderingInfo ri={VK_STRUCTURE_TYPE_RENDERING_INFO,NULL,0,{{0,0},{32,32}},1,0,2,ca,&da,NULL};vkCmdBeginRendering(c,&ri);
 VkViewport vp={0,0,32,32,0,1};VkRect2D sc={{0,0},{32,32}};VkDeviceSize vo=0;
 vkCmdSetViewport(c,0,1,&vp);vkCmdSetScissor(c,0,1,&sc);vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_GRAPHICS,f->p);vkCmdBindVertexBuffers(c,0,1,&f->buf,&vo);
 f->bind(c,VK_PIPELINE_BIND_POINT_GRAPHICS,f->pl,0,1,&f->sets[0][0],0,NULL);
 for(unsigned i=0;i<count;i++){
  trace_step*t=&trace[i];unsigned nsets=single&&i&&trace[i-1].version==t->version?1:2;
  if(i==count/3||i==2*count/3)vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_GRAPHICS,i==count/3?f->p2:f->p);
  if(path&&bad)for(unsigned st=0;st<2;st++)f->xubo(c,st+1,1,t->draw.u[st].e);
  if(path){uint32_t fast=f->bind_offsets(c,t->layout,1,nsets,f->sets[t->version]+1,3*nsets,t->offsets);out->native+=fast!=0;out->canonical+=fast==0;}
  else{f->bind(c,VK_PIPELINE_BIND_POINT_GRAPHICS,t->layout,1,nsets,f->sets[t->version]+1,3*nsets,t->offsets);out->canonical++;}
  // Both arms use the identical draw entry, payload, and xubo-after-bind order.
  if(path&&bad){xdraw_args wrong=t->draw;wrong.n_sets=0;f->xdraw(c,&wrong);}else f->xdraw(c,&t->draw);
 }
 return finish?finish_batch(c):0;
}
static int verify_pair(fixture*f,VkCommandBuffer cb[2],unsigned count,int single,int bad){
 expected_draw expected[DRAW_COUNT];for(unsigned i=0;i<count;i++)expected[i]=trace[i].expected;
 coverage c[2]={{0}};
 for(unsigned path=0;path<2;path++)if(record_batch(f,cb[path],path,count,single,bad,0,&c[path]))return 2;
 static unsigned checked;int failed=storage_check(cb,f->p,expected,count,checked++==0);
 for(unsigned path=0;path<2;path++){
  storage_metrics m=storage_get_metrics(cb[path]);
  printf("record path=%s count=%u stage-range=%s native=%llu canonical=%llu command-words=%llu suballoc-words=%llu owned-BOs=%u bytes=%llu\n",
   path?"offsets":"canonical",count,single?"VS":"VS+FS",(unsigned long long)c[path].native,(unsigned long long)c[path].canonical,
   (unsigned long long)m.command_words,(unsigned long long)m.suballoc_words,m.owned_bos,(unsigned long long)m.owned_bo_bytes);
  if(finish_batch(cb[path]))return 2;
 }
 if(!bad&&(!c[1].native||c[1].canonical<2)){fprintf(stderr,"FAIL missing native or fresh/set-rollover fallback coverage\n");failed=1;}
 return failed;
}
static int benchmark(fixture*f,VkCommandBuffer cb[2],uint64_t address){
 const unsigned counts[2]={32,DRAW_COUNT},batches[2]={2048,256};
 puts("CPU RECORDING ONLY: same tu_x_draw/resource trace; device PFN canonical bind versus tu_x_bind_offsets. Timed reset/begin/state/bind/draw/upload/end, no queue submit. Parsing/checksums outside timing.");
 for(unsigned shape=0;shape<2;shape++)for(int single=0;single<2;single++){
  unsigned count=counts[shape],nb=batches[shape];make_trace(f,address,count,single,0);
  if(verify_pair(f,cb,count,single,0))return 1;
  coverage warm={0};for(unsigned w=0;w<8;w++)for(unsigned path=0;path<2;path++)if(record_batch(f,cb[path],path,count,single,0,1,&warm))return 2;
  for(unsigned cycle=0;cycle<2;cycle++)for(unsigned slot=0;slot<4;slot++){
   unsigned path=slot==1||slot==2;coverage cov={0};uint64_t wall=ns(CLOCK_MONOTONIC_RAW),cpu=ns(CLOCK_THREAD_CPUTIME_ID);
   for(unsigned b=0;b<nb;b++)if(record_batch(f,cb[path],path,count,single,0,1,&cov))return 2;
   cpu=ns(CLOCK_THREAD_CPUTIME_ID)-cpu;wall=ns(CLOCK_MONOTONIC_RAW)-wall;
   printf("ABBA cycle=%u slot=%u path=%s draws/CB=%u stage-range=%s batches=%u total-draws=%u cpu-ns/draw=%.2f wall-ns/draw=%.2f native=%llu canonical=%llu\n",
    cycle,slot,path?"offsets":"canonical",count,single?"VS":"VS+FS",nb,nb*count,(double)cpu/(nb*count),(double)wall/(nb*count),
    (unsigned long long)cov.native,(unsigned long long)cov.canonical);
  }
  // Re-record after repeated reset/allocation reuse and check exact retained descriptor bytes again.
  if(verify_pair(f,cb,count,single,0))return 1;
 }
 return 0;
}

#include "native_vb.inc"

int main(int argc, char **argv) {
    int query_mode=getenv("CHUNK_QUERY")!=NULL;
    const char *irdir = NULL; int a0 = 1, bench = 0; if (argc > 2 && !strcmp(argv[1], "-ir")) { irdir = argv[2]; a0 = 3; }
    if (argc > 2 && !strcmp(argv[1], "-bench")) { bench = atoi(argv[2]); a0 = 3; g_dyn = 1; }
    if (argc - a0 < 1 || argc - a0 > 3) { fprintf(stderr, "usage: gfxcomp [-ir dir] vs.spv [gs.spv] [fs.spv]\n"); return 2; }
    VkApplicationInfo ai = {VK_STRUCTURE_TYPE_APPLICATION_INFO, NULL, "gfxcomp", 1, "gfxcomp", 1, VK_API_VERSION_1_3};
    VkInstanceCreateInfo ici = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, NULL, 0, &ai};
    VkInstance inst; if (vkCreateInstance(&ici, NULL, &inst)) { fprintf(stderr, "no instance\n"); return 1; }
    uint32_t n = 4; VkPhysicalDevice pds[4]; vkEnumeratePhysicalDevices(inst, &n, pds); if (!n) { fprintf(stderr, "no device\n"); return 1; }
    VkPhysicalDeviceProperties pp; vkGetPhysicalDeviceProperties(pds[0], &pp); fprintf(stderr, "device: %s\n", pp.deviceName);
    VkPhysicalDevicePipelineExecutablePropertiesFeaturesKHR pe = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PIPELINE_EXECUTABLE_PROPERTIES_FEATURES_KHR, NULL, VK_TRUE};
    VkPhysicalDeviceFeatures2 f2 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2}; VkPhysicalDeviceVulkan11Features f11 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES}; VkPhysicalDeviceVulkan12Features f12 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES}; VkPhysicalDeviceVulkan13Features f13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
    f2.pNext = &f11; f11.pNext = &f12; f12.pNext = &f13; vkGetPhysicalDeviceFeatures2(pds[0], &f2); f13.pNext = &pe;
    float pr = 1; VkDeviceQueueCreateInfo qi = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, NULL, 0, 0, 1, &pr};
    const char *ext[] = {"VK_KHR_pipeline_executable_properties"};
    VkDeviceCreateInfo di = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, &f2, 0, 1, &qi, 0, NULL, 1, ext};
    VkDevice dev; VkResult r = vkCreateDevice(pds[0], &di, NULL, &dev); if (r) { fprintf(stderr, "no device: %d\n", r); return 1; }
    PFN_vkGetPipelineExecutablePropertiesKHR pProps = (PFN_vkGetPipelineExecutablePropertiesKHR)vkGetDeviceProcAddr(dev, "vkGetPipelineExecutablePropertiesKHR");
    PFN_vkGetPipelineExecutableStatisticsKHR pStats = (PFN_vkGetPipelineExecutableStatisticsKHR)vkGetDeviceProcAddr(dev, "vkGetPipelineExecutableStatisticsKHR");
    PFN_vkGetPipelineExecutableInternalRepresentationsKHR pIR = (PFN_vkGetPipelineExecutableInternalRepresentationsKHR)vkGetDeviceProcAddr(dev, "vkGetPipelineExecutableInternalRepresentationsKHR");
    ty = calloc(MAXID, sizeof *ty); dset = malloc(MAXID * 4); dbind = malloc(MAXID * 4); dblock = calloc(MAXID, 1); cval = calloc(MAXID, 4);
    VkPipelineShaderStageCreateInfo st[3]; char en[3][64]; int ns = 0, pc = 0, has_fs = 0, has_gs = 0; uint32_t inlocs = 0; char label[256] = "";
    for (int a = a0; a < argc; a++) { size_t nw; uint32_t *w = rd(argv[a], &nw); if (!w || nw < 5 || w[0] != 0x07230203) { printf("%s: not SPIR-V\n", argv[a]); return 1; }
        VkShaderStageFlagBits sg; if (!reflect(w, nw, ns, &sg, en[ns], &inlocs, &pc)) { printf("%s: not a vertex, geometry or fragment module\n", argv[a]); return 1; }
        VkShaderModuleCreateInfo mi = {VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, NULL, 0, nw * 4, w}; VkShaderModule mod; if (vkCreateShaderModule(dev, &mi, NULL, &mod)) { printf("%s: module refused\n", argv[a]); return 1; }
        st[ns] = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, NULL, 0, sg, mod, en[ns], NULL}; ns++;
        has_fs |= sg == VK_SHADER_STAGE_FRAGMENT_BIT; has_gs |= sg == VK_SHADER_STAGE_GEOMETRY_BIT;free(w);
        const char *base = strrchr(argv[a], 0x2f); base = base ? base + 1 : argv[a]; snprintf(label + strlen(label), sizeof label - strlen(label), "%s%s", *label ? "+" : "", base); }
    (void)has_gs;
    int shader_uses_table=NB[0]!=0;
    if(!NB[0]){B[0][0]=(VkDescriptorSetLayoutBinding){0,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_ALL_GRAPHICS,NULL};NB[0]=1;}
    VkDescriptorSetLayout sl[8]; for (int s = 0; s <= maxset; s++) { struct mapped_regs regs = {(VkStructureType)1000990001, NULL, 0, {0}, {0}}; for (int q = 0; q < NB[s]; q++) if (B[s][q].descriptorType == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC) { regs.binding[regs.n] = B[s][q].binding; regs.reg[regs.n] = regs.n; regs.n++; } VkDescriptorSetLayoutCreateInfo ci = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, &regs, 0, (uint32_t)NB[s], B[s]}; if (vkCreateDescriptorSetLayout(dev, &ci, NULL, &sl[s])) { printf("%s: set layout %d refused\n", label, s); return 1; } }
    VkPushConstantRange pcr = {VK_SHADER_STAGE_ALL_GRAPHICS, 0, 256};
    VkPipelineLayoutCreateInfo pli = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, NULL, 0, (uint32_t)(maxset + 1), sl, pc ? 1 : 0, &pcr}; VkPipelineLayout pl; if (vkCreatePipelineLayout(dev, &pli, NULL, &pl)) { printf("%s: pipeline layout refused\n", label); return 1; }
    VkVertexInputBindingDescription vb = {0, 16 * 32, VK_VERTEX_INPUT_RATE_VERTEX}; VkVertexInputAttributeDescription va[32]; uint32_t nva = 0;
    for (uint32_t l = 0; l < 32; l++) if (inlocs >> l & 1) va[nva++] = (VkVertexInputAttributeDescription){l, 0, VK_FORMAT_R32G32B32A32_SFLOAT, 16 * l};
    VkPipelineVertexInputStateCreateInfo vi = {VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO, NULL, 0, 1, &vb, nva, va};
    VkPipelineInputAssemblyStateCreateInfo ia = {VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO, NULL, 0, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST, VK_FALSE};
    VkPipelineViewportStateCreateInfo vp = {VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO, NULL, 0, 1, NULL, 1, NULL};
    VkPipelineRasterizationStateCreateInfo rs = {VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO, NULL, 0, VK_FALSE, has_fs ? VK_FALSE : VK_FALSE, VK_POLYGON_MODE_FILL, VK_CULL_MODE_NONE, VK_FRONT_FACE_COUNTER_CLOCKWISE, VK_FALSE, 0, 0, 0, 1.0f};
    VkPipelineMultisampleStateCreateInfo ms = {VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO, NULL, 0, VK_SAMPLE_COUNT_1_BIT};
    VkPipelineDepthStencilStateCreateInfo ds = {VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO, NULL, 0, VK_TRUE, VK_TRUE, VK_COMPARE_OP_LESS_OR_EQUAL};
    if(query_mode){ds.depthWriteEnable=VK_FALSE;ds.depthCompareOp=VK_COMPARE_OP_ALWAYS;}
    VkPipelineColorBlendAttachmentState cba[2] = {{VK_FALSE, 0, 0, 0, 0, 0, 0, 0xf}, {VK_FALSE, 0, 0, 0, 0, 0, 0, 0xf}};
    VkPipelineColorBlendStateCreateInfo cb = {VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO, NULL, 0, VK_FALSE, 0, has_fs ? 2u : 0u, cba};
    VkDynamicState dyn[] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR}; VkPipelineDynamicStateCreateInfo dy = {VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO, NULL, 0, 2, dyn};
    VkFormat cf[2] = {VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R8G8B8A8_UNORM};
    VkPipelineRenderingCreateInfo ri = {VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO, NULL, 0, has_fs ? 2u : 0u, cf, VK_FORMAT_D32_SFLOAT, VK_FORMAT_UNDEFINED};
    VkGraphicsPipelineCreateInfo gi = {VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, &ri, VK_PIPELINE_CREATE_CAPTURE_STATISTICS_BIT_KHR | (irdir ? VK_PIPELINE_CREATE_CAPTURE_INTERNAL_REPRESENTATIONS_BIT_KHR : 0),
        (uint32_t)ns, st, &vi, &ia, NULL, &vp, &rs, &ms, &ds, &cb, &dy, pl, VK_NULL_HANDLE, 0, VK_NULL_HANDLE, 0};
    VkPipeline p; r = vkCreateGraphicsPipelines(dev, VK_NULL_HANDLE, 1, &gi, NULL, &p);
    if (r) { printf("%s: pipeline refused (%d)\n", label, r); return 1; }
    VkPipeline p2; rs.cullMode=VK_CULL_MODE_BACK_BIT; if(vkCreateGraphicsPipelines(dev,VK_NULL_HANDLE,1,&gi,NULL,&p2))return 10; rs.cullMode=VK_CULL_MODE_NONE;
    VkBufferCreateInfo bci = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, NULL, 0, 8u << 20,
        VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_VERTEX_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT};
    VkBuffer buf; if(vkCreateBuffer(dev,&bci,NULL,&buf))return 2;
    VkMemoryRequirements mr; vkGetBufferMemoryRequirements(dev,buf,&mr);
    VkMemoryAllocateFlagsInfo flags={VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO,NULL,VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT,0};
    VkMemoryAllocateInfo mai={VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,&flags,mr.size,0};VkDeviceMemory mem;
    if(vkAllocateMemory(dev,&mai,NULL,&mem)||vkBindBufferMemory(dev,buf,mem,0))return 2;
    VkBufferDeviceAddressInfo bai={VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO,NULL,buf};uint64_t address=vkGetBufferDeviceAddress(dev,&bai);
    VkImage images[3];VkDeviceMemory image_mem[3];VkImageView iv[3];VkFormat fm[3]={cf[0],cf[1],VK_FORMAT_D32_SFLOAT};
    for(int i=0;i<3;i++){
        VkImageCreateInfo ic={VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,NULL,0,VK_IMAGE_TYPE_2D,fm[i],{32,32,1},1,1,VK_SAMPLE_COUNT_1_BIT,VK_IMAGE_TILING_OPTIMAL,i==2?VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT:VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT};
        VkImage im;if(vkCreateImage(dev,&ic,NULL,&im))return 2;vkGetImageMemoryRequirements(dev,im,&mr);mai.pNext=NULL;mai.allocationSize=mr.size;VkDeviceMemory m2;
        if(vkAllocateMemory(dev,&mai,NULL,&m2)||vkBindImageMemory(dev,im,m2,0))return 2;images[i]=im;image_mem[i]=m2;
        VkImageViewCreateInfo vc={VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,NULL,0,im,VK_IMAGE_VIEW_TYPE_2D,fm[i],{0},{i==2?VK_IMAGE_ASPECT_DEPTH_BIT:VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
        if(vkCreateImageView(dev,&vc,NULL,&iv[i]))return 2;
    }
    VkDescriptorPoolSize psz[]={{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC,32},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC,32},{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,8}};
    VkDescriptorPoolCreateInfo dpi={VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,NULL,0,8,3,psz};VkDescriptorPool dp;if(vkCreateDescriptorPool(dev,&dpi,NULL,&dp))return 2;
    VkDescriptorSet sets[2][3];
    for(int version=0;version<2;version++)for(int st=0;st<=2;st++){
        VkDescriptorSetAllocateInfo ai2={VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,NULL,dp,1,&sl[st]};if(vkAllocateDescriptorSets(dev,&ai2,&sets[version][st]))return 2;
        for(int q=0;q<NB[st];q++){
            VkDescriptorBufferInfo db={buf,(VkDeviceSize)(version*1048576),4096};
            VkWriteDescriptorSet wd={VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,NULL,sets[version][st],B[st][q].binding,0,1,B[st][q].descriptorType,NULL,&db,NULL};vkUpdateDescriptorSets(dev,1,&wd,0,NULL);
        }
    }
    VkCommandPoolCreateInfo cpi={VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,NULL,VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,0};VkCommandPool cp;if(vkCreateCommandPool(dev,&cpi,NULL,&cp))return 2;
    VkCommandBufferAllocateInfo cai={VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,NULL,cp,VK_COMMAND_BUFFER_LEVEL_PRIMARY,2};VkCommandBuffer commands[2];if(vkAllocateCommandBuffers(dev,&cai,commands))return 2;

    fixture f={.dev=dev,.p=p,.p2=p2,.pl=pl,.buf=buf};memcpy(f.iv,iv,sizeof iv);memcpy(f.sets,sets,sizeof sets);
    if(vkCreatePipelineLayout(dev,&pli,NULL,&f.alt))return 2;
    void *so=dlopen(getenv("TU_SO"),RTLD_NOW);
    f.xubo=(void(*)(VkCommandBuffer,uint32_t,uint32_t,const void*))dlsym(so,"tu_x_dyn_ubos");
    f.xdraw=(void(*)(VkCommandBuffer,const void*))dlsym(so,"tu_x_draw");
    f.bind_offsets=(bind_offsets_fn)dlsym(so,"tu_x_bind_offsets");
    f.bind_vb=(PFN_vkCmdBindVertexBuffers)vkGetDeviceProcAddr(dev,"vkCmdBindVertexBuffers");
    f.bind=(PFN_vkCmdBindDescriptorSets)vkGetDeviceProcAddr(dev,"vkCmdBindDescriptorSets");
    if(!f.xubo||!f.xdraw||!f.bind_offsets||!f.bind||!f.bind_vb){fprintf(stderr,"required offset API missing\n");return 3;}
    int bad=getenv("STORAGE_BAD_ORDER")!=NULL,failed=0;
    make_trace(&f,address,DRAW_COUNT,0,1);failed=verify_pair(&f,commands,DRAW_COUNT,0,bad);
    if(!bad&&!failed){make_trace(&f,address,DRAW_COUNT,1,1);failed=verify_pair(&f,commands,DRAW_COUNT,1,0);}
    if(!bad&&!failed&&getenv("STORAGE_PERF"))failed=benchmark(&f,commands,address);
    if(!bad&&!failed)failed=vertex_binding_suite(&f,commands,address,getenv("VB_PERF")!=NULL);
    // No queue submit: full CPU recording and retained-memory semantics only.
    vkDestroyCommandPool(dev,cp,NULL);vkDestroyDescriptorPool(dev,dp,NULL);
    vkDestroyPipeline(dev,p,NULL);vkDestroyPipeline(dev,p2,NULL);vkDestroyPipelineLayout(dev,pl,NULL);vkDestroyPipelineLayout(dev,f.alt,NULL);
    for(int s=0;s<=maxset;s++)vkDestroyDescriptorSetLayout(dev,sl[s],NULL);
    for(int s=0;s<ns;s++)vkDestroyShaderModule(dev,st[s].module,NULL);
    for(int i=0;i<3;i++){vkDestroyImageView(dev,iv[i],NULL);vkDestroyImage(dev,images[i],NULL);vkFreeMemory(dev,image_mem[i],NULL);}
    vkDestroyBuffer(dev,buf,NULL);vkFreeMemory(dev,mem,NULL);
    free(ty);free(dset);free(dbind);free(dblock);free(cval);
    vkDestroyDevice(dev,NULL);vkDestroyInstance(inst,NULL);dlclose(so);
    return failed;
}
