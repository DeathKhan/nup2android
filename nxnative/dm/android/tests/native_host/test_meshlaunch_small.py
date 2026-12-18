#!/usr/bin/env python3
"""Execute actual meshlaunch GLSL bodies as lockstep C++ coroutines.

Every shader barrier suspends each invocation, so shared scan reads/writes retain
workgroup ordering. Compare all output words against the frozen original shader
and a separate serial launch-list oracle. This is algorithm validation, not GPU
timing or evidence about driver compilation. Build artifacts stay in repo dist.
"""
import argparse, hashlib, pathlib, re, shutil, subprocess
ROOT = pathlib.Path(__file__).resolve().parents[5]
SHADER = ROOT / "nxnative/dm/android/shaders/meshlaunch.comp"
BASELINE_SHA = "b53e53557aff753eee64913447b5e1d955d8f0d99a6c94fc3fb480ca5aaebf6c"
BASELINE = "#version 450\n// The mesh emulation's launch list (gfx_vk_exec.c mesh_draw, shader_meshwrap.py): after the task kernel ran, each task workgroup's payload word 1 says how many mesh workgroups it\n// launches. One workgroup of this kernel sums them (a prefix scan per 256 tasks), writes each mesh workgroup's {task, number among the task's launches} into the launch list from word\n// LAUNCH_HDR, and the header: words 0-2 the mesh dispatch's workgroup counts, 4-8 the indexed indirect draw's arguments (max_p * verts indices a mesh workgroup, one instance),\n// 3 the mesh workgroups (a packed kernel's dispatch at 0 is half of them, rounded up), 9 the total that did not fit (0 when all did), capped at cap mesh workgroups (the buffers the host sized). A task's launches are capped at 1024, as Metal's grid is\nlayout(local_size_x = 256) in;\nlayout(set = 0, binding = 0) readonly buffer Ctl { uint ctl[]; };        // ctl[1]: task workgroups\nlayout(set = 0, binding = 1) readonly buffer Task { uint taskout[]; };   // the task payloads, pay words each\nlayout(set = 0, binding = 2) writeonly buffer Launch { uint launch[]; };\nlayout(push_constant) uniform P { uint pay, cap, idx_per_wg, packed; } p;   // packed: the mesh kernel runs two workgroups a kernel workgroup (shader_meshpack.py)\nconst uint HDR = 16u, GROUP = 256u;\nshared uint cnt[GROUP];\nvoid main() {\n    uint T = ctl[1], lid = gl_LocalInvocationIndex, total = 0u;\n    for (uint t0 = 0u; t0 < T; t0 += GROUP) {\n        uint t = t0 + lid, n = t < T ? min(taskout[t * p.pay + 1u], 1024u) : 0u;\n        cnt[lid] = n; barrier();\n        for (uint s = 1u; s < GROUP; s <<= 1u) { uint v = lid >= s ? cnt[lid - s] : 0u; barrier(); cnt[lid] += v; barrier(); }   // inclusive scan\n        uint base = total + cnt[lid] - n;\n        for (uint k = 0u; k < n; k++) { uint m = base + k; if (m < p.cap) { launch[HDR + 2u * m] = t; launch[HDR + 2u * m + 1u] = k; } }\n        total += cnt[GROUP - 1u]; barrier();\n    }\n    if (lid == 0u) {\n        uint tot = min(total, p.cap);\n        launch[0] = p.packed != 0u ? (tot + 1u) / 2u : tot; launch[1] = 1u; launch[2] = 1u; launch[3] = tot;\n        launch[4] = tot * p.idx_per_wg; launch[5] = 1u; launch[6] = 0u; launch[7] = 0u; launch[8] = 0u;\n        launch[9] = total > p.cap ? total : 0u;\n    }\n}\n"

def kernel(source, name, specialization=None):
    assert "layout(local_size_x = 256)" in source
    consts = re.search(r"const uint HDR = .*?;", source).group()
    assert consts == "const uint HDR = 16u, GROUP = 256u;"
    body = source.split("void main() {", 1)[1].rsplit("}", 1)[0]
    body = body.replace("gl_LocalInvocationIndex", "thread_id")
    body = body.replace("barrier();", "co_yield 0;")
    if specialization is not None: body = f"const uint DM_SMALL_TASKS = {specialization}u;\n" + body
    return f"Fiber {name}(uint thread_id, const Params &p, Words &ctl, Words &taskout, Words &launch, Words &cnt) {{\n{body}\n}}\n"

CPP = r"""
#include <algorithm>
#include <array>
#include <coroutine>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>
using uint = uint32_t;
using std::min;
const uint HDR = 16u, GROUP = 256u;
struct Words {
    std::vector<uint> v;
    explicit Words(size_t n) : v(n) {}
    uint &operator[](size_t i) { return v.at(i); }
};
struct Params { uint pay, cap, idx_per_wg, packed; };
struct Fiber {
    struct promise_type {
        std::exception_ptr error;
        Fiber get_return_object() { return {std::coroutine_handle<promise_type>::from_promise(*this)}; }
        std::suspend_always initial_suspend() noexcept { return {}; }
        std::suspend_always final_suspend() noexcept { return {}; }
        std::suspend_always yield_value(int) noexcept { return {}; }
        void return_void() noexcept {}
        void unhandled_exception() noexcept { error = std::current_exception(); }
    };
    std::coroutine_handle<promise_type> h;
};
using Kernel = Fiber (*)(uint, const Params &, Words &, Words &, Words &, Words &);
uint run(Kernel fn, const Params &p, Words &ctl, Words &task, Words &output) {
    Words shared(GROUP);
    std::array<Fiber,GROUP> fibers;
    for(uint i=0;i<GROUP;i++) fibers[i]=fn(i,p,ctl,task,output,shared);
    uint stops=0;
    try {
        for(;;) {
            uint done=0;
            for(auto &f:fibers) {
                f.h.resume();
                if(f.h.promise().error) std::rethrow_exception(f.h.promise().error);
                done+=f.h.done();
            }
            if(done==GROUP) break;
            if(done) throw std::runtime_error("divergent workgroup barrier");
            if(++stops>10000) throw std::runtime_error("excess workgroup barriers");
        }
    } catch(...) { for(auto &f:fibers) f.h.destroy(); throw; }
    for(auto &f:fibers) f.h.destroy();
    return stops;
}
uint64_t cases=0, checks=0, selector_cases=0;
using VkPipeline = uint32_t;
static struct { VkPipeline launch=1, launch_small=2; } g_mesh_k;
/* SELECTOR */
void check(bool b,const char *what) { ++checks; if(!b) throw std::runtime_error(what); }
/* KERNELS */
void test(const std::vector<uint>&counts, uint cap, uint pay, uint idx, uint packed) {
    Params p{pay,cap,idx,packed};
    Words ctl(16), task(std::max<size_t>(2, counts.size()*pay)), reference(1), expected(1), candidate(1);
    ctl[1]=counts.size();
    uint total=0;
    for(size_t t=0;t<counts.size();t++) { task[t*pay+1]=counts[t]; total+=min(counts[t],1024u); }
    uint n=min(total,cap);
    expected.v.resize(HDR+size_t(n)*2+32);
    for(size_t i=0;i<expected.v.size();i++) expected[i]=0xa5a50000u^uint(i*53);
    reference.v=expected.v; candidate.v=expected.v;
    uint output=0;
    for(uint t=0;t<counts.size();t++) {
        for(uint k=0;k<min(counts[t],1024u);k++,output++) if(output<cap) {
            expected[HDR+2*output]=t; expected[HDR+2*output+1]=k;
        }
    }
    expected[0]=packed?(n+1)/2:n; expected[1]=1; expected[2]=1; expected[3]=n;
    expected[4]=n*idx; expected[5]=1; expected[6]=0; expected[7]=0; expected[8]=0;
    expected[9]=total>cap?total:0;
    uint old_bar=run(baseline_kernel,p,ctl,task,reference);
    Kernel selected=mesh_launch_pipeline(0,uint(counts.size()))==2?candidate_small_kernel:candidate_general_kernel;
    uint new_bar=run(selected,p,ctl,task,candidate);
    Words general(1); general.v.resize(expected.v.size());
    for(size_t i=0;i<general.v.size();i++)general[i]=0xa5a50000u^uint(i*53);
    uint general_bar=run(candidate_general_kernel,p,ctl,task,general);
    check(general.v==expected.v,"general specialization differs from ordered serial oracle");
    check(general_bar==old_bar,"general specialization changed barrier count");
    check(reference.v==expected.v,"original shader differs from serial oracle");
    check(candidate.v==expected.v,"candidate output differs from ordered serial oracle");
    check(candidate.v==reference.v,"candidate output differs from original shader");
    check(old_bar==18*((counts.size()+255)/256),"unexpected original barrier count");
    check(new_bar==(counts.size()<=4?0:old_bar),"unexpected candidate barrier count");
    ++cases;
}
void selector_test() {
    for(uint available:{0u,1u})for(uint count:{0u,1u,2u,3u,4u,5u,64u,UINT32_MAX})
        for(uint64_t indirect:{UINT64_C(0),UINT64_C(1),UINT64_C(0x100000000),UINT64_MAX})
            for(uint packed:{0u,1u}) {
                g_mesh_k.launch=1;g_mesh_k.launch_small=available?2:0;
                uint dispatch_groups=packed?(count/2+count%2):count;
                (void)dispatch_groups; // physical dispatch count must not select the launch algorithm
                check(mesh_launch_pipeline(indirect,count)==((available&&!indirect&&count<=4)?2u:1u),"unsafe host small-task selector");
                ++selector_cases;
            }
    g_mesh_k.launch=1;g_mesh_k.launch_small=2;
}
int main() {
    try {
        selector_test();
        const uint values[]={0,1,2,1023,1024,UINT32_MAX};
        for(uint T=0;T<=4;T++) {
            uint combos=1; for(uint t=0;t<T;t++) combos*=6;
            for(uint z=0;z<combos;z++) {
                std::vector<uint> counts(T); uint code=z,total=0;
                for(uint t=0;t<T;t++) { counts[t]=values[code%6];code/=6;total+=min(counts[t],1024u); }
                std::array<uint,8> caps{0,1,2,255,256,total?total-1:0,total,UINT32_MAX};
                for(uint cap:caps) for(uint packed:{0u,1u})
                    test(counts,cap,2+z%7,z%2?378u:UINT32_MAX,packed);
            }
        }
        std::mt19937 rng(0x8304u);
        for(uint T:{5u,31u,32u,63u,64u,255u,256u,257u,511u,512u,1024u,4096u}) {
            for(uint round=0;round<8;round++) {
                std::vector<uint> counts(T);
                for(uint &n:counts) n=(rng()%8==0)?UINT32_MAX:rng()%8;
                test(counts,round==0?0u:round==1?UINT32_MAX:rng()%4097,2+rng()%31,rng(),round%3);
            }
        }
        std::printf("PASS meshlaunch: %llu cases, %llu checks, %llu actual-selector cases; small T 18->0 barriers, general specialization identical\n",(unsigned long long)cases,(unsigned long long)checks,(unsigned long long)selector_cases);
        return 0;
    } catch(const std::exception &e) {
        std::fprintf(stderr,"FAIL at case %llu: %s\n",(unsigned long long)cases,e.what()); return 1;
    }
}
"""

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shader",type=pathlib.Path,default=SHADER)
    ap.add_argument("--sanitize",action="store_true")
    ap.add_argument("--negative-control",choices=["clamp","boundary","selector"])
    args=ap.parse_args()
    assert hashlib.sha256(BASELINE.encode()).hexdigest()==BASELINE_SHA
    free=shutil.disk_usage(ROOT).free
    if free<20*1024**3: raise SystemExit("less than20GiB free; refusing build")
    source=args.shader.read_text()
    if args.negative_control=="clamp":
        old="min(taskout[1u], 1024u)"; assert old in source; source=source.replace(old,"taskout[1u]",1)
    if args.negative_control=="boundary":
        old="m < end1 ? 1u"; assert old in source; source=source.replace(old,"m <= end1 ? 1u",1)
    exec_source=(ROOT/"nxnative/dm/android/gfx_vk_exec.c").read_text()
    marker="static VkPipeline mesh_launch_pipeline(uint64_t indirect, uint32_t ntask) {"
    start=exec_source.index(marker);end=exec_source.index("\n}",start)+2
    selector=exec_source[start:end]
    assert "VkPipeline launch_pipeline = mesh_launch_pipeline(d->ind, ntask);" in exec_source
    assert "mesh_helper(cb, launch_pipeline," in exec_source
    assert "cw[1] = ts ? ntask : nmesh;" in exec_source
    assert "layout(constant_id = 0) const uint DM_SMALL_TASKS = 0u;" in source
    if args.negative_control=="selector":
        assert "!indirect &&" in selector
        selector=selector.replace("!indirect &&", "(void(indirect), true) &&",1)
    code=CPP.replace("/* SELECTOR */",selector).replace("/* KERNELS */",kernel(BASELINE,"baseline_kernel")+kernel(source,"candidate_general_kernel",0)+kernel(source,"candidate_small_kernel",1))
    dst=ROOT/"dist/native-meshlaunch-test"; dst.mkdir(parents=True,exist_ok=True)
    tag="v2-"+(args.negative_control or "correct")
    if args.sanitize: tag+="-san"
    cpp=dst/(tag+".cc"); exe=dst/tag; cpp.write_text(code)
    flags=["-std=c++20","-O2","-g","-Wall","-Wextra","-Werror"]
    if args.sanitize: flags += ["-fsanitize=address,undefined","-fno-omit-frame-pointer"]
    subprocess.run(["c++",*flags,str(cpp),"-o",str(exe)],check=True)
    result=subprocess.run([str(exe)])
    if args.negative_control:
        if result.returncode==0: raise SystemExit("negative control unexpectedly passed")
        print("PASS negative control detected",args.negative_control)
    else: result.check_returncode()
    print("shader SHA256",hashlib.sha256(args.shader.read_bytes()).hexdigest())
    print("free bytes before/after",free,shutil.disk_usage(ROOT).free)
if __name__=="__main__": main()
