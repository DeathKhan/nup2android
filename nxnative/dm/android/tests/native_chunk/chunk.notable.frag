#version 450
layout(set=2,binding=0) uniform U { vec4 v[256]; } u;
layout(location=0) out vec4 color;
void main(){color=u.v[uint(gl_FragCoord.x)&255u];}
