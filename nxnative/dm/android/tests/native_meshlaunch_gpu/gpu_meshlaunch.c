// Standalone same-driver GPU validation for production meshlaunch.comp.
// No Vulkan loader fallback: Android HAL HMI supplies all dispatch.
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <hardware/hwvulkan.h>
#include <dlfcn.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "gpu-v2-shaders.h"
#define REQUIRE(x) do { if(!(x)){fprintf(stderr,"FAIL %s:%d: %s\n",__FILE__,__LINE__,#x);exit(1);} }while(0)
#define VK(x) do { VkResult r_=(x); if(r_!=VK_SUCCESS){fprintf(stderr,"VULKAN %s=%d at %d\n",#x,r_,__LINE__);exit(1);} }while(0)
#define DEV_FUNCS(X) \
 X(DestroyDevice) X(GetDeviceQueue) X(CreateBuffer) X(DestroyBuffer) X(GetBufferMemoryRequirements) \
 X(AllocateMemory) X(FreeMemory) X(BindBufferMemory) X(MapMemory) X(UnmapMemory) \
 X(FlushMappedMemoryRanges) X(InvalidateMappedMemoryRanges) X(CreateDescriptorSetLayout) \
 X(DestroyDescriptorSetLayout) X(CreatePipelineLayout) X(DestroyPipelineLayout) X(CreateShaderModule) \
 X(DestroyShaderModule) X(CreateComputePipelines) X(DestroyPipeline) X(CreateDescriptorPool) \
 X(DestroyDescriptorPool) X(AllocateDescriptorSets) X(UpdateDescriptorSets) X(CreateCommandPool) \
 X(DestroyCommandPool) X(ResetCommandPool) X(AllocateCommandBuffers) X(BeginCommandBuffer) X(EndCommandBuffer) \
 X(CmdPipelineBarrier) X(CmdBindPipeline) X(CmdBindDescriptorSets) X(CmdPushConstants) X(CmdDispatch) \
 X(CmdResetQueryPool) X(CmdWriteTimestamp) X(CreateQueryPool) X(DestroyQueryPool) X(GetQueryPoolResults) \
 X(CreateFence) X(DestroyFence) X(ResetFences) X(WaitForFences) X(QueueSubmit) X(DeviceWaitIdle)
#define DECL(n) static PFN_vk##n p##n;
DEV_FUNCS(DECL)
#undef DECL
static VkInstance instance; static VkDevice device; static VkPhysicalDevice physical;
static VkQueue queue; static VkCommandPool commands; static VkCommandBuffer cb;
static VkQueryPool queries; static VkFence fence; static VkPipeline pipelines[3];
static struct { VkPipeline launch,launch_small; } g_mesh_k;
#include "gpu-v2-selector.inc"
static VkDescriptorSetLayout dsl; static VkPipelineLayout layout; static VkDescriptorPool descriptors;
static VkDescriptorSet set; static VkPhysicalDeviceMemoryProperties memory;
static uint32_t queue_family, timestamp_bits; static double timestamp_period;
enum { PAY=64, CAP=2048, MAX_TASKS=257, OUT_WORDS=16+2*CAP };
struct buffer {VkBuffer b;VkDeviceMemory mem;VkDeviceSize size;void *map;int coherent;};
static struct buffer buffers[3];
struct scenario {uint32_t tasks, pattern, packed, cap;};
static uint32_t count_for(uint32_t t,uint32_t pattern) {
 static const uint32_t fixed[]={0,1,32,64,256,1024,2049};
 if(pattern<7)return fixed[pattern];
 static const uint32_t mixed[]={0,3,1025,1,32,0,64,256};
 return mixed[t%8];
}
static uint32_t sentinel(size_t i){return UINT32_C(0x9e3779b9)*(uint32_t)(i+1)^UINT32_C(0xda7a5100);}
static void expected(struct scenario s,uint32_t out[OUT_WORDS]) {
 for(size_t i=0;i<OUT_WORDS;i++)out[i]=sentinel(i);
 uint32_t total=0;
 for(uint32_t t=0;t<s.tasks;t++){
  uint32_t n=count_for(t,s.pattern);if(n>1024)n=1024;
  for(uint32_t k=0;k<n;k++){
   if(total<s.cap){out[16+2*total]=t;out[17+2*total]=k;}
   total++;
  }
 }
 uint32_t kept=total<s.cap?total:s.cap;
 out[0]=s.packed?(kept+1)/2:kept;out[1]=out[2]=1;out[3]=kept;
 out[4]=kept*378;out[5]=1;out[6]=out[7]=out[8]=0;out[9]=total>s.cap?total:0;
}
static uint64_t hash_words(const uint32_t *p,size_t n) {
 uint64_t h=UINT64_C(1469598103934665603);
 for(size_t i=0;i<n;i++){h^=p[i];h*=UINT64_C(1099511628211);}return h;
}
static void oracle_self_test(void){
 uint32_t a[OUT_WORDS];
 expected((struct scenario){3,1,1,2},a);
 REQUIRE(a[0]==1&&a[3]==2&&a[4]==756&&a[9]==3);
 REQUIRE(a[16]==0&&a[17]==0&&a[18]==1&&a[19]==0&&a[20]==sentinel(20));
 for(uint32_t i=10;i<16;i++)REQUIRE(a[i]==sentinel(i));
 expected((struct scenario){2,6,0,2048},a);
 REQUIRE(a[3]==2048&&a[9]==0&&a[16+2*1024]==1&&a[OUT_WORDS-1]==1023);
 expected((struct scenario){0,7,0,0},a);
 REQUIRE(a[0]==0&&a[1]==1&&a[9]==0&&a[16]==sentinel(16));
 g_mesh_k.launch=(VkPipeline)(uintptr_t)1;g_mesh_k.launch_small=(VkPipeline)(uintptr_t)2;
 for(uint32_t t=0;t<=257;t++){
  REQUIRE(mesh_launch_pipeline(0,t)==(t<=4?g_mesh_k.launch_small:g_mesh_k.launch));
  REQUIRE(mesh_launch_pipeline(UINT64_C(0x1000),t)==g_mesh_k.launch);
 }
 g_mesh_k.launch_small=VK_NULL_HANDLE;
 for(uint32_t t=0;t<=5;t++)REQUIRE(mesh_launch_pipeline(0,t)==g_mesh_k.launch);
 g_mesh_k.launch=VK_NULL_HANDLE;
 puts("ORACLE_AND_ACTUAL_SELECTOR_SELF_TEST PASS");
}
static void allocate_buffer(struct buffer *b,VkDeviceSize size){
 b->size=size;
 VkBufferCreateInfo ci={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=size,
  .usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
 VK(pCreateBuffer(device,&ci,NULL,&b->b));
 VkMemoryRequirements mr;pGetBufferMemoryRequirements(device,b->b,&mr);
 uint32_t type=UINT32_MAX;
 for(uint32_t pass=0;pass<2&&type==UINT32_MAX;pass++)
  for(uint32_t i=0;i<memory.memoryTypeCount;i++){
   VkMemoryPropertyFlags f=memory.memoryTypes[i].propertyFlags;
   if((mr.memoryTypeBits&(1u<<i))&&(f&VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT)&&
      (pass||((f&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)!=0))){type=i;break;}
  }
 REQUIRE(type!=UINT32_MAX);b->coherent=(memory.memoryTypes[type].propertyFlags&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)!=0;
 VkMemoryAllocateInfo ai={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=mr.size,.memoryTypeIndex=type};
 VK(pAllocateMemory(device,&ai,NULL,&b->mem));VK(pBindBufferMemory(device,b->b,b->mem,0));
 VK(pMapMemory(device,b->mem,0,VK_WHOLE_SIZE,0,&b->map));
}
static void flush(struct buffer *b,int invalidate){
 if(b->coherent)return;
 VkMappedMemoryRange r={.sType=VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE,.memory=b->mem,.offset=0,.size=VK_WHOLE_SIZE};
 if(invalidate)VK(pInvalidateMappedMemoryRanges(device,1,&r));else VK(pFlushMappedMemoryRanges(device,1,&r));
}
static void mesh_bar(void){
 // Exact production narrow mesh_bar access/stage masks (DM_VK_MESH_BAR=1).
 VkMemoryBarrier b={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,
  .srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_TRANSFER_WRITE_BIT,
  .dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_INDIRECT_COMMAND_READ_BIT|
   VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT|VK_ACCESS_INDEX_READ_BIT|VK_ACCESS_UNIFORM_READ_BIT};
 pCmdPipelineBarrier(cb,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT|VK_PIPELINE_STAGE_TRANSFER_BIT,
  VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT|VK_PIPELINE_STAGE_VERTEX_INPUT_BIT|
  VK_PIPELINE_STAGE_VERTEX_SHADER_BIT|VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,0,1,&b,0,NULL,0,NULL);
}
static uint64_t checks, combined_hash;
static double run(struct scenario s,int arm,uint32_t repeats,int validate){
 uint32_t *ctl=buffers[0].map,*task=buffers[1].map,*out=buffers[2].map;
 for(uint32_t i=0;i<16;i++)ctl[i]=sentinel(i+7);ctl[1]=s.tasks;
 for(uint32_t i=0;i<MAX_TASKS*PAY;i++)task[i]=sentinel(i+43);
 for(uint32_t t=0;t<s.tasks;t++)task[t*PAY+1]=count_for(t,s.pattern);
 for(uint32_t i=0;i<OUT_WORDS;i++)out[i]=sentinel(i);
 for(int i=0;i<3;i++)flush(&buffers[i],0);
 VK(pResetCommandPool(device,commands,0));
 VkCommandBufferBeginInfo bi={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
  .flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
 VK(pBeginCommandBuffer(cb,&bi));pCmdResetQueryPool(cb,queries,0,2);
 VkMemoryBarrier start={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,.srcAccessMask=VK_ACCESS_HOST_WRITE_BIT,
  .dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT};
 pCmdPipelineBarrier(cb,VK_PIPELINE_STAGE_HOST_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,1,&start,0,NULL,0,NULL);
 uint32_t push[8]={PAY,s.cap,378,s.packed,0,0,0,0};
 pCmdWriteTimestamp(cb,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,queries,0);
 for(uint32_t i=0;i<repeats;i++){
  // arm2 is correctness-only forced general. Arm1 matches a known direct
  // task-count bound; unknown/indirect inputs must use general in production.
  VkPipeline pipeline=arm==0?pipelines[0]:mesh_launch_pipeline(arm==2?UINT64_C(0x1000):0,s.tasks);
  pCmdBindPipeline(cb,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline);
  pCmdBindDescriptorSets(cb,VK_PIPELINE_BIND_POINT_COMPUTE,layout,0,1,&set,0,NULL);
  pCmdPushConstants(cb,layout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(push),push);
  pCmdDispatch(cb,1,1,1);mesh_bar();
 }
 pCmdWriteTimestamp(cb,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,queries,1);
 VkMemoryBarrier end={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT,
  .dstAccessMask=VK_ACCESS_HOST_READ_BIT};
 pCmdPipelineBarrier(cb,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&end,0,NULL,0,NULL);
 VK(pEndCommandBuffer(cb));VK(pResetFences(device,1,&fence));
 VkSubmitInfo si={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&cb};
 VK(pQueueSubmit(queue,1,&si,fence));
 VK(pWaitForFences(device,1,&fence,VK_TRUE,UINT64_C(30000000000)));
 uint64_t ts[2];VK(pGetQueryPoolResults(device,queries,0,2,sizeof(ts),ts,sizeof(uint64_t),
  VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT));
 uint64_t mask=timestamp_bits==64?UINT64_MAX:(UINT64_C(1)<<timestamp_bits)-1;
 uint64_t ticks=(ts[1]-ts[0])&mask;REQUIRE(ticks>0);
 flush(&buffers[2],1);
 if(validate){
  uint32_t want[OUT_WORDS];expected(s,want);
  for(uint32_t i=0;i<OUT_WORDS;i++){
   if(out[i]!=want[i]){
    fprintf(stderr,"OUTPUT_FAIL arm=%d T=%u pattern=%u packed=%u cap=%u word=%u got=%08x want=%08x\n",
     arm,s.tasks,s.pattern,s.packed,s.cap,i,out[i],want[i]);exit(1);
   }checks++;
  }
  combined_hash^=hash_words(out,OUT_WORDS)+UINT64_C(0x9e3779b97f4a7c15)+(combined_hash<<6)+(combined_hash>>2);
 }
 return (double)ticks*timestamp_period/repeats;
}
static int cmp_double(const void*a,const void*b){double x=*(const double*)a,y=*(const double*)b;return (x>y)-(x<y);}
static double median(double *a,uint32_t n){qsort(a,n,sizeof(*a),cmp_double);return (a[(n-1)/2]+a[n/2])*.5;}
static void bench_case(struct scenario s,uint32_t batch,uint32_t cycles){
 // Warm both pipelines/workload before alternating measured arms.
 for(int k=0;k<2;k++){run(s,0,batch,1);run(s,1,batch,1);}
 double samples[2][32];uint32_t n[2]={0,0};
 for(uint32_t cycle=0;cycle<cycles;cycle++){
  const int abba[4]={0,1,1,0},baab[4]={1,0,0,1};const int *order=cycle%2?baab:abba;
  for(int k=0;k<4;k++){
   int arm=order[k];double ns=run(s,arm,batch,1);samples[arm][n[arm]++]=ns;
   printf("SAMPLE T=%u pattern=%u packed=%u cap=%u cycle=%u order=%d arm=%c batch=%u gpu_ns=%.3f\n",
    s.tasks,s.pattern,s.packed,s.cap,cycle,k,arm?'B':'A',batch,ns);
  }
 }
 double lo[2]={1e30,1e30},hi[2]={0,0};
 for(int a=0;a<2;a++)for(uint32_t i=0;i<n[a];i++){if(samples[a][i]<lo[a])lo[a]=samples[a][i];if(samples[a][i]>hi[a])hi[a]=samples[a][i];}
 double a=median(samples[0],n[0]),b=median(samples[1],n[1]);
 printf("RESULT T=%u pattern=%u packed=%u cap=%u A_ns=%.3f B_ns=%.3f delta_pct=%.3f A_range=%.3f:%.3f B_range=%.3f:%.3f n_each=%u\n",
  s.tasks,s.pattern,s.packed,s.cap,a,b,100*(b/a-1),lo[0],hi[0],lo[1],hi[1],n[0]);fflush(stdout);
}
int main(int argc,char**argv){
 setvbuf(stdout,NULL,_IOLBF,0);oracle_self_test();
 if(argc==2&&!strcmp(argv[1],"--self-test"))return 0;
 if(argc<2){fprintf(stderr,"usage: %s exact-driver.so [--batch N] [--cycles N] [--correctness-only]\n",argv[0]);return 2;}
 uint32_t batch=128,cycles=2;int only=0;
 for(int i=2;i<argc;i++){
  if(!strcmp(argv[i],"--batch")&&i+1<argc)batch=(uint32_t)strtoul(argv[++i],NULL,10);
  else if(!strcmp(argv[i],"--cycles")&&i+1<argc)cycles=(uint32_t)strtoul(argv[++i],NULL,10);
  else if(!strcmp(argv[i],"--correctness-only"))only=1;
  else {fprintf(stderr,"unknown argument %s\n",argv[i]);return 2;}
 }REQUIRE(batch>0&&batch<=4096&&cycles>0&&cycles<=16);
 puts("SPECIALIZATION constant_id=0 uint32 general=0 small=1 selected_small=direct_known_T_le_4 small_has_no_general_fallback=1");
 puts("PROVENANCE baseline_glsl=" GPU_BASELINE_SHA " candidate_glsl=" GPU_CANDIDATE_SHA);
 puts("PROVENANCE driver_expected=" GPU_DRIVER_SHA " helper_barrier=" GPU_BARRIER_SHA);
 printf("CONFIG pay=%d cap=%d idx_per_wg=378 push_bytes=32 batch=%u cycles=%u metric=GPU_dispatch_plus_production_narrow_barrier_ns no_frame_projection=1\n",PAY,CAP,batch,cycles);
 void *lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
 if(!lib){fprintf(stderr,"dlopen %s: %s\n",argv[1],dlerror());return 1;}
 hwvulkan_module_t *module=dlsym(lib,"HMI");REQUIRE(module&&module->common.methods);
 hw_device_t *base=NULL;REQUIRE(module->common.methods->open(&module->common,HWVULKAN_DEVICE_0,&base)==0);
 hwvulkan_device_t *hal=(hwvulkan_device_t*)base;REQUIRE(hal&&hal->GetInstanceProcAddr);
 PFN_vkGetInstanceProcAddr gipa=hal->GetInstanceProcAddr;
 VkApplicationInfo app={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.pApplicationName="meshlaunch-gpu-regression",.apiVersion=VK_API_VERSION_1_2};
 VkInstanceCreateInfo ici={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&app};
 VK(hal->CreateInstance(&ici,NULL,&instance));
#define IFN(n) PFN_vk##n p##n=(PFN_vk##n)gipa(instance,"vk"#n);REQUIRE(p##n)
 IFN(EnumeratePhysicalDevices);IFN(GetPhysicalDeviceProperties2);IFN(GetPhysicalDeviceQueueFamilyProperties);
 IFN(GetPhysicalDeviceMemoryProperties);IFN(CreateDevice);IFN(GetDeviceProcAddr);IFN(DestroyInstance);
 uint32_t np=0;VK(pEnumeratePhysicalDevices(instance,&np,NULL));REQUIRE(np==1);
 VK(pEnumeratePhysicalDevices(instance,&np,&physical));
 VkPhysicalDeviceDriverProperties dp={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
 VkPhysicalDeviceProperties2 pp={.sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,.pNext=&dp};
 pGetPhysicalDeviceProperties2(physical,&pp);
 printf("DEVICE name=%s vendor=%04x device=%04x driverID=%u driverName=%s driverInfo=%s\n",pp.properties.deviceName,pp.properties.vendorID,pp.properties.deviceID,dp.driverID,dp.driverName,dp.driverInfo);
 REQUIRE(pp.properties.vendorID==0x5143&&dp.driverID==VK_DRIVER_ID_MESA_TURNIP);
 uint32_t nq=0;pGetPhysicalDeviceQueueFamilyProperties(physical,&nq,NULL);
 VkQueueFamilyProperties *qp=calloc(nq,sizeof(*qp));REQUIRE(qp);pGetPhysicalDeviceQueueFamilyProperties(physical,&nq,qp);
 queue_family=UINT32_MAX;
 for(uint32_t i=0;i<nq;i++)if((qp[i].queueFlags&(VK_QUEUE_GRAPHICS_BIT|VK_QUEUE_COMPUTE_BIT))==(VK_QUEUE_GRAPHICS_BIT|VK_QUEUE_COMPUTE_BIT)&&qp[i].timestampValidBits){queue_family=i;timestamp_bits=qp[i].timestampValidBits;break;}
 free(qp);REQUIRE(queue_family!=UINT32_MAX&&timestamp_bits<=64);
 timestamp_period=pp.properties.limits.timestampPeriod;REQUIRE(timestamp_period>0);
 REQUIRE(pp.properties.limits.maxComputeWorkGroupInvocations>=256&&pp.properties.limits.maxComputeWorkGroupSize[0]>=256);
 printf("TIMER period_ns=%.9f valid_bits=%u family=%u\n",timestamp_period,timestamp_bits,queue_family);
 float priority=1;VkDeviceQueueCreateInfo qi={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=queue_family,.queueCount=1,.pQueuePriorities=&priority};
 VkDeviceCreateInfo di={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&qi};
 VK(pCreateDevice(physical,&di,NULL,&device));
#define LOAD(n) p##n=(PFN_vk##n)pGetDeviceProcAddr(device,"vk"#n);REQUIRE(p##n);
 DEV_FUNCS(LOAD)
#undef LOAD
 pGetDeviceQueue(device,queue_family,0,&queue);pGetPhysicalDeviceMemoryProperties(physical,&memory);
 allocate_buffer(&buffers[0],16*4);allocate_buffer(&buffers[1],MAX_TASKS*PAY*4);allocate_buffer(&buffers[2],OUT_WORDS*4);
 VkDescriptorSetLayoutBinding lb[3];memset(lb,0,sizeof(lb));
 for(uint32_t i=0;i<3;i++)lb[i]=(VkDescriptorSetLayoutBinding){i,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,NULL};
 VkDescriptorSetLayoutCreateInfo li={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=3,.pBindings=lb};VK(pCreateDescriptorSetLayout(device,&li,NULL,&dsl));
 VkPushConstantRange push={VK_SHADER_STAGE_COMPUTE_BIT,0,32};
 VkPipelineLayoutCreateInfo pli={.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,.setLayoutCount=1,.pSetLayouts=&dsl,.pushConstantRangeCount=1,.pPushConstantRanges=&push};
 VK(pCreatePipelineLayout(device,&pli,NULL,&layout));
 const uint32_t *code[3]={gpu_baseline_spv,gpu_candidate_spv,gpu_candidate_spv};size_t sizes[3]={sizeof(gpu_baseline_spv),sizeof(gpu_candidate_spv),sizeof(gpu_candidate_spv)};
 for(int i=0;i<3;i++){
  VkShaderModuleCreateInfo mi={.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,.codeSize=sizes[i],.pCode=code[i]};
  VkShaderModule sm;VK(pCreateShaderModule(device,&mi,NULL,&sm));
  VkComputePipelineCreateInfo pi={.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,.stage={.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_COMPUTE_BIT,.module=sm,.pName="main"},.layout=layout};
  uint32_t small=i==2?1:0;
  VkSpecializationMapEntry entry={.constantID=0,.offset=0,.size=sizeof(small)};
  VkSpecializationInfo spec={.mapEntryCount=1,.pMapEntries=&entry,.dataSize=sizeof(small),.pData=&small};
  if(i)pi.stage.pSpecializationInfo=&spec;
  VK(pCreateComputePipelines(device,VK_NULL_HANDLE,1,&pi,NULL,&pipelines[i]));pDestroyShaderModule(device,sm,NULL);
 }
 g_mesh_k.launch=pipelines[1];g_mesh_k.launch_small=pipelines[2];
 VkDescriptorPoolSize ps={VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,3};
 VkDescriptorPoolCreateInfo dpi={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,.maxSets=1,.poolSizeCount=1,.pPoolSizes=&ps};VK(pCreateDescriptorPool(device,&dpi,NULL,&descriptors));
 VkDescriptorSetAllocateInfo dai={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,.descriptorPool=descriptors,.descriptorSetCount=1,.pSetLayouts=&dsl};VK(pAllocateDescriptorSets(device,&dai,&set));
 VkDescriptorBufferInfo db[3];VkWriteDescriptorSet dw[3];
 for(uint32_t i=0;i<3;i++){db[i]=(VkDescriptorBufferInfo){buffers[i].b,0,buffers[i].size};dw[i]=(VkWriteDescriptorSet){.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=set,.dstBinding=i,.descriptorCount=1,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.pBufferInfo=&db[i]};}pUpdateDescriptorSets(device,3,dw,0,NULL);
 VkCommandPoolCreateInfo cpi={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.queueFamilyIndex=queue_family};VK(pCreateCommandPool(device,&cpi,NULL,&commands));
 VkCommandBufferAllocateInfo cai={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=commands,.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};VK(pAllocateCommandBuffers(device,&cai,&cb));
 VkQueryPoolCreateInfo qpi={.sType=VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO,.queryType=VK_QUERY_TYPE_TIMESTAMP,.queryCount=2};VK(pCreateQueryPool(device,&qpi,NULL,&queries));
 VkFenceCreateInfo fi={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};VK(pCreateFence(device,&fi,NULL,&fence));
 uint32_t scenarios=0,small_scenarios=0;
 const uint32_t tasks[]={0,1,2,3,4,5,32,257};
 for(size_t ti=0;ti<sizeof(tasks)/sizeof(tasks[0]);ti++)for(uint32_t pattern=0;pattern<8;pattern++)for(uint32_t packed=0;packed<2;packed++){
  struct scenario s={tasks[ti],pattern,packed,CAP};
  run(s,0,1,1);uint32_t before[OUT_WORDS];memcpy(before,buffers[2].map,sizeof(before));
  run(s,2,1,1);REQUIRE(!memcmp(before,buffers[2].map,sizeof(before)));
  if(s.tasks<=4){run(s,1,1,1);REQUIRE(!memcmp(before,buffers[2].map,sizeof(before)));small_scenarios++;}
  scenarios++;
 }
 const uint32_t caps[]={0,1,3,255,257,1023};
 for(size_t i=0;i<sizeof(caps)/sizeof(caps[0]);i++)for(uint32_t packed=0;packed<2;packed++){
  struct scenario s={4,7,packed,caps[i]};
  run(s,0,1,1);uint32_t before[OUT_WORDS];memcpy(before,buffers[2].map,sizeof(before));
  run(s,2,1,1);REQUIRE(!memcmp(before,buffers[2].map,sizeof(before)));
  run(s,1,1,1);REQUIRE(!memcmp(before,buffers[2].map,sizeof(before)));small_scenarios++;scenarios++;
 }
 printf("CORRECTNESS PASS baseline_and_general_scenarios=%u small_scenarios=%u output_words_checked=%" PRIu64 " checksum=%016" PRIx64 "\n",scenarios,small_scenarios,checks,combined_hash);
 if(!only){
  for(uint32_t t=1;t<=4;t++)for(uint32_t pattern=2;pattern<=5;pattern++)bench_case((struct scenario){t,pattern,0,CAP},batch,cycles);
  for(uint32_t t=5;t<=257;t=(t==5?32:258))bench_case((struct scenario){t,2,0,CAP},batch,cycles);
  bench_case((struct scenario){257,7,1,CAP},batch,cycles);
 }
 printf("COMPLETE PASS output_words_checked=%" PRIu64 " checksum=%016" PRIx64 " no_frame_gain_claim=1\n",checks,combined_hash);
 VK(pDeviceWaitIdle(device));pDestroyFence(device,fence,NULL);pDestroyQueryPool(device,queries,NULL);
 pDestroyCommandPool(device,commands,NULL);pDestroyDescriptorPool(device,descriptors,NULL);
 for(int i=0;i<3;i++)pDestroyPipeline(device,pipelines[i],NULL);pDestroyPipelineLayout(device,layout,NULL);pDestroyDescriptorSetLayout(device,dsl,NULL);
 for(int i=0;i<3;i++){pUnmapMemory(device,buffers[i].mem);pDestroyBuffer(device,buffers[i].b,NULL);pFreeMemory(device,buffers[i].mem,NULL);}
 pDestroyDevice(device,NULL);pDestroyInstance(instance,NULL);base->close(base);dlclose(lib);return 0;
}

