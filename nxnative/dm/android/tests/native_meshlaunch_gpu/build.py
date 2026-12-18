#!/usr/bin/env python3
"""Build the standalone Android GPU helper regression. Does not access a device."""
import argparse, hashlib, json, shutil, struct, subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def run(cmd):print("+", " ".join(map(str,cmd)),flush=True);subprocess.run(list(map(str,cmd)),check=True)
def extract(s,name,ret="void"):
 start=s.index("static "+ret+" "+name+"(")
 op=s.index("{",start);level=1;i=op+1
 while level:
  if s[i]=="{":level+=1
  elif s[i]=="}":level-=1
  i+=1
 return s[start:i]
def main():
 a=argparse.ArgumentParser(description=__doc__)
 a.add_argument("--baseline",type=Path,required=True)
 a.add_argument("--mesa",type=Path,required=True)
 a.add_argument("--ndk",type=Path,default=Path.home()/".config/nx2android/toolchains/android-ndk-r27c")
 a.add_argument("--driver",type=Path)
 a=a.parse_args()
 out=ROOT/"dist/native-meshlaunch-test";out.mkdir(parents=True,exist_ok=True)
 candidate=HERE.parents[1]/"shaders/meshlaunch.comp"
 driver=a.driver or a.mesa/"dist/android/src/freedreno/vulkan/libvulkan_freedreno.so"
 assert candidate.is_file(),candidate
 assert sha(a.baseline)=="b53e53557aff753eee64913447b5e1d955d8f0d99a6c94fc3fb480ca5aaebf6c","wrong baseline"
 assert sha(driver)=="6cf63b3c8eb286b9c3929f6bea40cff5daad36122c06003a8dbcad7b7988a5bd","different driver needs explicit review"
 glslc=a.ndk/"shader-tools/linux-x86_64/glslc"
 cc=a.ndk/"toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android35-clang"
 commands=[];files={}
 header=["#include <stdint.h>"]
 for name,path in [("baseline",a.baseline),("candidate",candidate)]:
  spv=out/f"gpu-v2-{name}.spv"
  cmd=[glslc,"--target-env=vulkan1.1","-O",path,"-o",spv];commands.append(list(map(str,cmd)));run(cmd)
  val=shutil.which("spirv-val")
  if val:run([val,"--target-env","vulkan1.1",spv])
  data=spv.read_bytes();words=struct.unpack("<%dI"%(len(data)//4),data)
  header.append(f"static const uint32_t gpu_{name}_spv[]={{"+",".join(hex(w) for w in words)+"};")
  header.append(f'#define GPU_{name.upper()}_SHA "{sha(path)}"')
  files[name]={"source":str(path),"sha256":sha(path),"spv_sha256":sha(spv),"spv_bytes":len(data)}
 execfile=HERE.parents[1]/"gfx_vk_exec.c"
 bar=extract(execfile.read_text(),"mesh_bar")
 selector=extract(execfile.read_text(),"mesh_launch_pipeline","VkPipeline")
 (out/"gpu-v2-selector.inc").write_text(selector+"\n")
 barsha=hashlib.sha256(bar.encode()).hexdigest()
 header += [f'#define GPU_DRIVER_SHA "{sha(driver)}"',f'#define GPU_BARRIER_SHA "{barsha}"']
 (out/"gpu-v2-shaders.h").write_text("\n".join(header)+"\n")
 includes=["-I"+str(a.mesa/"include"),"-I"+str(a.mesa/"include/android_stub"),"-I"+str(out)]
 common=["-std=gnu11","-O2","-g","-Wall","-Wextra","-Werror","-Wno-misleading-indentation",*includes,HERE/"gpu_meshlaunch.c","-ldl"]
 binary=out/"gpu-v2-meshlaunch-android"
 cmd=[cc,*common,"-o",binary];commands.append(list(map(str,cmd)));run(cmd)
 # Native build executes only the scalar oracle self-test, never opens a driver.
 host=out/"gpu-v2-meshlaunch-host"
 cmd=["cc",*common,"-o",host];commands.append(list(map(str,cmd)));run(cmd);run([host,"--self-test"])
 manifest={"protocol":"v2, constant0 uint32: general0 for all T, small1 only direct bound T<=4", "fixture_sha256":sha(HERE/"gpu_meshlaunch.c"),"builder_sha256":sha(Path(__file__)),
  "files":files,"driver":{"path":str(driver),"sha256":sha(driver)},
  "production_mesh_bar_sha256":barsha,"production_selector_sha256":hashlib.sha256(selector.encode()).hexdigest(),"production_exec_sha256":sha(execfile),
  "binary":{"path":str(binary),"sha256":sha(binary)},"commands":commands,
  "limits":"Build and scalar oracle only. Actual GPU correctness/timestamps require authorized device execution; no game gain inferred."}
 (out/"gpu-v2-build-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
 print("READY",binary,"sha256",sha(binary))
if __name__=="__main__":main()

