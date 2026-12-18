#version 450
// Direct-to-B10G11R11 signed-square upscale that reproduces the compute + blit path bit for bit (DM_VK_UPSCALER_EXACT, upscale_square_vk.c).
// The compute path: p = the invocation's pixel, uv = (p + 0.5) / (w, h), textureLod, encoded * |encoded| stored to an RGBA16F image (rounded to half),
// then a 1:1 nearest blit to B10G11R11 (negatives to 0, rounded to 11/11/10-bit floats). Here: the same p from gl_FragCoord (pixel centres) and the same
// uv expression, then both roundings done in the shader, so the value written is already a B10G11R11 value and the attachment's own conversion keeps it.
// mode (push constant): bit 0 = half rounding toward zero (else to nearest even), bit 1 = 11/10-bit rounding toward zero (else to nearest even),
// bit 2 = half denormals flushed to zero, bit 3 = 11/10-bit denormals flushed to zero; mode 16: only the half rounding, by the hardware's conversion (packHalf2x16).
layout(set = 0, binding = 0) uniform sampler2D src;
layout(location = 0) out vec4 outColor;
layout(push_constant) uniform PC { uint w, h, mode; } pc;
// x rounded to a float with m mantissa bits, smallest normal exponent emin and largest finite value mx: exact arithmetic (power-of-two scaling, rounding of a
// float to an integer), so the result is the format's value as a float
float q(float x, int m, int emin, float mx, bool rtz, bool ftz) {
    float a = abs(x);
    if (!(a < 3.0e38)) return x;   // inf / nan as they are
    int e = int((floatBitsToUint(a) >> 23) & 0xffu) - 127;
    if (e < emin && ftz) return 0.0 * x;
    int ue = max(e, emin) - m;
    float y = ldexp(a, -ue);
    y = rtz ? trunc(y) : roundEven(y);
    float r = ldexp(y, ue);
    if (r > mx) r = rtz ? mx : uintBitsToFloat(0x7f800000u);
    return x < 0.0 ? -r : r;
}
void main() {
    uvec2 p = uvec2(gl_FragCoord.xy);
    vec2 uv = (vec2(p) + vec2(0.5)) / vec2(pc.w, pc.h);
    vec3 encoded = textureLod(src, uv, 0.0).rgb;
    vec3 v = encoded * abs(encoded);
    if ((pc.mode & 16u) != 0u) {   // mode 16: the half rounding by the hardware conversion (cov), the 11/10-bit one left to the attachment
        outColor = vec4(unpackHalf2x16(packHalf2x16(v.rg)), unpackHalf2x16(packHalf2x16(vec2(v.b, 1.0))));
        return;
    }
    bool r16 = (pc.mode & 1u) != 0u, r11 = (pc.mode & 2u) != 0u, f16 = (pc.mode & 4u) != 0u, f11 = (pc.mode & 8u) != 0u;
    v = vec3(q(v.r, 10, -14, 65504.0, r16, f16), q(v.g, 10, -14, 65504.0, r16, f16), q(v.b, 10, -14, 65504.0, r16, f16));
    v = max(v, vec3(0.0));
    v = vec3(q(v.r, 6, -14, 65024.0, r11, f11), q(v.g, 6, -14, 65024.0, r11, f11), q(v.b, 5, -14, 64512.0, r11, f11));
    outColor = vec4(v, 1.0);
}
