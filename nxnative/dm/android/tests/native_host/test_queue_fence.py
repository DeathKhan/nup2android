#!/usr/bin/env python3
"""Check actual NVN queue-fence ownership through CPU replay and GPU completion.

The production fence helpers run unchanged. Backend completion (GPU plus CPU-visible completion effects) and external memory
readers are deterministic models; this is not GPU/pixel validation. An extracted
historical lagged-target negative control must expose premature buffer overwrite.
"""
from pathlib import Path
import argparse, os, re, subprocess

ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--cc",default=os.environ.get("CC","cc"))
args=ap.parse_args()
repo=Path(__file__).resolve().parents[5]
path="nxnative/dm/gfx/nvn/hle_nvn.c"
src=(repo/path).read_text()
# Freeze the historical source revision: future commits must not replace the negative control.
legacy_revision="6ad8873bfe8d76ff5629c827217e0b324af81220"
old=subprocess.check_output(["git","show",legacy_revision+":"+path],cwd=repo,text=True)
out=repo/"dist/native-host-test";out.mkdir(parents=True,exist_ok=True)

def fun(text,prefix):
    start=text.index(prefix)
    opening=text.index("{",start)
    depth=1;i=opening+1
    while depth:
        depth+=(text[i]=="{")-(text[i]=="}");i+=1
    return text[start:i]

prefixes=[
"static int nvn_async(void) {",
"static int job_wait(uint64_t id, uint64_t timeout_ns) {",
"static int nvn_jobs_wait_queued(uint64_t timeout_ns) {",
"static uint64_t nvn_fence_now(void) {",
"static int nvn_fence_wait(uint64_t f, uint64_t timeout_ns, int kind) {",
"NVN(nvnQueueFenceSync, void,",
"NVN(nvnSyncWait, NVNsyncWaitResult,"]
bodies="\n\n".join(fun(src,p) for p in prefixes)
legacy=fun(old,"static int nvn_fence_lag(void) {")+"\n"+fun(old,"static uint64_t nvn_fence_lagged(void) {")
legacy+="\n"+fun(old,"NVN(nvnQueueFenceSync, void,").replace("NVN(nvnQueueFenceSync,","NVN(legacy_queue_fence,",1)
assert "g_job_enq == g_pj[0] ? g_pj[1] : g_pj[0]" in legacy
assert "nvn_fence_lag" not in bodies
pre=r"""
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define NVN(name,ret,...) ret name(__VA_ARGS__)
#define NVN_LOGICAL_QUEUES 1
#define LOG(...) ((void)0)
#define SEQ(...) ((void)0)
enum {NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED=1,
      NVN_SYNC_WAIT_RESULT_CONDITION_SATISFIED=2,
      NVN_SYNC_WAIT_RESULT_TIMEOUT_EXPIRED=3};
typedef int NVNsyncCondition;
typedef int NVNsyncWaitResult;
typedef struct {int unused;} NVNqueue,queue_t;
typedef struct {uint32_t magic,fenced;uint64_t fence;} sync_t,NVNsync;
#define ASYNC_FENCE (1ull<<63)
enum {JOB_RING=4096};
static uint64_t g_job_enq,g_job_done,g_job_fence[JOB_RING],g_pj[2];
static pthread_mutex_t g_job_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_jobdone_cv=PTHREAD_COND_INITIALIZER;
static uint64_t g_tl_enq,g_tl_start,g_tl_end,g_tl_wret,g_tl_sum[4],g_tl_n,g_tl_jobs,g_tl_lastjob;
static _Atomic uint64_t g_sync_ns;
static _Atomic uint64_t gpu_done,last_commit,last_wait;
static _Atomic unsigned cpu_wait_entered,gpu_wait_entered,gpu_calls,acq_calls;
static pthread_mutex_t gpu_mu=PTHREAD_MUTEX_INITIALIZER,progress_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gpu_cv=PTHREAD_COND_INITIALIZER,progress_cv=PTHREAD_COND_INITIALIZER;
static int logical;
static unsigned logical_fences,logical_waits;
static uint64_t now_ns(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static int nvn_logical_queues_on(void){return logical;}
static void nvn_queue_fence(queue_t*q,sync_t*s){(void)q;logical_fences++;s->fenced=3;s->fence=77;}
static int nvn_sync_wait(const sync_t*s,uint64_t t){(void)t;assert(s->fenced==3&&s->fence==77);logical_waits++;return 1;}
static uint64_t mtl_last_fence(void){return atomic_load(&last_commit);}
static void mark(_Atomic unsigned *v){
 pthread_mutex_lock(&progress_mu);atomic_fetch_add(v,1);pthread_cond_broadcast(&progress_cv);pthread_mutex_unlock(&progress_mu);
}
static void await_mark(_Atomic unsigned *v){
 pthread_mutex_lock(&progress_mu);while(!atomic_load(v))pthread_cond_wait(&progress_cv,&progress_mu);pthread_mutex_unlock(&progress_mu);
}
static int modeled_mtl_wait(uint64_t f,uint64_t timeout){
 atomic_fetch_add(&gpu_calls,1);atomic_store(&last_wait,f);
 pthread_mutex_lock(&gpu_mu);
 if(atomic_load(&gpu_done)<f&&timeout){
   mark(&gpu_wait_entered);
   if(timeout==UINT64_MAX)while(atomic_load(&gpu_done)<f)pthread_cond_wait(&gpu_cv,&gpu_mu);
 }
 int ok=atomic_load(&gpu_done)>=f;pthread_mutex_unlock(&gpu_mu);return ok;
}
static int mtl_wait(uint64_t f,uint64_t t){return modeled_mtl_wait(f,t);}
static int mtl_wait_acq(uint64_t f,uint64_t t){atomic_fetch_add(&acq_calls,1);return modeled_mtl_wait(f,t);}
static int traced_timedwait(pthread_cond_t*c,pthread_mutex_t*m,const struct timespec*t){
 mark(&cpu_wait_entered);return pthread_cond_timedwait(c,m,t);
}
#define pthread_cond_timedwait traced_timedwait
"""
tests=r"""
#undef pthread_cond_timedwait
static void setup(uint64_t enq){
 g_job_enq=enq;g_job_done=10;g_job_fence[10]=100;g_pj[0]=10;g_pj[1]=8;
 atomic_store(&gpu_done,100);atomic_store(&last_commit,100);atomic_store(&gpu_calls,0);
 atomic_store(&cpu_wait_entered,0);atomic_store(&gpu_wait_entered,0);atomic_store(&acq_calls,0);
}
static void replay_complete(uint64_t id,uint64_t fence){
 pthread_mutex_lock(&g_job_mu);g_job_done=id;g_job_fence[id%JOB_RING]=fence;
 atomic_store(&last_commit,fence);pthread_cond_broadcast(&g_jobdone_cv);pthread_mutex_unlock(&g_job_mu);
}
static void gpu_complete(uint64_t fence){
 pthread_mutex_lock(&gpu_mu);atomic_store(&gpu_done,fence);pthread_cond_broadcast(&gpu_cv);pthread_mutex_unlock(&gpu_mu);
}
static _Atomic unsigned returned;
static NVNsync threaded_sync;
static void *waiter(void*unused){
 (void)unused;assert(nvnSyncWait(&threaded_sync,UINT64_MAX)==NVN_SYNC_WAIT_RESULT_CONDITION_SATISFIED);
 atomic_store(&returned,1);return NULL;
}
static void staged_ownership(void){
 // Enqueue a draw referring to guest-owned storage; do not copy the storage.
 uint32_t guest=0xabcddcba;const uint32_t *queued_address=&guest;
 setup(12);nvnQueueFenceSync(NULL,&threaded_sync,1,1);
 assert(threaded_sync.fence==(ASYNC_FENCE|12));
 pthread_t t;assert(!pthread_create(&t,NULL,waiter,NULL));
 await_mark(&cpu_wait_entered);assert(!atomic_load(&returned));
 uint32_t replay_read=*queued_address;assert(replay_read==0xabcddcba);
 replay_complete(12,120);
 await_mark(&gpu_wait_entered);assert(!atomic_load(&returned));
 uint32_t gpu_read=*queued_address;assert(gpu_read==0xabcddcba);
 gpu_complete(120);assert(!pthread_join(t,NULL));assert(atomic_load(&returned));
 // Only a successful sync permits this legal application-side reuse.
 guest=0x11223344;assert(replay_read==0xabcddcba&&gpu_read==0xabcddcba);
 assert(atomic_load(&last_wait)==120);
 puts("PASS: actual SyncWait blocks through CPU replay and GPU completion before guest overwrite");
}
static void poll_and_boundaries(void){
 NVNsync s={0};assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_TIMEOUT_EXPIRED);
 for(int after=0;after<2;after++)for(int condition=0;condition<2;condition++){
  setup(after?13:12);if(after){g_pj[1]=10;g_pj[0]=13;}
  nvnQueueFenceSync(NULL,&s,condition,1);
  assert(s.fenced==1&&s.fence==(ASYNC_FENCE|g_job_enq));
  assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_TIMEOUT_EXPIRED);
  assert(!atomic_load(&gpu_calls)); // never consult a previous GPU fence before replay
  assert(nvnSyncWait(&s,1000000)==NVN_SYNC_WAIT_RESULT_TIMEOUT_EXPIRED);
  assert(!atomic_load(&gpu_calls));
  replay_complete(g_job_enq,130);
  assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_TIMEOUT_EXPIRED);
  gpu_complete(130);assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED);
 }
 // Newer submissions cannot retarget an already issued fence.
 setup(12);nvnQueueFenceSync(NULL,&s,1,0);g_job_enq=14;replay_complete(12,120);gpu_complete(120);
 assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED);
 // An overwritten ring slot uses the latest complete fence conservatively.
 g_job_done=12+JOB_RING;g_job_enq=g_job_done;g_job_fence[12]=9999;atomic_store(&last_commit,500);gpu_complete(500);
 assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED&&atomic_load(&last_wait)==500);
 s.fenced=2;assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED&&atomic_load(&acq_calls));
 puts("PASS: before/after-present targets, timeout stages, captured target, ring rollover, acquire dispatch");
}
static int old_negative(void){
 for(int after=0;after<2;after++){
  uint32_t guest=0xabcddcba;const uint32_t*queued_address=&guest;NVNsync s={0};
  setup(after?13:12);if(after){g_pj[0]=13;g_pj[1]=10;}
  legacy_queue_fence(NULL,&s,1,0);
  assert(s.fence==(ASYNC_FENCE|10));
  assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED);
  guest=0x11223344; // application legally reuses after the falsely successful wait
  uint32_t observed=*queued_address;
  if(observed!=0xabcddcba)fprintf(stderr,"EXPECTED FAILURE: old lag target after_present=%d released guest bytes before job%llu replay; reader observed %#x instead of %#x\n",after,(unsigned long long)g_job_enq,observed,0xabcddcba);
  else return 0;
 }
 return 3;
}
int main(int argc,char**argv){
 setenv("DM_NVN_FENCE_LAG","1",1); // stale production environment cannot re-enable lag
 const char*mode=argc>1?argv[1]:"async";
 logical=!strcmp(mode,"logical");setenv("DM_NVN_ASYNC",!strcmp(mode,"sync")?"0":"1",1);
 if(!strcmp(mode,"negative"))return old_negative();
 if(logical){
  NVNsync s={0};nvnQueueFenceSync(NULL,&s,0,1);
  assert(logical_fences==1&&s.fenced==3&&s.fence==77);
  assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED&&logical_waits==1&&!atomic_load(&gpu_calls));
  puts("PASS: logical queue dispatch retained");return 0;
 }
 if(!strcmp(mode,"sync")){
  NVNsync s={0};setup(12);atomic_store(&last_commit,140);nvnQueueFenceSync(NULL,&s,1,0);
  assert(s.fence==140);assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_TIMEOUT_EXPIRED);
  gpu_complete(140);assert(nvnSyncWait(&s,0)==NVN_SYNC_WAIT_RESULT_ALREADY_SIGNALED);
  puts("PASS: synchronous backend fence retained with stale lag environment");return 0;
 }
 staged_ownership();poll_and_boundaries();
 puts("PASS: stale DM_NVN_FENCE_LAG=1 does not weaken current queue fence");return 0;
}
"""
c=out/"queue-fence-source.c";exe=out/"queue-fence-source"
c.write_text(pre+"\n"+bodies+"\n"+legacy+"\n"+tests)
subprocess.run([args.cc,"-std=c11","-O1","-g","-fsanitize=address,undefined",
 "-fno-omit-frame-pointer","-pthread",str(c),"-o",str(exe)],check=True)
env=dict(os.environ,ASAN_OPTIONS="detect_leaks=1:abort_on_error=1",UBSAN_OPTIONS="halt_on_error=1")
lines=[]
for mode in ("async","sync","logical","negative"):
 r=subprocess.run([str(exe),mode],text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,timeout=20)
 print(r.stdout,end="");lines.append(f"MODE {mode} EXIT {r.returncode}\n"+r.stdout)
 expected=3 if mode=="negative" else 0
 if r.returncode!=expected:raise SystemExit(f"{mode}: expected {expected}, got {r.returncode}")
(out/"queue-fence-asan.log").write_text("\n".join(lines))
print("PASS: actual-source queue fence ASan/UBSan; historical lag negative control failed as required")
