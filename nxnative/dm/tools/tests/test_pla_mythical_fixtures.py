"""Optional real-save/PKHeX replay checks; never touch the supplied source.

LA_FIXTURE_SOURCE: completed-story save with both mythical requests accepted.
LA_FIXTURE_TOOL: built ArceusFixtures.dll; LA_DOTNET: dotnet executable.
LA_ORIGINAL_MAIN: original PLA1.1.1 main for the native eligibility regression.
All generated fixtures stay in this worktree's dist/validation and are removed.
"""
from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
DEX = 0x02168706
CAPTURE_OFFSETS = (0x16A0E, 0x16A26)


class MythicalFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        supplied = os.environ.get("LA_FIXTURE_SOURCE")
        if not supplied:
            raise unittest.SkipTest("set LA_FIXTURE_SOURCE for disposable real-save checks")
        cls.source = Path(supplied)
        cls.tool = Path(os.environ.get("LA_FIXTURE_TOOL", str(
            ROOT / "dist/arceus-fixtures-tool/bin/Release/net10.0/ArceusFixtures.dll")))
        cls.dotnet = os.environ.get("LA_DOTNET") or shutil.which("dotnet")
        if not cls.dotnet or not cls.tool.is_file() or not cls.source.is_file():
            raise RuntimeError("Requested fixture checks require source, tool and .NET")
        cls.validation = ROOT / "dist/validation"
        cls.validation.mkdir(parents=True, exist_ok=True)

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="mythical-fixture-", dir=self.validation)
        self.addCleanup(self.temporary.cleanup)
        self.output = Path(self.temporary.name)
        self.original_hash = hashlib.sha256(self.source.read_bytes()).digest()

    def tearDown(self) -> None:
        self.assertEqual(self.original_hash, hashlib.sha256(self.source.read_bytes()).digest())

    def run_tool(self, *args: str | Path, success: bool = True) -> subprocess.CompletedProcess[str]:
        assert self.dotnet
        result = subprocess.run(
            [self.dotnet, str(self.tool), *map(str, args)], text=True,
            capture_output=True, check=False,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def blocks(self, path: Path, label: str) -> dict[int, dict]:
        output = self.output / (label + ".json")
        self.run_tool("dump-blocks", path, output)
        return {b["key"]: b for b in json.loads(output.read_text())}

    def check_dex_only_capture(self, before: dict, after: dict) -> None:
        expected = bytearray(base64.b64decode(before["data"]))
        self.assertEqual(len(expected), 0x1E460)
        for offset in CAPTURE_OFFSETS:
            expected[offset] = 0
        self.assertEqual(base64.b64decode(after["data"]), expected)
        self.assertEqual(before["type"], after["type"])

    def test_continuation_changes_only_capture_bytes(self) -> None:
        destination = self.output / "continuation"
        self.run_tool(self.source, destination, "--mythical-respawn")
        result = destination / "mythical-respawn/main"
        before = self.blocks(self.source, "before")
        after = self.blocks(result, "after")
        self.assertEqual(before.keys(), after.keys())
        self.check_dex_only_capture(before[DEX], after[DEX])
        self.assertTrue(all(before[k] == after[k] for k in before if k != DEX))
        report = json.loads(self.run_tool("inspect", result).stdout)
        original = json.loads(self.run_tool("inspect", self.source).stdout)
        self.assertEqual(report["language"], original["language"])
        self.assertEqual(report["mythical"]["Quest92Phase"], original["mythical"]["Quest92Phase"])
        self.assertEqual(report["mythical"]["Quest93Phase"], original["mythical"]["Quest93Phase"])
        self.assertTrue(all(g["CaughtInWildFlags"] == 0 for g in report["mythical"]["CaptureGates"]))

    def test_replay_preserves_collection_and_other_dex_data(self) -> None:
        destination = self.output / "replay"
        self.run_tool(self.source, destination, "--mythical-replay")
        result = destination / "mythical-replay/main"
        before = self.blocks(self.source, "before")
        after = self.blocks(result, "after")
        self.check_dex_only_capture(before[DEX], after[DEX])
        allowed = {DEX, 0x567F1696, 0x567F1849, 0xB027F396, 0x59A4D0C3,
                   0x530EF0B9, 0x52CE2052, 0x0DCE6659, 0xEE027506,
                   0x7BD58B63, 0x4CE4CDEF}
        self.assertEqual(before.keys(), after.keys())
        self.assertTrue(all(before[k] == after[k] for k in before if k not in allowed))
        state = json.loads(self.run_tool("inspect", result).stdout)["mythical"]
        self.assertEqual((state["Quest92Phase"], state["Quest93Phase"]), (10, 10))
        self.assertEqual(state["GracideaCount"], 0)
        self.assertTrue(all(not flag["Value"] for flag in state["Flags"]))
        self.assertEqual(before[0xF873BBFA], after[0xF873BBFA])
        self.assertEqual(before[0x8AE49E85], after[0x8AE49E85])
        comparison = json.loads(self.run_tool("compare-pastures", self.source, result, "0").stdout)
        self.assertEqual(comparison["changedBoxes"], [])
        self.assertTrue(comparison["partyByteExact"])

    def test_continuation_is_idempotent(self) -> None:
        first = self.output / "first"
        second = self.output / "second"
        self.run_tool(self.source, first, "--mythical-respawn")
        first_save = first / "mythical-respawn/main"
        self.run_tool(first_save, second, "--mythical-respawn")
        self.assertEqual(first_save.read_bytes(), (second / "mythical-respawn/main").read_bytes())

    def test_language_override_is_rejected(self) -> None:
        for mode in ("--mythical-replay", "--mythical-respawn"):
            with self.subTest(mode=mode):
                destination = self.output / mode[2:]
                self.run_tool(self.source, destination, mode, "--english", success=False)
                self.assertFalse(destination.exists())

    def test_continuation_refuses_existing_output(self) -> None:
        destination = self.output / "continuation"
        self.run_tool(self.source, destination, "--mythical-respawn")
        result = destination / "mythical-respawn/main"
        original = result.read_bytes()
        self.run_tool(self.source, destination, "--mythical-respawn", success=False)
        self.assertEqual(original, result.read_bytes())


class NativeCaptureGateTests(unittest.TestCase):
    def test_stock_gate_rejects_caught_and_accepts_uncaught(self) -> None:
        supplied = os.environ.get("LA_ORIGINAL_MAIN")
        if not supplied:
            self.skipTest("set LA_ORIGINAL_MAIN for native1.1.1 eligibility execution")
        try:
            uc = importlib.import_module("unicorn")
            arm = importlib.import_module("unicorn.arm64_const")
        except ImportError:
            self.skipTest("Unicorn is optional")
        data = Path(supplied).read_bytes()
        # The registered evaluator's byte load and inversion must stay stock.
        self.assertEqual(data[0x150DBCC:0x150DBD8].hex(), "081840391f010071f5079f1a")
        self.assertEqual(data[0x150DC44:0x150DC48].hex(), "b5020052")
        for species in (491, 492):
            for caught in (0, 1, 0xFF):
                with self.subTest(species=species, caught=caught):
                    machine = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_ARM)
                    machine.mem_map(0, (len(data) + 0xFFF) & ~0xFFF)
                    machine.mem_write(0, data)
                    fake = 0x10000000
                    machine.mem_map(fake, 0x10000)
                    write64 = lambda addr, value, cpu=machine: cpu.mem_write(addr, struct.pack("<Q", value))
                    for got, pointer in ((0x4279558, fake + 0x100), (0x4279560, fake + 0x108),
                                         (0x4279568, fake + 0x110)):
                        write64(got, pointer)
                    machine.mem_write(fake + 0x100, b"\x01")
                    write64(fake + 0x108, fake + 0x1000)  # save owner; optional dex service is null
                    args = fake + 0x2000
                    write64(args + 8, 0x88C99E99F1FC6C55)
                    write64(args + 0x18, species)
                    write64(args + 0x38, 0)
                    record = fake + 0x3000
                    machine.mem_write(record + 6, bytes([caught]))
                    sentinel = fake + 0x9000
                    calls = []

                    def call_hook(cpu, address, _size, _user, seen=calls, data_address=record) -> None:
                        if address == 0x32A37D0:  # atoi boundary: supplied species/form values
                            cpu.reg_write(arm.UC_ARM64_REG_PC, cpu.reg_read(arm.UC_ARM64_REG_LR))
                        elif address == 0x10323D0:
                            seen.append((cpu.reg_read(arm.UC_ARM64_REG_W1),
                                          cpu.reg_read(arm.UC_ARM64_REG_W2)))
                            cpu.reg_write(arm.UC_ARM64_REG_X0, data_address)
                            cpu.reg_write(arm.UC_ARM64_REG_PC, cpu.reg_read(arm.UC_ARM64_REG_LR))
                    machine.hook_add(uc.UC_HOOK_CODE, call_hook)
                    machine.reg_write(arm.UC_ARM64_REG_SP, fake + 0x8000)
                    machine.reg_write(arm.UC_ARM64_REG_X1, args)
                    machine.reg_write(arm.UC_ARM64_REG_LR, sentinel)
                    machine.emu_start(0x150DB20, sentinel, count=10000)
                    self.assertEqual(machine.reg_read(arm.UC_ARM64_REG_PC), sentinel)
                    self.assertEqual(calls, [(species, 0)])
                    self.assertEqual(machine.reg_read(arm.UC_ARM64_REG_W0), int(caught == 0))


if __name__ == "__main__":
    unittest.main()
