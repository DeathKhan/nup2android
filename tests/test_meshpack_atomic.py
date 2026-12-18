#!/usr/bin/env python3
"""shader_meshpack.pack on kernels with an atomic outside shared memory (Ocarina of Time's foliage mesh kernels): a never-read add takes the identity in the
repeating half; a read one also makes the repeating half skip its stores outside shared memory; an exchange still leaves the kernel unpacked.
Needs glslc and spirv-val (skipped without them)."""
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'nxnative/dm/android/tools'))
import shader_meshpack as mp  # noqa: E402

HEAD = '''#version 450
layout(local_size_x = 32) in;
layout(set = 0, binding = 0) buffer Ctl { uint w[]; } dm_mesh_ctl;
layout(set = 0, binding = 1) buffer Cnt { uint w[]; } counter;
layout(set = 0, binding = 2) buffer Out { uint w[]; } outbuf;
shared uint stage[64];
void main() {
    uint lid = gl_LocalInvocationIndex, wg = gl_WorkGroupID.x;
    stage[lid] = wg * 32u + lid;
    barrier();
'''
DEAD = HEAD + '''    atomicAdd(counter.w[0], stage[lid ^ 1u]);
    outbuf.w[wg * 32u + lid] = stage[lid];
}
'''
READ = HEAD + '''    uint at = atomicAdd(counter.w[0], 1u);
    outbuf.w[at] = stage[lid];
    outbuf.w[at + 4096u] = wg;
}
'''
EXCH = HEAD + '''    atomicExchange(counter.w[lid], stage[lid]);
}
'''


def ops(spv):
    w = struct.unpack(f'<{len(spv) // 4}I', spv); i = 5; out = []
    while i < len(w):
        n = w[i] >> 16; out.append((w[i] & 0xffff, list(w[i + 1:i + n]))); i += n
    return out


@unittest.skipUnless(shutil.which('glslc') and shutil.which('spirv-val'), 'glslc and spirv-val')
class PackAtomic(unittest.TestCase):
    def build(self, src):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'k.comp'; p.write_text(src); o = Path(d) / 'k.spv'
            subprocess.run(['glslc', '--target-env=vulkan1.0', '-O0', str(p), '-o', str(o)], check=True)
            b = o.read_bytes()
        w = list(struct.unpack(f'<{len(b) // 4}I', b)); out, i = w[:5], 5   # glslc's WorkgroupSize built-in constant (the translator never makes one): a plain constant
        while i < len(w):
            n = w[i] >> 16
            if not (w[i] & 0xffff == 71 and n == 4 and w[i + 2] == 11 and w[i + 3] == 25): out += w[i:i + n]
            i += n
        return struct.pack(f'<{len(out)}I', *out)

    def valid(self, spv):
        with tempfile.TemporaryDirectory() as d:
            o = Path(d) / 'p.spv'; o.write_bytes(spv)
            r = subprocess.run(['spirv-val', '--target-env', 'vulkan1.0', str(o)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_dead_add_takes_the_identity(self):
        src = self.build(DEAD); out, st = mp.pack(src, False)
        self.valid(out)
        self.assertEqual(st['neutral_atomics'], 1); self.assertFalse(st['skipped_stores'])
        o = ops(out)
        self.assertEqual([a[2] for c, a in o if c == 16 and a[1] == 17], [64])   # LocalSize 64: two workgroups
        add = next(a for c, a in o if c == 234)
        sel = next(a for c, a in o if c == 169 and a[1] == add[5])   # OpSelect flag, the value, the identity 0
        zero = {a[1] for c, a in o if c == 43 and a[2] == 0}
        self.assertIn(sel[4], zero)
        self.assertEqual(sum(c == 247 for c, a in o), sum(c == 247 for c, a in ops(src)))   # no new selections: the stores repeat the same values

    def test_read_add_skips_the_repeat_stores(self):
        src = self.build(READ); out, st = mp.pack(src, False)
        self.valid(out)
        self.assertTrue(st['skipped_stores'])
        o = ops(out); stores = [a for c, a in o if c == 62]
        ptr_sc = {a[0]: a[1] for c, a in o if c == 32}; ty = {a[1]: a[0] for c, a in o if c in (59, 65)}
        glob = [a for a in stores if ptr_sc.get(ty.get(a[0])) == 2]
        self.assertGreaterEqual(sum(c == 247 for c, a in o) - sum(c == 247 for c, a in ops(src)), 1)
        self.assertGreaterEqual(len(glob), 2)

    def test_exchange_stays_unpacked(self):
        with self.assertRaises(ValueError): mp.pack(self.build(EXCH), False)

    def test_switch_off(self):
        old = mp.ATOMIC_OK; mp.ATOMIC_OK = False
        try:
            with self.assertRaises(ValueError): mp.pack(self.build(DEAD), False)
        finally: mp.ATOMIC_OK = old


if __name__ == '__main__':
    unittest.main()
