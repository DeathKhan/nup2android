#!/usr/bin/env python3
"""adapt_shadow.py <ha_receive_shadow .frag from spirv-cross> <out.frag> [mode] : the 16-tap branch of Legends: Arceus's shadow mask shader (FS 3be95ee5087724c5), adaptive.
mode lod   : only texture(.., bias) -> textureLod(.., 0.0) on the 16 taps (the check that the shadow map has one level: the picture must not change)
mode adapt : (default) 4 of the 16 taps first; where their comparisons with the reference depth agree, the other 12 take the first tap's value (so every comparison
             of the original sum gives that same answer) and are not sampled; where they differ, all 16 are sampled as before. The sum's code is untouched.
Compile the result with glslangValidator -V and load it with DM_VK_SPV_DIR / DM_VK_SPV_ALT=1."""
import re, sys
src = open(sys.argv[1]).read().split("\n"); mode = sys.argv[3] if len(sys.argv) > 3 else "adapt"
# the else branch: from the "else" after the cascade test to its closing brace
i_if = next(i for i, l in enumerate(src) if re.match(r"\s+if \(\(int\(_\d+\) == 2\) \|\| \(int\(_\d+\) == 3\)\)", l))
i_else = next(i for i in range(i_if, len(src)) if src[i] == "    else")
i_end = next(i for i in range(i_else + 2, len(src)) if src[i] == "    }")
tap = re.compile(r"(\s+)float (_\d+) = texture\(fp_t_tcb_28, (mix\(_\d+, vec3\(0\.0\), isnan\(_\d+\)\)), float\(_\d+\)\)\.x;")
taps = [(i, tap.match(src[i])) for i in range(i_else, i_end) if tap.match(src[i])]
assert len(taps) == 16, len(taps)
ref = re.search(r"float (_\d+) = spvNMax\(0\.0, _\d+\);", src[i_else + 2]).group(1)
Z = lambda x: "((abs(%s) < 1.1754943508222875079687365372222e-38) ? 0.0 : %s)" % (x, x)
if mode == "lod":
    for i, m in taps: src[i] = "%sfloat %s = textureLod(fp_t_tcb_28, %s, 0.0).x;" % (m.group(1), m.group(2), m.group(3))
else:
    probes = [0, 5, 10, 15]; first = taps[probes[0]][1].group(2); ind = taps[0][1].group(1)
    for k, (i, m) in enumerate(taps):   # declarations stay where the taps were; the 4 probes sample at once
        src[i] = "%sfloat %s%s;" % (ind, m.group(2), " = textureLod(fp_t_tcb_28, %s, 0.0).x" % m.group(3) if k in probes else "")
    last = taps[-1][0]
    names = [taps[k][1].group(2) for k in probes]
    block = [ind + "bool ad_p0 = %s >= %s, ad_p1 = %s >= %s, ad_p2 = %s >= %s, ad_p3 = %s >= %s;" % (Z(ref), Z(names[0]), Z(ref), Z(names[1]), Z(ref), Z(names[2]), Z(ref), Z(names[3])),
             ind + "if (ad_p0 == ad_p1 && ad_p1 == ad_p2 && ad_p2 == ad_p3)", ind + "{"]
    block += [ind + "    %s = %s;" % (m.group(2), first) for k, (i, m) in enumerate(taps) if k not in probes]
    block += [ind + "}", ind + "else", ind + "{"]
    block += [ind + "    %s = textureLod(fp_t_tcb_28, %s, 0.0).x;" % (m.group(2), m.group(3)) for k, (i, m) in enumerate(taps) if k not in probes]
    block += [ind + "}"]
    src[last + 1:last + 1] = block
open(sys.argv[2], "w").write("\n".join(src))
print(mode, "ok: 16 taps, reference", ref)
