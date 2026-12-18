#!/usr/bin/env python3
"""Actual registry + legacy FIFO ownership; backend/GPU work is modeled."""
import os
import hashlib
import json
import resource
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[5]
OUT = ROOT / "dist/native-host-test"
TEX = ROOT / "nxnative/dm/android/gfx_vk_tex.c"
HLE = ROOT / "nxnative/dm/gfx/nvn/hle_nvn.c"

def function(src, decl):
    start = src.index(decl)
    pos = src.index("{", start) + 1
    depth = 1
    while depth:
        depth += (src[pos] == "{") - (src[pos] == "}")
        pos += 1
    return src[start:pos]

tex, hle = TEX.read_text(), HLE.read_text()
decl = tex[tex.index("enum { TREG_OLD"):tex.index("static pthread_mutex_t g_rmu")]
history = tex[tex.index("static struct { uint64_t id, refs, sampler_seq, texture_seq; } *g_registry_jobs;"):tex.index("void mtl_reg_tex(")]
jobs = hle[hle.index("enum { JOB_SUBMIT, JOB_PRESENT, JOB_ARTIFACT }"):hle.index("static int nvn_async(void) {")]
actual = "\n".join([
    function(tex, "void mtl_reg_tex("),
    function(tex, "vkimg_t *vk_tex_by_id("),
    function(tex, "void mtl_reg_samp("),
    function(tex, "static const samp_par *samp_at(int sid, uint64_t seq) {"),
    function(tex, "static const samp_par *samp_job_at(int sid) {"),
])
queue = "\n".join(function(hle, d) for d in [
    "static void *replay_main(", "uint64_t nvn_jobs_queued(void) {",
    "uint64_t nvn_replaying_job(void) {", "static uint64_t job_push(",
    "static int job_wait(",
])
code = r"""
#define _GNU_SOURCE
#define __ANDROID__ 1
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <time.h>
#include <unistd.h>
#include <sys/wait.h>
#include "nvn_obj.h"
typedef uint64_t VkSampler;
typedef struct nvn_cmd_artifact nvn_cmd_artifact;
typedef struct { int unused; } vkimg_t;
#define VK_NULL_HANDLE 0
static int logical;
int nvn_logical_queues_on(void) { return logical; }
static int nvn_async(void) { return 1; }
uint64_t nvn_jobs_queued(void);
uint64_t nvn_replaying_job(void);
static uint64_t pins, snapshots, unpins;
void mtl_tex_snapshot(tex_t *a,const tex_t *b){*a=*b;pins++;snapshots++;}
void mtl_tex_unpin(uint64_t serial){assert(serial && pins);pins--;unpins++;}
static uint64_t *fatal_counter;static uint64_t fatal_value;
static int expect_fatal;
static void fatal(const char *fmt,...) {
    if (expect_fatal) { assert(!fatal_counter || *fatal_counter == fatal_value); _exit(77); }
    va_list ap;va_start(ap,fmt);vfprintf(stderr,fmt,ap);va_end(ap);abort();
}
#define die(...) fatal(__VA_ARGS__)
#define LOG(...) ((void)0)
#define VKLOG(...) ((void)0)
#define vk_tex_diag_registration(...) ((void)0)
DECL
static pthread_mutex_t g_rmu=PTHREAD_MUTEX_INITIALIZER;
static __thread treg_ver t_treg;
volatile int g_vk_samp_log;
static int fail_realloc;
static void *real_realloc(void *p,size_t n) { return realloc(p,n); }
static void *fixture_realloc(void *p,size_t n) { return fail_realloc ? NULL : real_realloc(p,n); }
#define realloc fixture_realloc
HISTORY
ACTUAL
JOBS
static uint64_t now_ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static uint64_t dm_nvn_frame_count(void){return 4;}
static void dm_perf_replay_thread(void){}
static _Atomic uint64_t g_nvn_ns;
static uint64_t fence;
static uint64_t mtl_last_fence(void){return fence;}
void mtl_set_frame(uint64_t n){assert(n==4);}
static void gfx_enter(void){}
static void gfx_leave(void){}
static void nvn_cmd_unref(const void *p){free((void *)p);}
static pthread_mutex_t gate_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv=PTHREAD_COND_INITIALIZER;
static int permits, entered, finished;
static uint64_t expected_tex[64],expected_samp[64],seen_tex[64],seen_samp[64];
static void consume_job(void){
    uint64_t id=nvn_replaying_job();assert(id&&id<64);
    pthread_mutex_lock(&gate_mu);entered++;pthread_cond_broadcast(&gate_cv);
    while(!permits)pthread_cond_wait(&gate_cv,&gate_mu);
    permits--;pthread_mutex_unlock(&gate_mu);
    uint64_t tx,sx;assert(vk_registry_snapshot(&tx,&sx));assert(sx==expected_samp[id]);
    const tex_t *t=NULL;assert(vk_tex_by_id(7,NULL,&t));
    seen_tex[id]=t->serial;assert(seen_tex[id]==expected_tex[id]);
    pthread_mutex_lock(&g_rmu);
    const samp_par *s=samp_job_at(3);assert(s);seen_samp[id]=(uint64_t)s->lod_min;
    pthread_mutex_unlock(&g_rmu);
    assert(seen_samp[id]==expected_samp[id]);
    // All CPU registry resolution finishes before commit. DQ/native GPU lifetime
    // is tested separately; this fixture models the backend completion boundary.
    fence++;pthread_mutex_lock(&gate_mu);finished++;pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_mu);
}
static void submit_now(NVNqueue *q,int n,const NVNcommandHandle *h,uint64_t frame,int artifacts){
    (void)q;(void)n;(void)h;(void)artifacts;assert(frame==4);consume_job();
}
uint64_t mtl_present(const tex_t *t,double p,const int crop[4]){
    (void)t;(void)p;(void)crop;consume_job();return fence;
}
QUEUE
static pthread_t worker;
void replay_start(void){assert(!pthread_create(&worker,NULL,replay_main,NULL));}
static void release_jobs(int n){
    pthread_mutex_lock(&gate_mu);permits+=n;pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_mu);
}
static void wait_entered(int n){
    pthread_mutex_lock(&gate_mu);while(entered<n)pthread_cond_wait(&gate_cv,&gate_mu);pthread_mutex_unlock(&gate_mu);
}
static void register_pair(uint64_t serial){
    tex_t t={0};t.serial=serial;t.d.width=t.d.height=t.d.depth=t.d.levels=1;
    t.d.target=1;t.d.format=0x25;t.L.size=4;
    mtl_reg_tex(7,&t,NULL);
    samp_par s={0};s.lod_min=(float)serial;mtl_reg_samp(3,&s);
}
static uint64_t enqueue(unsigned kind,uint64_t serial,uint64_t *ticket){
    uint64_t want=g_job_enq+1;expected_tex[want]=serial;expected_samp[want]=g_sregs;
    nvn_job j={.kind=(int)kind,.ticket=ticket};
    if(kind==JOB_ARTIFACT){j.n=1;j.h=calloc(1,sizeof *j.h);j.h[0]=(uintptr_t)malloc(8);}
    uint64_t id=job_push(j);assert(id==want);return id;
}
static void failure_case(int overflow){
    pid_t p=fork();assert(p>=0);
    if(!p){expect_fatal=1;uint64_t c=overflow?((UINT64_C(1)<<63)-1):g_job_enq;
        fatal_counter=&c;fatal_value=c;
        if(!overflow){g_registry_capjobs=g_registry_njobs;fail_realloc=1;}
        vk_registry_job_enqueue(&c);_exit(1);}
    int status;assert(waitpid(p,&status,0)==p&&WIFEXITED(status)&&WEXITSTATUS(status)==77);
}
static void *registration_thread(void *arg){register_pair((uintptr_t)arg);return NULL;}
int main(void){
    register_pair(1);uint64_t tx,sx;assert(vk_registry_snapshot(&tx,&sx)&&tx==1&&sx==1);
    uint64_t ticket=0,j1=enqueue(JOB_SUBMIT,1,NULL);wait_entered(1);
    assert(g_registry_njobs==1);
    register_pair(2);uint64_t j2=enqueue(JOB_ARTIFACT,2,NULL);
    register_pair(3);uint64_t j3=enqueue(JOB_PRESENT,3,&ticket);
    // More rewrites than the old bounded history can retain while earlier jobs wait.
    for(uint64_t v=4;v<24;v++)register_pair(v);
    assert(g_registry_njobs==3&&pins==3);
    assert(job_wait(j1,0)==-1);
    failure_case(0);failure_case(1);
    release_jobs(1);assert(job_wait(j1,~UINT64_C(0))==1);
    assert(seen_tex[j1]==1&&seen_samp[j1]==1);assert(g_registry_njobs==2&&pins==2);
    release_jobs(2);assert(job_wait(j3,~UINT64_C(0))>=0);
    assert(seen_tex[j2]==2&&seen_tex[j3]==3&&ticket);
    assert(!g_registry_njobs&&!pins&&!g_registry_history);
    // Re-enqueue after all predecessors retire: IDs stay monotonic and fresh.
    uint64_t j4=enqueue(JOB_SUBMIT,23,NULL);release_jobs(1);assert(job_wait(j4,~UINT64_C(0))>=0);
    assert(j4==j3+1&&!g_registry_njobs&&!pins);
    // A registration blocked behind the shared mutex belongs after the captured
    // enqueue boundary. Exercise the actual lock, not a mocked snapshot callback.
    pthread_mutex_lock(&g_rmu);pthread_t reg;assert(!pthread_create(&reg,NULL,registration_thread,(void *)(uintptr_t)24));
    pthread_mutex_unlock(&g_rmu);assert(!pthread_join(reg,NULL));
    uint64_t j5=enqueue(JOB_SUBMIT,24,NULL);register_pair(25);release_jobs(1);
    assert(job_wait(j5,~UINT64_C(0))>=0&&seen_tex[j5]==24&&!pins);
    // Inline/no-job consumers see current state, not the last worker's snapshot.
    assert(!nvn_replaying_job());assert(vk_registry_snapshot(&tx,&sx)&&tx==25&&sx==25);
    pthread_mutex_lock(&g_rmu);assert(samp_job_at(3)->lod_min==25);pthread_mutex_unlock(&g_rmu);
    assert(!g_registry_njobs&&snapshots==unpins);
    puts("registry FIFO: actual enqueue/replay/unpin, texture and sampler history, present/artifact, failure and monotonic identity PASS");
    // Worker is idle; process exit owns its static queue. No outstanding registry
    // pins survive the drain. The production worker has the same process lifetime.
    return 0;
}
"""
for name,value in [("DECL",decl),("HISTORY",history),("ACTUAL",actual),("JOBS",jobs),("QUEUE",queue)]:
    code=code.replace(name,value)
OUT.mkdir(parents=True,exist_ok=True)
c,exe=OUT/"registry-fifo.c",OUT/"registry-fifo"
c.write_text(code)
cmd=["cc","-std=gnu11","-O1","-g","-fsanitize=address,undefined","-fno-omit-frame-pointer","-pthread",
     "-I"+str(ROOT/"nxnative/dm/gfx/nvn"),"-I"+str(ROOT/"nxnative/dm/gfx/nvn/include"),str(c),"-o",str(exe)]
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
subprocess.run(cmd,check=True)
env=os.environ.copy();env["ASAN_OPTIONS"]="detect_leaks=0:abort_on_error=1"
r=subprocess.run([str(exe)],env=env,text=True,capture_output=True,timeout=30)
(OUT/"registry-fifo-asan.log").write_text(r.stdout+r.stderr)
print(r.stdout+r.stderr,end="")
if r.returncode: raise SystemExit(r.returncode)
controls = {
    "no-pin": ("uint64_t id = vk_registry_job_enqueue(&g_job_enq);", "uint64_t id = ++g_job_enq;"),
    "early-unpin": ("submit_now(j.q, j.n, (const NVNcommandHandle *)j.h, j.frame, j.kind == JOB_ARTIFACT);",
                    "vk_registry_job_unpin(id); submit_now(j.q, j.n, (const NVNcommandHandle *)j.h, j.frame, j.kind == JOB_ARTIFACT);"),
}
for name, (old, new) in controls.items():
    assert code.count(old) == 1
    nc, ne = OUT / ("registry-fifo-" + name + ".c"), OUT / ("registry-fifo-" + name)
    nc.write_text(code.replace(old, new))
    subprocess.run(cmd[:-3] + [str(nc), "-o", str(ne)], check=True)
    bad = subprocess.run([str(ne)],env=env,text=True,capture_output=True,timeout=30)
    (OUT/("registry-fifo-"+name+".log")).write_text(bad.stdout+bad.stderr)
    assert bad.returncode != 0 and "Assertion" in bad.stderr, (name,bad.returncode,bad.stderr)
    print("negative control rejected:", name)
manifest = {
    "status": "PASS",
    "sources": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in [TEX,HLE]},
    "negative_controls": list(controls),
    "scope": "Actual source registry and FIFO lifecycle; CPU backend completion and image pin callbacks modeled; no GPU execution",
    "leak_check": "disabled: production worker/static process-lifetime registries; explicit active-job/history/native-pin drain assertions",
}
(OUT/"registry-fifo-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
