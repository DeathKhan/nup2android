#version 450
layout(location=0) in vec4 indexValue;
layout(set=1,binding=0) uniform U { vec4 v[256]; } u;
void main(){gl_Position=u.v[uint(indexValue.x)&255u];}
