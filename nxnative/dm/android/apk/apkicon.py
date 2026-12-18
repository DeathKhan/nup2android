#!/usr/bin/env python3
"""apkicon.py <in.apk> <out.apk> <key.json> --art <image> [--shown-dp 72] [--label NAME]: an installed port's APK with a new icon (the art as the plain icon, and as an
adaptive icon: the art at --shown-dp of the 108 dp layer over a softly blurred copy filling it) and/or a new app name, signed again with the same key (installs over the
app and keeps its saves). Every other entry is kept as it is (apkdriver.rebuild)."""
import argparse, io, json, struct, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from apkdriver import rebuild, KEEP
from apksign import build_zip, sign_v2
from PIL import Image, ImageFilter

LAYER = 432   # 108 dp at 4 px a dp, as porter/pipeline.py writes the layers

def png(img):
    b = io.BytesIO(); img.save(b, "PNG", optimize=True); return b.getvalue()

def icons(art_path, shown_dp):
    art = Image.open(art_path).convert("RGB"); shown = round(shown_dp * 4)
    plain = art.resize((256, 256), Image.LANCZOS)
    bg = art.resize((LAYER, LAYER), Image.LANCZOS).filter(ImageFilter.GaussianBlur(10))
    fg = Image.new("RGBA", (LAYER, LAYER)); fg.paste(art.resize((shown, shown), Image.LANCZOS), ((LAYER - shown) // 2,) * 2)
    return {"res/drawable-nodpi-v4/icon.png": png(plain), "res/drawable-nodpi-v4/icon_fg.png": png(fg), "res/drawable-nodpi-v4/icon_bg.png": png(bg)}

def relabel(axml, old, new):
    """the binary manifest with string `old` of its UTF-16 string pool replaced by `new` (the string pool rebuilt, the document size fixed)"""
    t, hs, size = struct.unpack_from("<HHI", axml, 0); assert t == 0x0003 and size == len(axml), "not a binary XML document"
    p = hs; pt, phs, psize, n, styles, flags, sstart, ystart = struct.unpack_from("<HHIIIIII", axml, p)
    assert pt == 0x0001 and styles == 0 and not flags & 0x100, "string pool: styled or UTF-8"
    offs = struct.unpack_from(f"<{n}I", axml, p + phs); base = p + sstart; strs = []
    for o in offs:
        ln = struct.unpack_from("<H", axml, base + o)[0]; strs.append(axml[base + o + 2: base + o + 2 + 2 * ln].decode("utf-16-le"))
    hits = [i for i, s in enumerate(strs) if s == old]
    if len(hits) != 1: raise SystemExit(f"label {old!r}: {len(hits)} matches in the manifest's strings")
    strs[hits[0]] = new
    data, no = b"", []
    for s in strs:
        no.append(len(data)); u = s.encode("utf-16-le"); data += struct.pack("<H", len(s)) + u + b"\0\0"
    data += b"\0" * (-len(data) % 4)
    body = b"".join(struct.pack("<I", o) for o in no) + data
    pool = struct.pack("<HHIIIIII", 0x0001, 28, 28 + len(body), n, 0, flags, 28 + 4 * n, 0) + body
    rest = axml[p + psize:]
    out = struct.pack("<HHI", 0x0003, hs, hs + len(pool) + len(rest)) + pool + rest
    return out, strs

def label_of(axml):
    _, hs, _ = struct.unpack_from("<HHI", axml, 0); p = hs
    _, phs, _, n, _, _, sstart, _ = struct.unpack_from("<HHIIIIII", axml, p)
    offs = struct.unpack_from(f"<{n}I", axml, p + phs); base = p + sstart
    return [axml[base + o + 2: base + o + 2 + 2 * struct.unpack_from("<H", axml, base + o)[0]].decode("utf-16-le") for o in offs]

def main():
    a = argparse.ArgumentParser(); a.add_argument("src"); a.add_argument("out"); a.add_argument("key")
    a.add_argument("--art", required=True); a.add_argument("--shown-dp", type=float, default=72); a.add_argument("--label"); a.add_argument("--old-label")
    a = a.parse_args()
    entries, _, _ = rebuild(a.src, KEEP)
    new = icons(a.art, a.shown_dp); names = {e for e, _, _ in entries}
    missing = [k for k in new if k not in names]
    if missing: raise SystemExit(f"{a.src}: no {missing} (not an adaptive-icon APK from mkapk.py)")
    out = []
    for name, data, align in entries:
        if name in new: data = new[name]
        elif name == "AndroidManifest.xml" and a.label:
            data, _ = relabel(data, a.old_label, a.label)
        out.append((name, data, align))
    kj = json.load(open(a.key)); k = {n: int(v) for n, v in kj.items() if n != "cert"}; crt = bytes.fromhex(kj["cert"])
    z, cd, eocd = build_zip(out)
    open(a.out, "wb").write(sign_v2(z, cd, eocd, k, crt))
    print(json.dumps({"out": a.out, "label": a.label, "shown_dp": a.shown_dp}))

if __name__ == "__main__": main()
