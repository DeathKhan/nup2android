#pragma once
#define DRAW_COUNT 1024
struct xubo_entry {uint64_t iova;uint32_t binding,range;};
typedef struct xubo_entry xubo_entry;
typedef struct {uint32_t size,n_sets;struct{uint32_t set,n;xubo_entry e[16];}u[3];uint32_t n_vb,indexed;struct{VkBuffer buf;VkDeviceSize off;uint32_t binding,pad;}vb[4];VkBuffer ib;VkDeviceSize ib_off;uint32_t index_type,count,instances,first;int32_t vertex_offset;uint32_t first_instance;}xdraw_args;
typedef struct{uint64_t addr[2][3];}expected_draw;
#ifdef __cplusplus
extern "C"
#endif
int storage_check(const VkCommandBuffer *,VkPipeline,const expected_draw *,unsigned,unsigned);

typedef uint32_t (*bind_offsets_fn)(VkCommandBuffer,VkPipelineLayout,uint32_t,uint32_t,const VkDescriptorSet*,uint32_t,const uint32_t*);
typedef struct {uint64_t command_words,suballoc_words,owned_bo_bytes;uint32_t owned_bos;} storage_metrics;
#ifdef __cplusplus
extern "C"
#endif
storage_metrics storage_get_metrics(VkCommandBuffer);

typedef struct { uint64_t base[17]; uint32_t size[17]; } expected_vb_draw;
#ifdef __cplusplus
extern "C"
#endif
int vertex_binding_check(const VkCommandBuffer *, VkPipeline, const expected_vb_draw *, unsigned);
