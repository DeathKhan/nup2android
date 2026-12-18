#!/usr/bin/env python3
"""Build/run the mixed dynamic storage descriptor regression with a host Turnip no-op DRM build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import statistics
import re

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--mesa-build", type=Path, required=True,
                help="Meson host Turnip build with compile_commands.json and freedreno DRM shim")
ap.add_argument("--benchmark",action="store_true",help="Run warmed ABBA CPU recording batches after semantic checks")
ap.add_argument("--vb-benchmark",action="store_true",help="Run VB singleton/batch ABBA CPU recording after semantic checks")
ap.add_argument("--cpu",type=int,help="Pin benchmark subprocesses to this allowed CPU (default: first allowed CPU)")
a = ap.parse_args()
if (a.benchmark or a.vb_benchmark) and hasattr(os,"sched_getaffinity"):
    allowed=os.sched_getaffinity(0);cpu=a.cpu if a.cpu is not None else min(allowed)
    if cpu not in allowed:ap.error("requested CPU is outside allowed affinity")
    os.sched_setaffinity(0,{cpu})
    print("Benchmark CPU affinity:",cpu)
build = a.mesa_build.expanduser().resolve()
source = Path(__file__).resolve().parent
output = source.parents[4] / "dist/native-storage-test"
output.mkdir(parents=True, exist_ok=True)
# Compile the production helper verbatim; no benchmark-only copy of its algorithm.
host_source=(source.parents[1]/"gfx_vk_exec.c").read_text()
start=host_source.index("static uint32_t vb_bind_runs(")
brace=host_source.index("{",start);depth=1;end=brace+1
while depth:
    depth += (host_source[end]=="{") - (host_source[end]=="}")
    end += 1
helper=host_source[start:end]+"\n"
(output/"vb_bind_runs_fixture.h").write_text(helper)
print("Production VB helper SHA256:",hashlib.sha256(helper.encode()).hexdigest())
entry = next(e for e in json.loads((build / "compile_commands.json").read_text())
             if e["file"].endswith("/tu_cmd_buffer.cc"))
driver_source = (Path(entry["directory"]) / entry["file"]).resolve()
mesa = driver_source.parents[3]
args = shlex.split(entry["command"])
args = args[:args.index("-MD")] + ["-c", str(source / "inspect_storage.cc"),
                                 "-o", str(output / "inspect.o")]
subprocess.run(args, cwd=build, check=True)
subprocess.run(["cc", "-g", "-O2", "-I" + str(output), "-I" + str(mesa / "include"), "-c",
                str(source / "native_storage.c"), "-o", str(output / "harness.o")], check=True)
subprocess.run(["c++", str(output / "harness.o"), str(output / "inspect.o"),
                "-l:libvulkan.so.1", "-ldl", "-o", str(output / "native-storage")], check=True)
for extension in ["vert", "frag"]:
    subprocess.run(["glslc",str(source/("storage."+extension)),"-o",str(output/("storage."+extension+".spv"))],check=True)
library=build/"src/freedreno/vulkan/libvulkan_freedreno.so"
env=os.environ.copy()
env.update(LD_PRELOAD=str(build/"src/freedreno/drm-shim/libfreedreno_noop_drm_shim.so"),FD_GPU_ID="830",VK_DRIVER_FILES=str(build/"src/freedreno/vulkan/freedreno_devenv_icd.x86_64.json"),VK_LOADER_LAYERS_DISABLE="~all~",MESA_SHADER_CACHE_DISABLE="true",TU_SO=str(library),TU_X_UBO_STATE="0",TU_X_PREAMBLE="0",TU_X_DRAWID_DESC="0",TU_X_DYN_SLOTS="16",TU_DEBUG="")
failed=0
for case in ["correct-order","wrong-order-control","wrong-vb-control"]:
    case_env=env.copy()
    if case=="wrong-order-control":case_env["STORAGE_BAD_ORDER"]="1"
    elif case=="wrong-vb-control":case_env["VB_BAD_SLOT"]="1"
    else:
        if a.benchmark:case_env["STORAGE_PERF"]="1"
        if a.vb_benchmark:case_env["VB_PERF"]="1"
    result=subprocess.run([str(output/"native-storage"),"-bench","1",str(output/"storage.vert.spv"),str(output/"storage.frag.spv")],env=case_env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    log=output/(case+".log");log.write_text(result.stdout)
    print(case,"exit",result.returncode,"log",log)
    for line in result.stdout.splitlines():
        if "storage model" in line or "FAIL" in line or line.startswith("record path=") or line.startswith("vertex "):print(line)
    if case=="correct-order" and a.benchmark and result.returncode==0:
        samples={}
        for line in result.stdout.splitlines():
            m=re.match(r"ABBA cycle=(\d+) slot=(\d+) path=(\S+) draws/CB=(\d+) stage-range=(\S+) batches=\d+ total-draws=\d+ cpu-ns/draw=([\d.]+) wall-ns/draw=([\d.]+)",line)
            if m:
                cycle,slot,path,count,st,cpu,wall=m.groups()
                samples.setdefault((count,st,path),[]).append(float(cpu))
        for (count,st) in sorted({(k[0],k[1]) for k in samples}):
            base=samples[(count,st,"canonical")];native=samples[(count,st,"offsets")]
            print(f"CPU-only draws/CB={count} stages={st}: canonical median {statistics.median(base):.2f} ns/draw range {min(base):.2f}-{max(base):.2f}; offsets median {statistics.median(native):.2f} range {min(native):.2f}-{max(native):.2f}; ratio {statistics.median(native)/statistics.median(base):.4f}")
    if case=="correct-order" and a.vb_benchmark and result.returncode==0:
        samples={}
        for line in result.stdout.splitlines():
            m=re.match(r"VB ABBA cycle=\d+ slot=\d+ path=(\S+) bindings=(\d+) sparse=(\d+) draws/CB=\d+ total-draws=\d+ cpu-ns/draw=([\d.]+)",line)
            if m:
                path,n,sparse,cpu=m.groups();samples.setdefault((n,sparse,path),[]).append(float(cpu))
        for n,sparse in sorted({(k[0],k[1]) for k in samples}):
            old=samples[(n,sparse,"singletons")];new=samples[(n,sparse,"batched")]
            print(f"VB CPU-only bindings={n} sparse={sparse}: singletons median {statistics.median(old):.2f} ns/draw range {min(old):.2f}-{max(old):.2f}; batched median {statistics.median(new):.2f} range {min(new):.2f}-{max(new):.2f}; ratio {statistics.median(new)/statistics.median(old):.4f}")
    expected_failure=case=="wrong-order-control"
    if case=="wrong-vb-control":
        failed += not (result.returncode == 1 and "FAIL VB" in result.stdout and "slot16" in result.stdout)
    elif expected_failure:
        failed += not (result.returncode == 1 and "canonical/native descriptor bytes differ" in result.stdout and "binding0 UBO" in result.stdout)
    else:
        failed += result.returncode != 0
print("Driver SHA256:",hashlib.sha256(library.read_bytes()).hexdigest())
raise SystemExit(bool(failed))
