// Offline native chunk regression. Run with run.py and a host Turnip/no-op DRM build.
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
extern void chunk_track_capture(VkCommandBuffer);
extern int chunk_check(VkCommandBuffer, VkPipeline, VkDescriptorSet, unsigned, unsigned, const char *);
static int checks_failed;
extern int chunk_check_queries(VkCommandBuffer, VkPipeline, VkQueryPool, const unsigned *, unsigned, const char *);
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
                if (sc == 12 || (sc == 2 && dblock[t] == 2)) dt = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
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
int main(int argc, char **argv) {
    int query_mode=getenv("CHUNK_QUERY")!=NULL;
    const char *irdir = NULL; int a0 = 1, bench = 0; if (argc > 2 && !strcmp(argv[1], "-ir")) { irdir = argv[2]; a0 = 3; }
    if (argc > 2 && !strcmp(argv[1], "-bench")) { bench = atoi(argv[2]); a0 = 3; g_dyn = 0; }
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
        has_fs |= sg == VK_SHADER_STAGE_FRAGMENT_BIT; has_gs |= sg == VK_SHADER_STAGE_GEOMETRY_BIT;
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
    uint32_t ne = 0; pProps(dev, &(VkPipelineInfoKHR){VK_STRUCTURE_TYPE_PIPELINE_INFO_KHR, NULL, p}, &ne, NULL); VkPipelineExecutablePropertiesKHR *ep = calloc(ne, sizeof *ep); for (uint32_t e = 0; e < ne; e++) ep[e].sType = VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_PROPERTIES_KHR;
    pProps(dev, &(VkPipelineInfoKHR){VK_STRUCTURE_TYPE_PIPELINE_INFO_KHR, NULL, p}, &ne, ep);
    for (uint32_t e = 0; e < ne; e++) { VkPipelineExecutableInfoKHR ei = {VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_INFO_KHR, NULL, p, e};
        uint32_t nst = 0; pStats(dev, &ei, &nst, NULL); VkPipelineExecutableStatisticKHR *sv = calloc(nst, sizeof *sv); for (uint32_t k = 0; k < nst; k++) sv[k].sType = VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_STATISTIC_KHR;
        pStats(dev, &ei, &nst, sv); printf("%s\t%s", label, ep[e].name); for (uint32_t k = 0; k < nst; k++) printf("\t%s=%llu", sv[k].name, (unsigned long long)sv[k].value.u64); printf("\n"); free(sv);
        if (irdir) { uint32_t ni = 0; pIR(dev, &ei, &ni, NULL); VkPipelineExecutableInternalRepresentationKHR *ir = calloc(ni, sizeof *ir); for (uint32_t k = 0; k < ni; k++) ir[k].sType = VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_INTERNAL_REPRESENTATION_KHR;
            pIR(dev, &ei, &ni, ir); for (uint32_t k = 0; k < ni; k++) ir[k].pData = malloc(ir[k].dataSize); pIR(dev, &ei, &ni, ir);
            for (uint32_t k = 0; k < ni; k++) { char path[1024]; snprintf(path, sizeof path, "%s/%s.%u.%u.txt", irdir, label, e, k); FILE *f = fopen(path, "w"); if (f) { fprintf(f, "# %s: %s\n", ep[e].name, ir[k].name); fwrite(ir[k].pData, 1, ir[k].dataSize ? ir[k].dataSize - 1 : 0, f); fclose(f); } } } }
    if (bench > 0) {
        uint64_t (*dwords)(VkCommandBuffer) = NULL;
        { void *so=dlopen(getenv("TU_SO"),RTLD_NOW);if(so)dwords=dlsym(so,"tu_x_cmd_dwords");if(!dwords)return 2; }
        VkPhysicalDeviceMemoryProperties mp; vkGetPhysicalDeviceMemoryProperties(pds[0], &mp);
        VkBufferCreateInfo bci = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, NULL, 0, 64u << 20, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_VERTEX_BUFFER_BIT | VK_BUFFER_USAGE_INDEX_BUFFER_BIT | VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT};
        VkBuffer buf; vkCreateBuffer(dev, &bci, NULL, &buf); VkMemoryRequirements mr; vkGetBufferMemoryRequirements(dev, buf, &mr);
        VkMemoryAllocateInfo mai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, mr.size, 0}; VkDeviceMemory mem; if (vkAllocateMemory(dev, &mai, NULL, &mem) || vkBindBufferMemory(dev, buf, mem, 0)) { printf("bench: no buffer memory\n"); return 1; }
        VkImageView iv[3]; VkFormat fm[3] = {cf[0], cf[1], VK_FORMAT_D32_SFLOAT};
        for (int i = 0; i < 3; i++) { VkImageCreateInfo ic = {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, NULL, 0, VK_IMAGE_TYPE_2D, fm[i], {1280, 720, 1}, 1, 1, VK_SAMPLE_COUNT_1_BIT, VK_IMAGE_TILING_OPTIMAL, i == 2 ? VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT : VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT};
            VkImage im; vkCreateImage(dev, &ic, NULL, &im); vkGetImageMemoryRequirements(dev, im, &mr); mai.allocationSize = mr.size; VkDeviceMemory m2; vkAllocateMemory(dev, &mai, NULL, &m2); vkBindImageMemory(dev, im, m2, 0);
            VkImageViewCreateInfo vc = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, NULL, 0, im, VK_IMAGE_VIEW_TYPE_2D, fm[i], {0}, {i == 2 ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}}; vkCreateImageView(dev, &vc, NULL, &iv[i]); }
        VkDescriptorPoolSize psz[] = {{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 512}, {VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, 512}, {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 512}, {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 4096}, {VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 4096}, {VK_DESCRIPTOR_TYPE_SAMPLER, 4096}, {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 512}, {VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER, 512}, {VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER, 512}};
        VkDescriptorPoolCreateInfo dpi = {VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, NULL, 0, 16, 9, psz}; VkDescriptorPool dp; vkCreateDescriptorPool(dev, &dpi, NULL, &dp);
        VkDescriptorSet sets[8]; uint32_t ndyn[8] = {0}, ndall = 0;
        for (int s = 0; s <= maxset; s++) { VkDescriptorSetAllocateInfo ai2 = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, NULL, dp, 1, &sl[s]}; if (vkAllocateDescriptorSets(dev, &ai2, &sets[s])) { printf("bench: set %d refused\n", s); return 1; }
            for (int q = 0; q < NB[s]; q++) { VkDescriptorType t = B[s][q].descriptorType; if (t != VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER && t != VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC && t != VK_DESCRIPTOR_TYPE_STORAGE_BUFFER) continue;
                ndyn[s] += t == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC; 
                for (uint32_t e = 0; e < B[s][q].descriptorCount; e++) { VkDescriptorBufferInfo bi = {buf, 0, 4096}; VkWriteDescriptorSet wd = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, NULL, sets[s], B[s][q].binding, e, 1, t, NULL, &bi, NULL}; vkUpdateDescriptorSets(dev, 1, &wd, 0, NULL); } }
            ndall += ndyn[s]; }
        VkCommandPoolCreateInfo cpi = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, 0}; VkCommandPool cp; vkCreateCommandPool(dev, &cpi, NULL, &cp);
        VkCommandBufferAllocateInfo cai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, cp, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1}; VkCommandBuffer c; vkAllocateCommandBuffers(dev, &cai, &c);
        VkQueryPool query=VK_NULL_HANDLE,stats=VK_NULL_HANDLE;
        if(query_mode){
            VkQueryPoolCreateInfo qci={VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO,NULL,0,VK_QUERY_TYPE_OCCLUSION,4};
            if(vkCreateQueryPool(dev,&qci,NULL,&query))return 20;
            qci.queryType=VK_QUERY_TYPE_PIPELINE_STATISTICS;qci.queryCount=1;qci.pipelineStatistics=VK_QUERY_PIPELINE_STATISTIC_FRAGMENT_SHADER_INVOCATIONS_BIT;
            if(vkCreateQueryPool(dev,&qci,NULL,&stats))return 21;
        }
        for (int rep = 0; rep < 1; rep++) {
            VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; vkResetCommandBuffer(c, 0); vkBeginCommandBuffer(c, &bi);
            if(query_mode){vkCmdResetQueryPool(c,query,0,4);vkCmdResetQueryPool(c,stats,0,1);}
            VkRenderingAttachmentInfo ca[2] = {{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, NULL, iv[0], VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL, 0, VK_NULL_HANDLE, 0, VK_ATTACHMENT_LOAD_OP_LOAD, VK_ATTACHMENT_STORE_OP_STORE}, {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, NULL, iv[1], VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL, 0, VK_NULL_HANDLE, 0, VK_ATTACHMENT_LOAD_OP_LOAD, VK_ATTACHMENT_STORE_OP_STORE}};
            VkRenderingAttachmentInfo da = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, NULL, iv[2], VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL, 0, VK_NULL_HANDLE, 0, VK_ATTACHMENT_LOAD_OP_LOAD, VK_ATTACHMENT_STORE_OP_STORE};
            VkRenderingInfo rinf = {VK_STRUCTURE_TYPE_RENDERING_INFO, NULL, 0, {{0, 0}, {1280, 720}}, 1, 0, has_fs ? 2u : 0u, ca, &da, NULL};
            vkCmdBeginRendering(c, &rinf); VkViewport v = {0, 0, 1280, 720, 0, 1}; VkRect2D sc = {{0, 0}, {1280, 720}}; vkCmdSetViewport(c, 0, 1, &v); vkCmdSetScissor(c, 0, 1, &sc);
            vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_GRAPHICS, p); vkCmdBindIndexBuffer(c, buf, 0, VK_INDEX_TYPE_UINT16);
            uint32_t dofs[64] = {0}; VkDeviceSize vo = 0; vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_GRAPHICS, pl, 0, (uint32_t)(maxset + 1), sets, ndall, dofs); vkCmdBindVertexBuffers(c, 0, 1, &buf, &vo);

            void *so = dlopen(getenv("TU_SO"),RTLD_NOW);
            int (*chunk_supported)(VkCommandBuffer)=dlsym(so,"tu_x_chunk_supported");
            void *(*chunk_begin)(VkCommandBuffer)=dlsym(so,"tu_x_chunk_begin");
            int (*chunk_end)(VkCommandBuffer,void*,VkDescriptorSet)=dlsym(so,"tu_x_chunk_end");
            int (*chunk_execute)(VkCommandBuffer,void*,VkDescriptorSet)=dlsym(so,"tu_x_chunk_execute");
            void (*chunk_destroy)(VkDevice,void*)=dlsym(so,"tu_x_chunk_destroy");
            uint64_t (*chunk_bytes)(void*)=dlsym(so,"tu_x_chunk_bytes");
            if(!chunk_supported||!chunk_begin||!chunk_end||!chunk_execute||!chunk_destroy||!chunk_bytes){fprintf(stderr,"missing chunk export\n");return 2;}
            vkCmdDrawIndexed(c,36,1,0,0,0);
            if(query_mode)vkCmdBeginQuery(c,query,0,VK_QUERY_CONTROL_PRECISE_BIT);
            uint64_t support_before=dwords(c);int supported=chunk_supported(c);
            if(dwords(c)!=support_before){fprintf(stderr,"preflight mutated stream\n");return 13;}
            if(getenv("CHUNK_EXPECT_UNSUPPORTED")){if(supported||chunk_begin(c)||dwords(c)!=support_before)return 14;fprintf(stderr,"PASS non-sysmem preflight and begin refused without mutation\n");return 0;}
            if(!supported)return 15;
            void *chunk=chunk_begin(c);if(!chunk){fprintf(stderr,"capture begin refused\n");return 3;}
            // No rebinding: capture must snapshot inherited Vulkan pipeline, descriptor and vertex state.
            vkCmdDrawIndexed(c,36,1,0,0,0);
            vo=256;vkCmdBindVertexBuffers(c,0,1,&buf,&vo);vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_GRAPHICS,p2);
            vkCmdDrawIndexed(c,3,1,0,0,0);
            chunk_track_capture(c);int sealed=chunk_end(c,chunk,sets[0]);
            fprintf(stderr,"chunk end=%d bytes=%llu\n",sealed,(unsigned long long)chunk_bytes(chunk));
            if(sealed!=1){chunk_destroy(dev,chunk);return 4;}
            checks_failed+=chunk_check(c,p,sets[0],3,2,"cold inherited + vertex change");
            if(query_mode){
                vkCmdEndQuery(c,query,0);
                const unsigned slots[]={0};checks_failed+=chunk_check_queries(c,p,query,slots,1,"cold q0");
                uint64_t b=dwords(c);if(chunk_execute(c,chunk,sets[0])!=0||dwords(c)!=b){fprintf(stderr,"query activity mismatch was accepted or mutated\n");return 22;}
            }
            // A second descriptor table with the same layout points to different buffer data.
            VkDescriptorSet alternate;VkDescriptorSetAllocateInfo altai={VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,NULL,dp,1,&sl[0]};
            if(vkAllocateDescriptorSets(dev,&altai,&alternate))return 5;
            VkDescriptorBufferInfo altbi={buf,8192,4096};
            VkWriteDescriptorSet altwd={VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,NULL,alternate,0,0,1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,NULL,&altbi,NULL};
            vkUpdateDescriptorSets(dev,1,&altwd,0,NULL);
            if(query_mode)vkCmdBeginQuery(c,query,1,VK_QUERY_CONTROL_PRECISE_BIT);
            int hot=chunk_execute(c,chunk,alternate);fprintf(stderr,"hot alternate=%d\n",hot);if(hot!=1)return 6;
            checks_failed+=chunk_check(c,p,alternate,5,2,"hot alternate table");
            uint64_t null_before=dwords(c);hot=chunk_execute(c,chunk,VK_NULL_HANDLE);fprintf(stderr,"hot null=%d required=%d\n",hot,shader_uses_table);
            if(shader_uses_table){if(hot!=0||dwords(c)!=null_before)return 7;}
            else {if(hot!=1)return 7;checks_failed+=chunk_check(c,p,VK_NULL_HANDLE,7,2,"hot null table (unused)");}
            if(query_mode){vkCmdEndQuery(c,query,1);const unsigned slots[]={0,1};checks_failed+=chunk_check_queries(c,p,query,slots,2,"hot q1");}
            vkCmdEndRendering(c);vkEndCommandBuffer(c);
            // Refusal outside a render pass must leave all command words unchanged.
            uint64_t before=dwords(c);if(chunk_execute(c,chunk,alternate)!=0||dwords(c)!=before){fprintf(stderr,"refusal mutated stream\n");return 8;}
            // Reset the capture's command buffer and overwrite its slots. Owned packets and constants must survive.
            vkResetCommandBuffer(c,0);vkBeginCommandBuffer(c,&bi);if(query_mode){vkCmdResetQueryPool(c,query,0,4);vkCmdResetQueryPool(c,stats,0,1);}vkCmdBeginRendering(c,&rinf);
            vkCmdSetViewport(c,0,1,&v);vkCmdSetScissor(c,0,1,&sc);
            vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_GRAPHICS,p);vkCmdBindIndexBuffer(c,buf,0,VK_INDEX_TYPE_UINT16);
            vo=0;vkCmdBindVertexBuffers(c,0,1,&buf,&vo);
            vkCmdBindDescriptorSets(c,VK_PIPELINE_BIND_POINT_GRAPHICS,pl,0,(uint32_t)(maxset+1),sets,ndall,dofs);
            vkCmdDrawIndexed(c,36,1,0,0,0);
            if(query_mode)vkCmdBeginQuery(c,query,2,VK_QUERY_CONTROL_PRECISE_BIT);
            hot=chunk_execute(c,chunk,alternate);fprintf(stderr,"hot after source reset=%d\n",hot);if(hot!=1)return 9;
            checks_failed+=chunk_check(c,p,alternate,3,2,"hot after source reset");
            if(query_mode){vkCmdEndQuery(c,query,2);const unsigned slots[]={2};checks_failed+=chunk_check_queries(c,p,query,slots,1,"source reset q2");}
            // A normal draw following immediate packets must reestablish its own descriptor state.
            vo=512;vkCmdBindVertexBuffers(c,0,1,&buf,&vo);vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_GRAPHICS,p);
            vkCmdBindDescriptorSets(c,VK_PIPELINE_BIND_POINT_GRAPHICS,pl,0,(uint32_t)(maxset+1),sets,ndall,dofs);
            vkCmdDrawIndexed(c,6,1,0,0,0);
            checks_failed+=chunk_check(c,p,sets[0],4,1,"ordinary draw after chunk");
            void *raw=chunk_begin(c);if(!raw)return 11;
            vkCmdDrawIndexedIndirect(c,buf,0,1,20);
            chunk_track_capture(c);int refused=chunk_end(c,raw,sets[0]);if(refused!=0){fprintf(stderr,"indirect capture unexpectedly sealed %d\n",refused);return 12;}
            checks_failed+=chunk_check(c,p,sets[0],5,1,"refused seal executes raw draw once");
            void *query_raw=NULL;
            if(query_mode){
                query_raw=chunk_begin(c);if(!query_raw)return 23;
                vkCmdBeginQuery(c,query,3,VK_QUERY_CONTROL_PRECISE_BIT);
                vkCmdDrawIndexed(c,3,1,0,0,0);vkCmdEndQuery(c,query,3);
                chunk_track_capture(c);if(chunk_end(c,query_raw,sets[0])!=0){fprintf(stderr,"query commands incorrectly sealed\n");return 24;}
                const unsigned slots[]={2,3};checks_failed+=chunk_check_queries(c,p,query,slots,2,"query commands remain raw");
                checks_failed+=chunk_check(c,p,sets[0],6,1,"query raw fallback executes once");
                vkCmdBeginQuery(c,stats,0,0);uint64_t b=dwords(c);
                if(chunk_supported(c)||chunk_begin(c)||dwords(c)!=b){fprintf(stderr,"active fragment-statistics query accepted or mutated\n");return 25;}
                vkCmdEndQuery(c,stats,0);
                fprintf(stderr,"PASS query mismatch and active fragment statistics refused without mutation\n");
            }
            vkCmdEndRendering(c);vkEndCommandBuffer(c);vkResetCommandBuffer(c,0);if(query_raw)chunk_destroy(dev,query_raw);chunk_destroy(dev,raw);chunk_destroy(dev,chunk);
        }
    }
    return checks_failed ? 1 : 0;
}
