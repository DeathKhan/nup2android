/*
 * Owned NVN lists, specialized once for their inherited state. The cache owns
 * host descriptor/scratch arenas and driver command chunks. Hot execution is
 * one chunk link plus the list's exit-state patch; it never walks its draws.
 * Unsupported effects stay in the canonical executor at their exact position.
 */
#include "nvn_cmd_artifact.h"
#include <stddef.h>

enum { NC_STATE = offsetof(__typeof__(S), rt_col), NC_BUCKETS = 1024,
       NC_LIMIT = 4096, NC_DRAW_LIMIT = 64, NC_TEX_LIMIT = 128, NC_UBO_LIMIT = 256 };
typedef struct { uint32_t at, n; } nc_range;
typedef struct { uint64_t address, bytes; } nc_uniform;
typedef struct {
    dmsv_bind binding;
    uint64_t handle, sequence, identity;
    int stage, number;
    vkimg_t *image;
    VkDescriptorImageInfo descriptor;
} nc_texture;
typedef struct {
    uint32_t nuniform;
    nc_uniform uniform[NC_UBO_LIMIT];
    uint32_t ntex;
    nc_texture texture[NC_TEX_LIMIT];
    uint8_t read[NC_STATE], write[NC_STATE];
    uint32_t draws, poolmask, ops[64];
} nc_plan;
typedef struct {
    VkFormat color[8], depth;
    uintptr_t attachment[9];
    uint64_t attachment_identity[9];
    uint32_t width, height, samples, ncol, pool;
    int texbase, sampbase, origin, depth_zero, flip, fdz, fdz_enabled;
    uint64_t fdz_shader;
    uint8_t alias[8];
} nc_context;
typedef struct nc_entry {
    struct nc_entry *next, *retired_next;
    const nvn_cmd_artifact *artifact;
    uint64_t serial, used, bytes, fence;
    nc_context context;
    vkimg_t *attachment[9];
    uint32_t nr, nw, draws, poolmask, ops[64], ntex;
    nc_texture *texture;
    uint32_t nuniform;
    nc_uniform *uniform;
    stimg_t images[3][32];
    int nimages[3];
    nc_range *reads, *writes;
    uint8_t *input, *output;
    uint32_t binst;
    int32_t bounds[4];
    vk_native_arena *arena;
    void *chunk;
} nc_entry;
static struct {
    int (*supported)(VkCommandBuffer);
    void *(*begin)(VkCommandBuffer);
    int (*end)(VkCommandBuffer, void *, VkDescriptorSet);
    int (*execute)(VkCommandBuffer, void *, VkDescriptorSet);
    void (*destroy)(VkDevice, void *);
    uint64_t (*bytes)(void *);
} nc_driver;
static nc_entry *nc_cache[NC_BUCKETS], *nc_retired;
static nc_entry *nc_capture_entry;
static int nc_capture_valid;
static void nc_observe_texture(int st,const dmsv_bind *b,uint64_t h,
                               const VkDescriptorImageInfo *ii,int number) {
    nc_entry *e=nc_capture_entry;
    if(!e){nc_capture_valid=0;return;}
    for(uint32_t i=0;i<e->ntex;i++){
        const nc_texture *t=&e->texture[i];
        if(t->stage!=st||t->handle!=h||t->sequence!=g_tex_sseq||memcmp(&t->binding,b,sizeof *b))continue;
        if(t->image!=g_desc_im||t->number!=number||t->descriptor.imageView!=ii->imageView||
           t->descriptor.sampler!=ii->sampler||t->descriptor.imageLayout!=ii->imageLayout||
           (t->image&&vk_native_image_identity(t->image)!=t->identity))nc_capture_valid=0;
        return;
    }
    nc_capture_valid=0;
}
static uint64_t nc_clock, nc_live_bytes, nc_retired_bytes, nc_budget, nc_image_budget;
static uint64_t nc_seen[16384];
static uint64_t nc_hits, nc_draws, nc_builds, nc_fallback, nc_refused, nc_plan_refused, nc_raw;
static uint64_t nc_summary_skips[4],nc_environment_skips[6],nc_driver_skips;
static uint32_t nc_count;
static int nc_on = -1;

/* Whole fields are writes even when the recorded value equals the entry value. */
static void nc_mark_write(nc_plan *p, size_t at, size_t n) {
    if (at <= NC_STATE && n <= NC_STATE - at) memset(p->write + at, 1, n);
}
static void nc_mark_read(nc_plan *p, size_t at, size_t n) {
    if (at <= NC_STATE && n <= NC_STATE - at)
        for (size_t i = at; i < at + n; i++) p->read[i] |= !p->write[i];
}
#define NC_WRITE(p, field) nc_mark_write(p, offsetof(__typeof__(S), field), sizeof S.field)
#define NC_READ(p, field) nc_mark_read(p, offsetof(__typeof__(S), field), sizeof S.field)

static int nc_range_valid(uint64_t address, uint64_t bytes) {
    if (!address) return 1;
    vkpool_t *pool = vk_pool_peek(address, 1);
    return pool && address <= pool->hi && bytes <= pool->hi - address;
}
static int nc_shader(nc_plan *p, int st) {
    vkshader_t *s = S.sh[st];
    if (!s) return st != 0;
    if (s->xfb || s->mesh_kind || s->fwmesh || s->pv_gs ||
        s->gs_claim_invocations || s->depth_repl || s->ntbl || shader_wmem(s) || !set_memo_ok(s)) return 0;
    for (int i = 0; i < s->nbind; i++) {
        const dmsv_bind *b = &s->b[i];
        if (s->tbl[i]) {
            if (b->kind != RK_TEXP && b->kind != RK_SAMPP) return 0;
            continue; /* live set 0 is supplied at execution */
        }
        switch (b->kind) {
        case RK_SUPPORT: case RK_C1: break;
        case RK_CBUF: {
            if (b->reg < 0 || b->reg >= 16 || b->count != 1) return 0;
            const p_bind_buf *u = &S.ubo[st][b->reg];
            uint64_t n = u->size > 0 && u->size < 65536 ? u->size : 65536;
            if (!nc_range_valid(u->addr, n) || (u->addr&&vk_ubd_overlaps(u->addr,n))) return 0;
            if(u->addr){uint32_t j;for(j=0;j<p->nuniform;j++)if(p->uniform[j].address==u->addr&&p->uniform[j].bytes==n)break;
                if(j==p->nuniform){if(j==NC_UBO_LIMIT)return 0;p->uniform[p->nuniform++]=(nc_uniform){u->addr,n};}}
            NC_READ(p, ubo[st][b->reg]); break;
        }
        case RK_SBUF: {
            if (b->reg < 0 || b->reg >= 16 || b->count != 1) return 0;
            const p_bind_buf *u = &S.ssbo[st][b->reg];
            if (!nc_range_valid(u->addr, u->size > 0 ? u->size : 65536)) return 0;
            NC_READ(p, ssbo[st][b->reg]); break;
        }
        case RK_TEX: {
            /* Only direct, scalar sampled handles. Memory-sourced handles and
             * storage images need their own dependency and synchronization model. */
            if(b->desc!=RD_SAMPLED||b->count!=1||b->samp!=RS_TEX||b->reg<0||b->reg>=256)return 0;
            NC_READ(p,tex[st][b->reg]);NC_READ(p,tex_sseq[st][b->reg]);
            if(b->reg>=32&&b->reg<40)NC_READ(p,img[st][b->reg-32]);
            uint64_t h=vk_tex_slot_handle(S.tex[st],S.img[st],(unsigned)b->reg),seq=S.tex_sseq[st][b->reg];
            uint32_t j;
            for(j=0;j<p->ntex;j++)if(p->texture[j].stage==st&&p->texture[j].handle==h&&
                p->texture[j].sequence==seq&&!memcmp(&p->texture[j].binding,b,sizeof *b))break;
            if(j==p->ntex){if(j==NC_TEX_LIMIT)return 0;
                p->texture[p->ntex++]=(nc_texture){.binding=*b,.handle=h,.sequence=seq,.stage=st};}
            break;
        }
        case RK_DRV:
            if (b->reg == 0) NC_READ(p, ssbo[st]);
            else if (b->reg == DMSH_PUSH_BANK) NC_READ(p, push[0]);
            else if (b->reg == 2) {NC_READ(p,tex[st]);NC_READ(p,samp[st]);NC_READ(p,img[st]);}
            else return 0; /* c2/other driver banks have additional dependencies */
            break;
        case RK_GMEM_MAP: case RK_GMEM_LOG: break; /* pool generation in context */
        default: return 0; /* CPU-derived texture/address descriptors are not frozen */
        }
    }
    p->poolmask |= tbl_kinds(s) >> TBL_SLOTS;
    return 1;
}
static int nc_draw_plan(nc_plan *p, const uint8_t *a, const op_hdr *h) {
    uint64_t index = 0; uint32_t count, instances; int prim, itype = -1;
    if (h->op == OP_DRAW) {
        p_draw t; const p_draw *d = draw_rec(a, h->size, &t);
        if (d->ind || d->mdi_cnt || d->count < 0) return 0;
        count = d->count; instances = d->instances; prim = d->prim;
    } else {
        p_draw_idx t; const p_draw_idx *d = draw_idx_rec(a, h->size, &t);
        if (d->ind || d->mdi_cnt || d->count < 0 || (d->itype != 1 && d->itype != 2)) return 0;
        count = d->count; instances = d->instances; prim = d->prim; itype = d->itype; index = d->ibuf;
    }
    if (prim == 7 || prim == DM_PRIM_MESH_TASKS || count > (1u << 20) ||
        instances > (1u << 16) || S.rast_discard || S.sh[2]) return 0;
    if (itype >= 0 && (!index || !nc_range_valid(index, (uint64_t)count * (itype == 1 ? 2 : 4)) ||
                      (index & (itype == 1 ? 1 : 3)))) return 0;
    NC_READ(p, sh[0]); NC_READ(p, sh[1]); NC_READ(p, sh[2]);
    nc_mark_read(p, offsetof(__typeof__(S), blend),
                 offsetof(__typeof__(S), push) - offsetof(__typeof__(S), blend));
    nc_mark_read(p, offsetof(__typeof__(S), vp),
                 NC_STATE - offsetof(__typeof__(S), vp));
    for (int b = 0; b < 16; b++) if (S.vbuf[b].address && !nc_range_valid(S.vbuf[b].address, 1)) return 0;
    if (!nc_shader(p, 0) || !nc_shader(p, 1)) return 0;
    return ++p->draws <= NC_DRAW_LIMIT;
}
/* Analyze on a private copy of the state. Bind helpers only touch the saved
 * fields/counters below; no draw, pass transition, upload or query is executed. */
static int nc_analyze(const uint8_t *data, size_t size, nc_plan *p) {
    __typeof__(S) saved = S;
    uint64_t bg[6], ug[6], sg[6], push = g_memo_push;
    memcpy(bg, g_bind_gen, sizeof bg); memcpy(ug, g_ubo_gen, sizeof ug); memcpy(sg, g_ssbo_gen, sizeof sg);
    int ok = 1;
    for (const uint8_t *r = data, *end = data + size; r < end && ok;) {
        op_hdr h; memcpy(&h, r, sizeof h);
        if (h.size < 8 || (h.size & 7) || h.size > (size_t)(end - r)) { ok = 0; break; }
        const uint8_t *a = r + 8;
        if (h.op < 64) p->ops[h.op]++;
        switch (h.op) {
        case OP_BEGIN: break;
        case OP_BIND_PROGRAM: {
            const p_bind_program *b = (const p_bind_program *)a;
            uint32_t mask = b->stages ? b->stages & 255 : 255;
            NC_WRITE(p, prog); NC_WRITE(p, prog_ok);
            if (mask & 1) NC_WRITE(p, sh[0]);
            if (mask & 2) NC_WRITE(p, sh[1]);
            for (int st=2; st<6; st++) if (mask & (1u<<st)) NC_WRITE(p,sh[st]);
            if (mask & 0x40) NC_WRITE(p,sh[3]);
            if (mask & 0x80) NC_WRITE(p,sh[4]);
            /* Fragment binds may implicitly replace a generated GS. */
            NC_READ(p,sh[2]); NC_WRITE(p,sh[2]);
            bind_program(b); if (S.sh[2]) ok = 0;
            break;
        }
        case OP_BIND_UBO: case OP_BIND_UBO_SMALL: case OP_BIND_SSBO: {
            p_bind_buf t; const p_bind_buf *b = h.op == OP_BIND_SSBO ? (const p_bind_buf *)a : bind_buf_rec(h.op, a, &t);
            if (b->stage < 0 || b->stage >= 3 || b->index < 0 || b->index >= 16) { ok = 0; break; }
            if (h.op == OP_BIND_SSBO) { NC_WRITE(p, ssbo[b->stage][b->index]); S.ssbo[b->stage][b->index] = *b; }
            else { NC_WRITE(p, ubo[b->stage][b->index]); S.ubo[b->stage][b->index] = *b; }
            break;
        }
        case OP_BIND_VBUF: case OP_BIND_VBUF1: {
            p_bind_vbuf t; const p_bind_vbuf *b = vbuf_rec(h.op, a, &t);
            if (b->first < 0 || b->n < 0 || b->first + b->n > 16) { ok = 0; break; }
            for (int i = 0; i < b->n; i++) { NC_WRITE(p, vbuf[b->first+i]); S.vbuf[b->first+i] = b->r[i]; } break;
        }
        case OP_BIND_TEX: case OP_BIND_TEX1: case OP_BIND_SAMP: case OP_BIND_IMG: {
            p_bind_handles t;const p_bind_handles *b=bind_rec(h.op,a,&t);int st=b->stage;
            int max=h.op==OP_BIND_SAMP?128:h.op==OP_BIND_IMG?32:256;
            if(b->defer||st<0||st>=3||b->first<0||b->n<0||b->n>32||b->first+b->n>max){ok=0;break;}
            NC_READ(p,bind_sig[st]);NC_WRITE(p,bind_sig[st]);
            for(int i=0;i<b->n;i++){int slot=b->first+i;
                if(h.op==OP_BIND_SAMP){NC_READ(p,samp[st][slot]);NC_READ(p,samp_sseq[st][slot]);NC_WRITE(p,samp[st][slot]);NC_WRITE(p,samp_sseq[st][slot]);}
                else if(h.op==OP_BIND_IMG){NC_READ(p,img[st][slot]);NC_WRITE(p,img[st][slot]);}
                else {NC_READ(p,tex[st][slot]);NC_READ(p,tex_sseq[st][slot]);NC_WRITE(p,tex[st][slot]);NC_WRITE(p,tex_sseq[st][slot]);}
            }
            bind_handles_rec(h.op,a);break;
        }
        case OP_STENCIL: {const p_stencil *b=(const p_stencil *)a;
            for(int f=0;f<2;f++)if(b->face&(1<<f)){
                if(b->which==0){NC_WRITE(p,smask[f]);S.smask[f]=b->value_mask;}
                else if(b->which==1){NC_WRITE(p,swmask[f]);S.swmask[f]=b->mask;}
                else {NC_WRITE(p,sref[f]);S.sref[f]=b->ref;}}
            break;}
        case OP_VP_SWIZZLE: {const p_vp_swizzle *b=(const p_vp_swizzle *)a;
            if(b->first<0||b->n<0||b->first+b->n>16){ok=0;break;}
            for(int i=0;i<b->n;i++){NC_WRITE(p,vp_sw[b->first+i]);memcpy(S.vp_sw[b->first+i],b->sw[i],4);}break;}
        case OP_BIND_STATE: {
            const p_bind_state *b = (const p_bind_state *)a;
            switch (b->kind) {
            case 0: { blend_st v; memcpy(&v, b->bytes, sizeof v); if (v.target >= 8) { ok=0; break; }
                NC_WRITE(p, blend[v.target]); S.blend[v.target] = v; break; }
            case 1: NC_WRITE(p, color); memcpy(&S.color,b->bytes,sizeof S.color); break;
            case 2: { chmask_st v; memcpy(&v,b->bytes,sizeof v); uint8_t map[8];
                color_alias_map(S.ncol, P_alias_views, v.mask, map);
                if (memcmp(map,P_alias,sizeof map)) { ok=0; break; }
                NC_WRITE(p,chmask); S.chmask=v; break; }
            case 3: NC_WRITE(p,ms); memcpy(&S.ms,b->bytes,sizeof S.ms); break;
            case 4: NC_WRITE(p,poly); memcpy(&S.poly,b->bytes,sizeof S.poly); break;
            case 5: NC_WRITE(p,ds); memcpy(&S.ds,b->bytes,sizeof S.ds); break;
            default: ok=0;
            } break;
        }
        case OP_BIND_VATTR: { const p_bind_vattr *b=(const p_bind_vattr *)a;
            if (b->first<0 || b->n<0 || b->first+b->n>16) {ok=0;break;}
            NC_WRITE(p,vattr); memset(S.vattr,0,sizeof S.vattr);
            for(int i=0;i<b->n;i++) S.vattr[b->first+i]=b->st[i]; break; }
        case OP_BIND_VSTREAM: { const p_bind_vstream *b=(const p_bind_vstream *)a;
            if(b->first<0||b->n<0||b->first+b->n>16){ok=0;break;}
            for(int i=0;i<b->n;i++){NC_WRITE(p,vstream[b->first+i]);S.vstream[b->first+i]=b->st[i];} break; }
        case OP_VIEWPORTS: {const p_viewports *b=(const p_viewports *)a;
            if(b->first<0||b->n<0||b->first+b->n>16){ok=0;break;}
            for(int i=0;i<b->n;i++){NC_WRITE(p,vp[b->first+i]);memcpy(S.vp[b->first+i],b->v[i],16);} break;}
        case OP_SCISSOR: NC_WRITE(p,sc); NC_WRITE(p,sc_set); S.sc=*(const p_scissor *)a; S.sc_set=1; break;
        case OP_DEPTH_RANGE: NC_WRITE(p,dnear); NC_WRITE(p,dfar); S.dnear=((const p_depth_range *)a)->n; S.dfar=((const p_depth_range *)a)->f; break;
        case OP_POLY_OFFSET: NC_WRITE(p,pofs); S.pofs=*(const p_poly_offset *)a; break;
        case OP_BLEND_COLOR: NC_WRITE(p,blendc); memcpy(S.blendc,((const p_blend_color *)a)->rgba,16); break;
        case OP_ALPHA_REF: NC_WRITE(p,alpha_ref); S.alpha_ref=((const p_alpha_ref *)a)->ref; break;
        case OP_DEPTH_CLAMP: NC_WRITE(p,depth_clamp); S.depth_clamp=((const p_depth_clamp *)a)->on; break;
        case OP_PRIM_RESTART: NC_WRITE(p,prim_restart); S.prim_restart=((const p_prim_restart *)a)->on; break;
        case OP_PUSH_CONST: {const p_push_const *b=(const p_push_const *)a;
            if(b->compute||b->offset>sizeof S.push[0]||b->size>sizeof S.push[0]-b->offset){ok=0;break;}
            nc_mark_write(p,offsetof(__typeof__(S),push)+b->offset,b->size);push_constants(b);break;}
        case OP_DRAW: case OP_DRAW_IDX: ok=nc_draw_plan(p,a,&h); break;
        default: ok=0; break;
        }
        r += h.size;
    }
    S=saved; memcpy(g_bind_gen,bg,sizeof bg);memcpy(g_ubo_gen,ug,sizeof ug);memcpy(g_ssbo_gen,sg,sizeof sg);g_memo_push=push;
    return ok && p->draws;
}
static uint32_t nc_pack(const uint8_t *mask, nc_range **ranges, uint8_t **values, const uint8_t *state) {
    uint32_t count=0, bytes=0;
    for(uint32_t i=0;i<NC_STATE;) {if(!mask[i]){i++;continue;}count++;while(i<NC_STATE&&mask[i]){i++;bytes++;}}
    *ranges=calloc(count?count:1,sizeof **ranges);*values=malloc(bytes?bytes:1);
    if(!*ranges||!*values) return UINT32_MAX;
    uint32_t at=0,n=0;
    for(uint32_t i=0;i<NC_STATE;) {if(!mask[i]){i++;continue;}uint32_t start=i;while(i<NC_STATE&&mask[i])i++;
        (*ranges)[n++]=(nc_range){start,i-start};memcpy(*values+at,state+start,i-start);at+=i-start;}
    return count;
}
static int nc_uniforms_current(const nc_entry *e) {
    if(!vk_ubd_pending())return 1;
    for(uint32_t i=0;i<e->nuniform;i++)if(vk_ubd_overlaps(e->uniform[i].address,e->uniform[i].bytes))return 0;
    return 1;
}
static int nc_matches(const nc_entry *e) {
    size_t at=0;const uint8_t *s=(const uint8_t *)&S;
    for(uint32_t i=0;i<e->nr;i++){nc_range r=e->reads[i];if(memcmp(s+r.at,e->input+at,r.n))return 0;at+=r.n;}
    return 1;
}
static void nc_apply(const nc_entry *e) {
    size_t at=0;uint8_t *s=(uint8_t *)&S;
    for(uint32_t i=0;i<e->nw;i++){nc_range r=e->writes[i];memcpy(s+r.at,e->output+at,r.n);at+=r.n;}
    for(int st=0;st<3;st++){g_ubo_gen[st]++;g_ssbo_gen[st]++;g_bind_gen[st]++;}
    g_memo_push++;g_state_gen++;
    for(int op=0;op<64;op++)g_sub_ops[op]+=e->ops[op];
    g_draw_binst=e->binst;
}
static void nc_invalidate_bindings(void) {
    S.bound_pipe=VK_NULL_HANDLE;g_bc_stale=1;g_fd.ok=0;g_gd.valid=0;
    memset(g_smcur,0,sizeof g_smcur);memset(g_smsaved,0,sizeof g_smsaved);memset(g_smown,0,sizeof g_smown);
    nat_replay_reset();g_nat_prev=0;
}
static nc_context nc_get_context(void) {
    nc_context c={0};memcpy(c.color,S.cfmt,sizeof c.color);c.depth=S.dfmt;
    for(int i=0;i<9;i++){c.attachment[i]=(uintptr_t)P_att[i].im;c.attachment_identity[i]=vk_native_image_identity(P_att[i].im);}
    c.width=S.pass_w;c.height=S.pass_h;c.samples=S.samples;c.ncol=S.ncol;c.pool=vk_pool_gen();
    c.texbase=g_pool_tex_base;c.sampbase=g_pool_samp_base;c.origin=g_lower_left;c.depth_zero=g_depth_zero;c.flip=g_flipy;
    c.fdz=P_att[8].im&&P_att[8].im->fdz_frame&&g_tex_frame+1-P_att[8].im->fdz_frame<=2;
    c.fdz_enabled=g_fdz;c.fdz_shader=g_fdz_fs;
    memcpy(c.alias,P_alias,sizeof c.alias);return c;
}
/* Refresh with the canonical resolver: it also uploads dirty texels and marks
 * image use. A retained descriptor is valid only while its view generation,
 * sampler and numeric format remain exactly the captured ones. */
static int nc_textures(nc_entry *e,int capture) {
    uint64_t sequence=g_tex_sseq;int ok=1;
    for(uint32_t i=0;i<e->ntex;i++){
        nc_texture *t=&e->texture[i];VkDescriptorImageInfo d={0};
        if(!capture&&t->image&&vk_native_image_identity(t->image)!=t->identity){ok=0;break;}
        g_tex_sseq=t->sequence;int number=tex_desc_for(t->stage,&t->binding,t->handle,&d,0);
        if(capture){
            t->descriptor=d;t->number=number;t->image=g_desc_im;
            if(t->image){t->identity=vk_native_image_pin(t->image);if(!t->identity){t->image=NULL;ok=0;break;}}
        }else if(t->image!=g_desc_im||t->number!=number||t->descriptor.imageView!=d.imageView||
                 t->descriptor.sampler!=d.sampler||t->descriptor.imageLayout!=d.imageLayout||
                 (t->image&&vk_native_image_identity(t->image)!=t->identity)){ok=0;break;}
    }
    g_tex_sseq=sequence;return ok;
}
static int nc_texture_identities(const nc_entry *e) {
    for(uint32_t i=0;i<e->ntex;i++)if(e->texture[i].image&&
        vk_native_image_identity(e->texture[i].image)!=e->texture[i].identity)return 0;
    return 1;
}
static int nc_pin_attachments(nc_entry *e,const nc_context *c) {
    for(int i=0;i<9;i++)if(P_att[i].im){
        uint64_t identity=vk_native_image_pin(P_att[i].im);
        if(!identity)return 0;
        e->attachment[i]=P_att[i].im;
        if(identity!=c->attachment_identity[i])return 0;
    }
    return 1;
}
static void nc_free(nc_entry *e) {
    if(e->chunk)nc_driver.destroy(V.dev,e->chunk);
    if(e->arena)vk_native_arena_destroy(e->arena);
    for(uint32_t i=0;i<e->ntex;i++)if(e->texture[i].image)vk_native_image_unpin(e->texture[i].image);
    for(int i=0;i<9;i++)if(e->attachment[i])vk_native_image_unpin(e->attachment[i]);
    free(e->uniform);free(e->texture);nvn_cmd_unref(e->artifact);free(e->reads);free(e->writes);free(e->input);free(e->output);free(e);
}
static void nc_collect(void) {
    uint64_t done=vk_fence_done();nc_entry **at=&nc_retired;
    while(*at){nc_entry *e=*at;if(e->fence>done){at=&e->retired_next;continue;}*at=e->retired_next;nc_retired_bytes-=e->bytes;nc_free(e);}
}
static void nc_evict(void) {
    nc_entry **old=NULL;uint64_t age=UINT64_MAX;
    for(int i=0;i<NC_BUCKETS;i++)for(nc_entry **at=&nc_cache[i];*at;at=&(*at)->next)if((*at)->used<age){age=(*at)->used;old=at;}
    if(!old)return;nc_entry *e=*old;*old=e->next;nc_count--;nc_live_bytes-=e->bytes;
    nc_retired_bytes+=e->bytes;e->retired_next=nc_retired;nc_retired=e;nc_collect();
}
static int nc_ready(void) {
    if(nc_on<0){nc_on=0;const char *env=getenv("DM_VK_NATIVE_CACHE");if(!env||!atoi(env))return 0;
        const char *driver=getenv("DM_VK_DRIVER");if(!driver)driver="libvulkan_freedreno.so";
#define NC_LOAD(field,symbol) *(void **)(&nc_driver.field)=dm_loaded_symbol(driver,symbol)
        NC_LOAD(supported,"tu_x_chunk_supported");NC_LOAD(begin,"tu_x_chunk_begin");NC_LOAD(end,"tu_x_chunk_end");NC_LOAD(execute,"tu_x_chunk_execute");
        NC_LOAD(destroy,"tu_x_chunk_destroy");NC_LOAD(bytes,"tu_x_chunk_bytes");
#undef NC_LOAD
        const char *mb=getenv("DM_VK_NATIVE_CACHE_MB");int cap=mb?atoi(mb):128;if(cap<8)cap=8;if(cap>512)cap=512;nc_budget=(uint64_t)cap<<20;
        const char *imb=getenv("DM_VK_NATIVE_IMAGE_MB");int icap=imb?atoi(imb):256;if(icap<16)icap=16;if(icap>512)icap=512;nc_image_budget=(uint64_t)icap<<20;
        nc_on=nc_driver.supported&&nc_driver.begin&&nc_driver.end&&nc_driver.execute&&nc_driver.destroy&&nc_driver.bytes;
        VKLOG("owned native list cache: %s, %d MiB including pending fences (DM_VK_NATIVE_CACHE)",nc_on?"available":"driver unavailable",cap);
        VKLOG("native image retention: %d MiB including pending fences",icap);
    }
    return nc_on;
}
static int nc_environment_reason(uint32_t draws) {
    if(!nc_ready())return 1;
    if(S.pass_open!=1)return 2;
    if(vk_dq_active())return 3;
    if(!lane_quiet()||g_rc_skip||g_sh_rt||g_tf_on||g_order_pending||g_order_check||g_x_nflat||g_x_nskipvs||
       g_x_nobar||g_x_nosetc||g_x_nodrvc||g_x_nobc||g_x_nosetmemo||g_x_setverify||g_spv_alt||
       g_var_now||g_light_diag_mask||g_mrt_key||g_mrt_observer||g_mrt_config>0||g_x_depth||g_x_color||g_x_traceframe_on||g_gmem_log||g_depth_func_fs||g_no_cull>0||S.rast_discard)return 4;
    /* Never absorb the draw where normal lowering would split the pass. */
    if(g_psplit>0&&g_x_cbdraws>0&&(!S.daspect||g_psplit_depth)&&vk_cmd_parts_left()>0&&
       g_pass_draws+draws>=(uint64_t)g_psplit&&g_cb_draws+draws>=part_pace((uint64_t)g_psplit))return 5;
    return 0;
}
static int nc_environment(uint32_t draws){return !nc_environment_reason(draws);}
static int nc_try(const nvn_cmd_artifact *artifact,const uint8_t *data,size_t size) {
    const nvn_cmd_summary *summary=nvn_cmd_get_summary(artifact);
    if(!summary||!(summary->flags&NVN_CMD_HAS_DRAW)){nc_summary_skips[0]++;return 0;}
    if(summary->flags&(NVN_CMD_UNKNOWN|NVN_CMD_HAS_SIDE_EFFECT)){nc_summary_skips[1]++;return 0;}
    if(summary->flags&NVN_CMD_DEFERRED){nc_summary_skips[2]++;return 0;}
    if(summary->writes&(NVN_CMD_TARGETS|NVN_CMD_POOLS)){nc_summary_skips[3]++;return 0;}
    int reason=nc_environment_reason(1);if(reason){nc_environment_skips[reason]++;return 0;}
    if(!nc_driver.supported(vk_cmd())){nc_driver_skips++;return 0;}
    uint64_t serial=nvn_cmd_serial(artifact);unsigned bucket=(unsigned)(serial^(serial>>32))&(NC_BUCKETS-1);
    nc_context context=nc_get_context();nc_collect();
    while(nc_count&&vk_native_image_pinned_bytes()>nc_image_budget)nc_evict();
    if(vk_native_image_pinned_bytes()>nc_image_budget)return 0;
    for(nc_entry *e=nc_cache[bucket];e;e=e->next) {
        if(e->serial!=serial||memcmp(&context,&e->context,sizeof context)||!nc_matches(e)||!nc_environment(e->draws))continue;
        // An overlapping deferred write needs the canonical shadow path. All
        // versions for these exact inputs read the same guest uniform ranges.
        if(!nc_uniforms_current(e))return 0;
        if(!nc_textures(e,0)){e->used=0;continue;}
        nc_context refreshed=nc_get_context();
        if(!nc_environment(e->draws)||memcmp(&refreshed,&context,sizeof context))return 0;
        pool_prefetch();VkDescriptorSet table=e->poolmask?tbl_set(0,NULL,e->poolmask):VK_NULL_HANDLE;
        if(e->poolmask&&!table)break;
        if(vk_pool_gen()!=e->context.pool)break;
        vk_occ_native_prepare();
        int executed=nc_driver.execute(vk_cmd(),e->chunk,table);
        if(executed<0)die("[vk] native chunk execution allocation failed");
        if(!executed){nc_refused++;continue;}
        e->used=++nc_clock;e->fence=mtl_last_fence()+1;vk_native_arena_use(e->arena,e->fence);
        vk_occ_native_draws(e->draws);
        nc_apply(e);memcpy(g_stimg,e->images,sizeof g_stimg);memcpy(g_stn,e->nimages,sizeof g_stn);g_vkst.draws+=e->draws;g_cb_draws+=e->draws;g_draw_i+=e->draws;g_pass_draws+=e->draws;
        if(g_pass_draws>g_vkst.max_pass_draws)g_vkst.max_pass_draws=g_pass_draws;
        for(int i=0;i<2;i++){if(e->bounds[i]<g_pass_bb[i])g_pass_bb[i]=e->bounds[i];if(e->bounds[i+2]>g_pass_bb[i+2])g_pass_bb[i+2]=e->bounds[i+2];}
        nc_invalidate_bindings();nc_hits++;nc_draws+=e->draws;return 1;
    }
    /* A list must recur before paying for a compiled version. Transient
     * recordings otherwise spend more creating/retiring chunks than they save. */
    unsigned seen=(unsigned)(serial^(serial>>14))&16383;
    if(nc_seen[seen]!=serial){nc_seen[seen]=serial;return 0;}
    if(nc_count>=NC_LIMIT||nc_live_bytes+nc_retired_bytes+65536>nc_budget)nc_evict();
    if(nc_live_bytes+nc_retired_bytes+65536>nc_budget)return 0;
    nc_plan *plan=calloc(1,sizeof *plan);if(!plan)return 0;
    if(!nc_analyze(data,size,plan)||!nc_environment(plan->draws)){nc_plan_refused++;free(plan);return 0;}
    uint64_t reserve=((uint64_t)plan->draws+1)*262144;
    while(nc_count && (nc_count>=NC_LIMIT || nc_live_bytes+nc_retired_bytes+reserve>nc_budget)) {
        nc_evict();if(nc_retired_bytes+reserve>nc_budget)break;
    }
    if(nc_live_bytes+nc_retired_bytes+reserve>nc_budget){free(plan);return 0;}
    nc_entry *e=calloc(1,sizeof *e);if(!e){free(plan);return 0;}
    if(plan->nuniform){e->uniform=malloc(plan->nuniform*sizeof *e->uniform);if(!e->uniform){free(plan);nc_free(e);return 0;}
        e->nuniform=plan->nuniform;memcpy(e->uniform,plan->uniform,e->nuniform*sizeof *e->uniform);}
    e->nr=nc_pack(plan->read,&e->reads,&e->input,(const uint8_t *)&S);
    if(e->nr==UINT32_MAX){free(plan);nc_free(e);return 0;}
    pool_prefetch();VkDescriptorSet table=plan->poolmask?tbl_set(0,NULL,plan->poolmask):VK_NULL_HANDLE;
    if(plan->poolmask&&!table){free(plan);nc_free(e);return 0;}
    context=nc_get_context(); /* prefetch may have backed a pool */
    if(plan->ntex){
        e->texture=calloc(plan->ntex,sizeof *e->texture);
        if(!e->texture){free(plan);nc_free(e);return 0;}
        e->ntex=plan->ntex;memcpy(e->texture,plan->texture,e->ntex*sizeof *e->texture);
        if(!nc_textures(e,1)){free(plan);nc_free(e);return 0;}
        nc_context refreshed=nc_get_context();
        if(!nc_environment(plan->draws)||memcmp(&refreshed,&context,sizeof context)){free(plan);nc_free(e);return 0;}
    }
    if(!nc_pin_attachments(e,&context)){free(plan);nc_free(e);return 0;}
    while(nc_count&&vk_native_image_pinned_bytes()>nc_image_budget)nc_evict();
    if(vk_native_image_pinned_bytes()>nc_image_budget){free(plan);nc_free(e);return 0;}
    e->arena=vk_native_arena_create();if(!e->arena){free(plan);nc_free(e);return 0;}
    vk_occ_native_prepare();
    e->chunk=nc_driver.begin(vk_cmd());if(!e->chunk){free(plan);nc_free(e);return 0;}
    if(!vk_native_arena_begin(e->arena))die("[vk] native arena selection failed");
    uint64_t epoch=g_set_epoch;static uint64_t compile_epoch=UINT64_C(1)<<63;
    g_set_epoch=++compile_epoch;nc_invalidate_bindings();g_native_compiling=1;g_native_table=table;
    nc_capture_entry=e;nc_capture_valid=1;
    uint64_t before=g_vkst.draws;exec_ops(data,data+size);
    nc_capture_entry=NULL;
    g_native_compiling=0;g_native_table=VK_NULL_HANDLE;
    int sealed=nc_driver.end(vk_cmd(),e->chunk,table);
    if(!sealed)nc_raw++;
    if(sealed<0)die("[vk] native chunk finalization allocation failed");
    vk_native_arena_end(e->arena);g_set_epoch=epoch;
    e->draws=(uint32_t)(g_vkst.draws-before);e->poolmask=plan->poolmask;
    e->nw=nc_pack(plan->write,&e->writes,&e->output,(const uint8_t *)&S);
    memcpy(e->images,g_stimg,sizeof g_stimg);memcpy(e->nimages,g_stn,sizeof g_stn);
    e->binst=g_draw_binst;memcpy(e->bounds,g_pass_bb,sizeof e->bounds);memcpy(e->ops,plan->ops,sizeof e->ops);
    e->fence=mtl_last_fence()+1;vk_native_arena_use(e->arena,e->fence);
    e->bytes=sizeof *e+size+e->ntex*sizeof *e->texture+e->nuniform*sizeof *e->uniform+vk_native_arena_bytes(e->arena)+nc_driver.bytes(e->chunk);
    if(e->nr!=UINT32_MAX)for(uint32_t i=0;i<e->nr;i++)e->bytes+=sizeof(nc_range)+e->reads[i].n;
    if(e->nw!=UINT32_MAX)for(uint32_t i=0;i<e->nw;i++)e->bytes+=sizeof(nc_range)+e->writes[i].n;
    nc_context final_context=nc_get_context();
    nc_invalidate_bindings();nc_builds++;
    if(!memcmp(&context,&final_context,sizeof context)&&sealed>0&&nc_capture_valid&&vk_native_image_pinned_bytes()<=nc_image_budget&&nc_texture_identities(e)&&context.pool==vk_pool_gen()&&e->draws==plan->draws&&e->nw!=UINT32_MAX&&e->bytes<nc_budget/4&&nc_live_bytes+nc_retired_bytes+e->bytes<=nc_budget){
        e->artifact=nvn_cmd_ref(artifact);e->serial=serial;e->context=nc_get_context();e->used=++nc_clock;
        e->next=nc_cache[bucket];nc_cache[bucket]=e;nc_count++;nc_live_bytes+=e->bytes;
    }else{e->retired_next=nc_retired;nc_retired=e;nc_retired_bytes+=e->bytes;}
    free(plan);return 1; /* cold lowering has already executed, including a refused seal */
}
static int nc_visit_span(void *unused,const nvn_cmd_artifact *a,const uint8_t *data,size_t size) {
    (void)unused;if(!nc_try(a,data,size)){nc_fallback++;exec_ops(data,data+size);}return 0;
}
int mtl_exec_artifact(const nvn_cmd_artifact *artifact) {
    uint64_t t=tnow();prof_tick();vk_dq_replay_thread();g_la_depth=0;g_la_span=1;g_la_epoch++;
    nvn_cmd_visitor visitor={.span=nc_visit_span};
    if(nvn_cmd_walk(artifact,&visitor,NULL)<0)die("[vk] invalid owned NVN command graph");
    g_vkst.ns_exec+=tnow()-t;
    static uint64_t last_frame;
    if(g_tex_frame>=last_frame+600){last_frame=g_tex_frame;
        VKLOG("native list cache: %llu hits / %llu draws, %llu cold builds, %llu canonical spans, %llu driver refusals, %llu plan refusals, %llu unsealed builds; %u entries, %.2f MiB live + %.2f pending, %.2f MiB pinned images",
            (unsigned long long)nc_hits,(unsigned long long)nc_draws,(unsigned long long)nc_builds,
            (unsigned long long)nc_fallback,(unsigned long long)nc_refused,(unsigned long long)nc_plan_refused,(unsigned long long)nc_raw,nc_count,nc_live_bytes/1048576.,nc_retired_bytes/1048576.,vk_native_image_pinned_bytes()/1048576.);
        VKLOG("native list eligibility skips: no-draw %llu effects %llu deferred-handles %llu targets/pools %llu; disabled %llu no-pass %llu queue %llu diagnostics/state %llu pass-cut %llu driver %llu",
            (unsigned long long)nc_summary_skips[0],(unsigned long long)nc_summary_skips[1],(unsigned long long)nc_summary_skips[2],(unsigned long long)nc_summary_skips[3],
            (unsigned long long)nc_environment_skips[1],(unsigned long long)nc_environment_skips[2],(unsigned long long)nc_environment_skips[3],
            (unsigned long long)nc_environment_skips[4],(unsigned long long)nc_environment_skips[5],(unsigned long long)nc_driver_skips);
    }
    return 1;
}
#undef NC_READ
#undef NC_WRITE
