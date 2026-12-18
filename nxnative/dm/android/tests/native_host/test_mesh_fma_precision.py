#!/usr/bin/env python3
"""Actual wrapper + runtime compatibility pass; no Vulkan device required.
Outputs remain in this worktree's dist/mesh-fma-precision. Optional --bundle
checks the installed game's original bundle without modifying it.
"""
import argparse, ctypes, hashlib, json, os, pathlib, struct, subprocess, sys
ROOT = pathlib.Path(__file__).resolve().parents[5]
ANDROID = ROOT / 'nxnative/dm/android'
OUT = ROOT / 'dist/mesh-fma-precision'
sys.path[:0] = [str(ANDROID/'tools'),str(ROOT/'nxnative/dm/gfx/tools')]
from shader_meshwrap import _Mod, no_contraction, FLOAT_ARITH
from dmsv import Bundle

def run(args, **kw):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
def ins(data):
    w = struct.unpack('<%dI'%(len(data)//4),data); i=5; out=[]
    while i<len(w):
        n=w[i]>>16; assert n and i+n<=len(w);out.append((w[i]&65535,w[i+1:i+n]));i+=n
    return out

def main():
    global OUT
    ap=argparse.ArgumentParser();ap.add_argument('--bundle');ap.add_argument('--negative', choices=['runtime','wrapper']);a=ap.parse_args()
    if a.negative:OUT=OUT/('negative-'+a.negative)
    OUT.mkdir(parents=True,exist_ok=True)
    header=ANDROID/'gfx_vk_mesh_precision.h'
    # Compile the production helper itself; ASan/UBSan runs malformed/idempotent
    # ownership cases in the separate native executable below.
    code='#include "'+str(header)+'"\nint patch(const uint32_t*w,uint32_t n,uint32_t**o,uint32_t*m){return spv_mesh_fma_precise(w,n,o,m);}\nvoid release(void*p){free(p);}\n'
    if a.negative=='runtime':
        broken=OUT/'negative.h';broken.write_text(header.read_text().replace('w[i + 4] != 50','w[i + 4] != 51'));code=code.replace(str(header),str(broken))
    (OUT/'bridge.c').write_text(code)
    run(['cc','-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',str(OUT/'bridge.c'),'-o',str(OUT/'bridge.so')])
    lib=ctypes.CDLL(str(OUT/'bridge.so'));U=ctypes.c_uint32;P=ctypes.POINTER(U)
    lib.patch.argtypes=[P,U,ctypes.POINTER(P),ctypes.POINTER(U)];lib.patch.restype=ctypes.c_int;lib.release.argtypes=[ctypes.c_void_p]
    def patch(data):
        array=(U*(len(data)//4)).from_buffer_copy(data);original=bytes(array);ptr=P();n=U()
        k=lib.patch(array,len(array),ctypes.byref(ptr),ctypes.byref(n));assert bytes(array)==original,'original modified'
        if k<0:assert not ptr;return k,data
        result=ctypes.string_at(ptr,n.value*4) if ptr else data
        if ptr:lib.release(ptr)
        return k,result
    asm='''OpCapability Shader
%g = OpExtInstImport "GLSL.std.450"
OpMemoryModel Logical GLSL450
OpEntryPoint GLCompute %main "main"
OpExecutionMode %main LocalSize 1 1 1
OpDecorate %old NoContraction
%void = OpTypeVoid
%float = OpTypeFloat 32
%fn = OpTypeFunction %void
%one = OpConstant %float 1
%main = OpFunction %void None %fn
%entry = OpLabel
%old = OpExtInst %float %g Fma %one %one %one
%new = OpExtInst %float %g Fma %one %one %one
%mul = OpFMul %float %old %new
OpReturn
OpFunctionEnd
'''
    original=OUT/'synthetic-original.spv';run(['spirv-as','--target-env','spv1.3','-o',str(original)],input=asm.encode());data=original.read_bytes()
    k,fixed=patch(data);assert k==1,'missing runtime Fma decoration';assert patch(fixed)==(0,fixed)
    out=OUT/'synthetic-fixed.spv';out.write_bytes(fixed);run(['spirv-val','--target-env','vulkan1.1',str(out)])
    # Removing only the added decoration recovers every original byte/order.
    before=ins(data);after=ins(fixed);added=[v for v in after if v not in before];assert len(added)==1 and added[0][0]==71 and added[0][1][1]==42
    assert [v for v in after if v not in added]==before
    model=_Mod(data)
    if a.negative=='wrapper':
        # Historical implementation: only core arithmetic, never GLSL Fma.
        for op,args in model.ins:
            if op in FLOAT_ARITH:model.decorate(args[1],42)
    else:assert no_contraction(model)==2
    wrapped=model.bytes();wi=ins(wrapped);precise={x[0] for op,x in wi if op==71 and x[1]==42};fm={x[1] for op,x in wi if op==12 and x[3]==50}
    assert fm<=precise,'wrapper left explicit Fma weak';assert no_contraction(_Mod(wrapped))==0
    out=OUT/'synthetic-wrapper.spv';out.write_bytes(wrapped);run(['spirv-val','--target-env','vulkan1.1',str(out)])
    # Different instruction set with opcode50 must not be mistaken for GLSL Fma.
    foreign=data.replace(b'GLSL.std.450',b'NotGLSL.450!');assert patch(foreign)==(0,foreign)
    # Zero length/truncated instruction and out-of-bound Fma result IDs refuse.
    words=list(struct.unpack('<%dI'%(len(data)//4),data));bad=words[:];bad[5]=0
    assert patch(struct.pack('<%dI'%len(bad),*bad))[0]<0
    bad=words[:-1];assert patch(struct.pack('<%dI'%len(bad),*bad))[0]==1 # missing return/end validity is validator's job
    i=5
    while i<len(words):
        n=words[i]>>16
        if (words[i]&65535)==12:
            bad=words[:];bad[i+2]=words[3];assert patch(struct.pack('<%dI'%len(bad),*bad))[0]<0;break
        i+=n
    # Sanitized production helper: reads/ownership/idempotence + malformed length.
    san=r'''#include <assert.h>
#include <stdio.h>
#include "HEADER"
int main(int c,char**v){assert(c==2);FILE*f=fopen(v[1],"rb");assert(f);fseek(f,0,SEEK_END);long z=ftell(f);rewind(f);uint32_t*w=malloc(z),*o=NULL,*q=NULL,n=0,m=0;assert(fread(w,1,z,f)==(size_t)z);fclose(f);assert(spv_mesh_fma_precise(w,z/4,&o,&n)==1);assert(spv_mesh_fma_precise(o,n,&q,&m)==0&&!q);w[5]=0;assert(spv_mesh_fma_precise(w,z/4,&q,&m)==-1&&!q);free(o);free(w);puts("sanitized helper PASS");}
'''.replace('HEADER',str(header))
    (OUT/'san.c').write_text(san);run(['cc','-O1','-g','-fsanitize=address,undefined','-fno-omit-frame-pointer','-Wall','-Wextra','-Werror',str(OUT/'san.c'),'-o',str(OUT/'san')]);run([str(OUT/'san'),str(original)])
    result={'synthetic':'PASS','sanitizers':'PASS','helper_sha256':hashlib.sha256(header.read_bytes()).hexdigest(),'bundle':None}
    if a.bundle:
        count=total=valid=oldinvalid=0;examples={}
        with Bundle(a.bundle) as b:
            for e in b.entries:
                if e[1]!=7:continue
                data=b.spv(e);k,fixed=patch(data);assert k>=0
                assert patch(fixed)==(0,fixed)
                bi=ins(data);ai=ins(fixed);precise={x[0] for op,x in ai if op==71 and x[1]==42}
                glsl={x[0] for op,x in ai if op==11 and struct.pack('<%dI'%(len(x)-1),*x[1:]).split(b'\0')[0]==b'GLSL.std.450'}
                fma={x[1] for op,x in ai if op==12 and x[2] in glsl and x[3]==50};assert fma<=precise
                bis=set(bi);decs={v for v in ai if v not in bis};assert all(op==71 and x[1]==42 for op,x in decs);assert [v for v in ai if v not in decs]==bi
                # Corrected wrapper on the old module must agree with runtime IDs.
                m=_Mod(data);no_contraction(m);mi=ins(m.bytes());assert {x[0] for op,x in mi if op==71 and x[1]==42}==precise
                key='%016x'%e[0];out=OUT/'validate.spv';out.write_bytes(fixed)
                p=subprocess.run(['spirv-val','--target-env','vulkan1.1',str(out)],capture_output=True)
                if p.returncode:
                    out.write_bytes(data);base=subprocess.run(['spirv-val','--target-env','vulkan1.1',str(out)],capture_output=True)
                    assert base.returncode and base.stderr==p.stderr, (key,p.stderr.decode());oldinvalid+=1
                else:valid+=1
                count+=1;total+=k
                if key in ('65a079a285d693a0','eb021183bf9b0092'):examples[key]=k
        result['bundle']={'mesh_modules':count,'added_fma':total,'valid':valid,'unchanged_baseline_validation_errors':oldinvalid,'examples':examples}
    (OUT/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
