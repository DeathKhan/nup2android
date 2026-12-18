#version 450
layout(set=2,binding=0) uniform CBUF {vec4 v[256];} cb;
layout(set=2,binding=1) uniform Driver {vec4 v[256];} drv;
layout(set=2,binding=2) readonly buffer Storage {vec4 v[];} sb;
layout(location=0)out vec4 color;
void main(){color=cb.v[0]+drv.v[0]+sb.v[0];}
