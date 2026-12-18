#version 450
// Direct-to-B10G11R11 spatial reconstruction for an explicitly audited sqrt-encoded RGB input / linear RGB output.
// Filtering precedes signed-square decoding. No neural residual, sharpening, exposure scale, or HDR clamp.
layout(set = 0, binding = 0) uniform sampler2D src;
layout(location = 0) in vec2 uv;
layout(location = 0) out vec4 outColor;
void main() {
    vec3 encoded = textureLod(src, uv, 0.0).rgb;
    outColor = vec4(encoded * abs(encoded), 1.0);
}
