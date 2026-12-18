#!/usr/bin/env python3
"""Use the host sprint setting in the two on-foot Lua locomotion paths.

Run after patch_player_script.py and patch_ride_throw.py. This edits only
PlayerAirState and free_move_substate.DefaultState's existing sprint block.
The Wyrdeer pre-update wrapper, throw pose, and 90-update feed remain byte exact.
The native bridge and native input hooks in controls_patches.py are required.
"""
import argparse
import hashlib
from pathlib import Path
import struct

import lua53io as lua


def abc(op, a, b=0, c=0):
    return op | (a << 6) | (c << 14) | (b << 23)


def abx(op, a, bx):
    return op | (a << 6) | (bx << 14)


def jump(distance):
    return abx(30, 0, distance + 131071)


# Instruction hashes deliberately exclude timing constants: this composes with
# the earlier 60fps timer patch, without relaxing the locomotion code guard.
SOURCE_CODE = {
    515: "f3718d7521d33c19b98ed85d3180f6f7ed80141eaab94db2ede17dbbeb87cab9",
    561: "47dba9fb955c9d364dbb46b33057d26e968041130a6c3b580b3791536f8c636c",
}


def sprint_block(proto, base, input_reg, controller_reg):
    def constant(tag, value):
        pair = (tag, value)
        if pair not in proto.k:
            proto.k.append(pair)
        return proto.k.index(pair)

    def string(value):
        return constant(4, value.encode())

    def rk(value):
        index = string(value)
        if index >= 256:
            raise ValueError("Sprint constants exceed Lua RK range")
        return 256 + index

    zero = constant(0x13, struct.pack("<q", 0))
    # Upvalue zero is the game's native namespace in both guarded prototypes.
    result = [
        abc(6, base, 0, rk("AppConfig")),
        abc(7, base, base, rk("GetIntValue")),
        abx(1, base + 1, string("definitive")),
        abx(1, base + 2, string("sprint_mode")),
        abc(36, base, 3, 2),
        abc(31, 0, base, 256 + zero),
        jump(9),  # nonzero -> modern; mode zero retains original block below
        abc(7, base, input_reg, rk("dashButtonTrigger")),
        abc(34, base, 0, 0),
        jump(14),
        abc(12, base, controller_reg, rk("Dash")),
        abc(12, base + 2, controller_reg, rk("IsDashing")),
        abc(36, base + 2, 2, 2),
        abc(27, base + 2, base + 2, 0),
        abc(36, base, 3, 1),
        jump(8),
        abc(7, base, input_reg, rk("dashButtonHold")),
        abc(12, base + 1, controller_reg, rk("IsDashing")),
        abc(36, base + 1, 2, 2),
        abc(31, 1, base, base + 1),
        jump(3),
        abc(12, base + 1, controller_reg, rk("Dash")),
        abc(0, base + 3, base, 0),
        abc(36, base + 1, 3, 1),
    ]
    return result


def replace_block(proto, start, count, replacement):
    end = start + count
    delta = len(replacement) - count
    code = []
    for pc, word in enumerate(proto.code):
        if start <= pc < end:
            if pc == start:
                code.extend(replacement)
            continue
        op = word & 63
        if op in (30, 39, 40, 42):  # JMP/FORLOOP/FORPREP/TFORLOOP
            target = pc + 1 + (word >> 14) - 131071
            if start < target < end:
                raise ValueError("External jump enters replaced sprint block")
            new_pc = pc + (delta if pc >= end else 0)
            new_target = target + (delta if target >= end else 0)
            word = abx(op, (word >> 6) & 255, new_target - new_pc - 1 + 131071)
        code.append(word)
    proto.code = code
    if proto.lineinfo:
        proto.lineinfo[start:end] = [proto.lineinfo[start]] * len(replacement)
    proto.locvars = [(name, a + (delta if a >= end else 0), b + (delta if b >= end else 0))
                     for name, a, b in proto.locvars]


def patch(data):
    header, root = lua.read(data)
    if len(root.p) <= 561:
        raise ValueError("Unsupported player script")
    for index, start, base, input_reg, controller_reg in ((515, 81, 6, 3, 1), (561, 241, 8, 3, 2)):
        proto = root.p[index]
        digest = hashlib.sha256(struct.pack("<" + "I" * len(proto.code), *proto.code)).hexdigest()
        if digest != SOURCE_CODE[index]:
            raise ValueError(f"Unsupported player locomotion prototype {index}: {digest}")
        replace_block(proto, start, 8, sprint_block(proto, base, input_reg, controller_reg))
        proto.stack = max(proto.stack, base + 4)
    return lua.write(header, root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = patch(args.source.read_bytes())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(output)
    print("Patched two on-foot sprint blocks; every other player prototype unchanged")


if __name__ == "__main__":
    main()
