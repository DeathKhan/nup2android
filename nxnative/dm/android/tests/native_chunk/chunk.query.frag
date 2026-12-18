#version 450
layout(set=2,binding=0) uniform U { vec4 v[256]; } u;
layout(set=0,binding=0,std430) readonly buffer Table { vec4 tint[]; } table;
layout(location=0) out vec4 color;
void main(){if((uint(gl_FragCoord.x)&1u)!=0u)discard;color=u.v[uint(gl_FragCoord.x)&255u]*table.tint[uint(gl_FragCoord.y)&255u];}
