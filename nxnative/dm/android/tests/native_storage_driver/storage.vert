#version 450
layout(location=0) in vec4 position;
layout(set=1,binding=0) uniform CBUF {vec4 v[256];} cb;
layout(set=1,binding=1) uniform Driver {vec4 v[256];} drv;
layout(set=1,binding=2) readonly buffer Storage {vec4 v[];} sb;
void main(){gl_Position=position+cb.v[0]+drv.v[0]+sb.v[0];}
