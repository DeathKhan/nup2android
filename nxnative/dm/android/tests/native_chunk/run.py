#!/usr/bin/env python3
"""Build/run the native chunk PM4 regression with a host Turnip no-op DRM build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--mesa-build", type=Path, required=True,
                help="Meson host Turnip build with compile_commands.json and freedreno DRM shim")
a = ap.parse_args()
build = a.mesa_build.expanduser().resolve()
source = Path(__file__).resolve().parent
output = source.parents[4] / "dist/native-chunk-test"
output.mkdir(parents=True, exist_ok=True)
entry = next(e for e in json.loads((build / "compile_commands.json").read_text())
             if e["file"].endswith("/tu_cmd_buffer.cc"))
driver_source = (Path(entry["directory"]) / entry["file"]).resolve()
mesa = driver_source.parents[3]
args = shlex.split(entry["command"])
args = args[:args.index("-MD")] + ["-c", str(source / "inspect_chunk.cc"),
                                 "-o", str(output / "inspect.o")]
subprocess.run(args, cwd=build, check=True)
subprocess.run(["cc", "-g", "-O0", "-I" + str(mesa / "include"), "-c",
                str(source / "native_chunk.c"), "-o", str(output / "harness.o")], check=True)
subprocess.run(["c++", str(output / "harness.o"), str(output / "inspect.o"),
                "-l:libvulkan.so.1", "-ldl", "-o", str(output / "native-chunk")], check=True)
for extension in ["vert", "frag", "notable.frag", "query.frag"]:
    subprocess.run(["glslc", str(source / ("chunk." + extension)),
                    "-o", str(output / ("chunk." + extension + ".spv"))], check=True)
library = build / "src/freedreno/vulkan/libvulkan_freedreno.so"
env = os.environ.copy()
env.update(LD_PRELOAD=str(build / "src/freedreno/drm-shim/libfreedreno_noop_drm_shim.so"),
           FD_GPU_ID="830",
           VK_DRIVER_FILES=str(build / "src/freedreno/vulkan/freedreno_devenv_icd.x86_64.json"),
           VK_LOADER_LAYERS_DISABLE="~all~", MESA_SHADER_CACHE_DISABLE="true",
           NIR_DEBUG="validate_ssa_dominance", TU_SO=str(library),
           TU_X_UBO_STATE="0", TU_X_PREAMBLE="0", TU_DEBUG="sysmem")
failed = 0
for case, variant in [("required-table","frag"),("no-table","notable.frag"),("not-sysmem","frag"),("occlusion","query.frag")]:
    run_env=env.copy()
    run_env.pop("CHUNK_EXPECT_UNSUPPORTED",None)
    run_env.pop("CHUNK_QUERY",None)
    if case=="occlusion":run_env["CHUNK_QUERY"]="1"
    if case=="not-sysmem":run_env.update(TU_DEBUG="",CHUNK_EXPECT_UNSUPPORTED="1")
    result = subprocess.run([str(output / "native-chunk"), "-bench", "1",
                             str(output / "chunk.vert.spv"),
                             str(output / ("chunk." + variant + ".spv"))],
                            env=run_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log = output / ("native-chunk-" + case + ".log")
    log.write_text(result.stdout)
    print(case, "exit", result.returncode, "log", log)
    for line in result.stdout.splitlines():
        if any(term in line for term in ["chunk end", "hot ", "chunk model", "FAIL",
                                         "bad packet", "refused", "unresolved", "query model"]):
            print(line)
    failed += result.returncode != 0
print("Driver SHA256:", hashlib.sha256(library.read_bytes()).hexdigest())
raise SystemExit(bool(failed))

