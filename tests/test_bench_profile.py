"""Exercise the isolated runner without contacting a device."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

RUNNER = Path(__file__).resolve().parents[1] / "devtools/bench_profile.py"


class BenchProfileTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("bench_profile", RUNNER)
        self.runner = importlib.util.module_from_spec(spec)
        device = SimpleNamespace(PKG="test.app", FILES="/test/files")
        with patch.dict(sys.modules, device=device), patch.object(sys, "path", sys.path.copy()):
            spec.loader.exec_module(self.runner)

    def test_system_driver_override_refused_before_stash(self):
        b = self.runner
        with patch.object(b, "sh") as shell:
            for value in ("", "libvulkan.so"):
                with self.assertRaisesRegex(SystemExit, "custom Turnip"):
                    b.cmd_run(SimpleNamespace(env=["DM_VK_DRIVER=" + value]))
            shell.assert_not_called()

    def test_short_cache_delay_is_isolated_and_overridable(self):
        b = self.runner
        with patch.object(b, "app_lib_dir", return_value="/test/lib"), \
             patch.object(b, "sh") as shell:
            for overrides, expected in [([], "5"), (["DM_VK_PCACHE_SAVE_DELAY_S=90"], "90")]:
                b.stash_daily("warm", None, None, overrides, 1100)
                script = shell.call_args.args[0]
                env = script.split("<< 'EOF_BENCH_ENV'")[1].split("EOF_BENCH_ENV")[0]
                values = dict(line.split("=", 1) for line in env.splitlines() if "=" in line)
                self.assertEqual(values["DM_VK_PCACHE_SAVE_DELAY_S"], expected)
                self.assertEqual(values["DM_VK_DRIVER"], "libvulkan_freedreno.so")
                self.assertIn("cat >> /test/files/env.txt", script)

    def test_history_prewarm_is_opt_in(self):
        b = self.runner
        with patch.object(b, "app_lib_dir", return_value="/test/lib"), patch.object(b, "sh") as shell:
            for enabled in (False, True):
                b.stash_daily("saved", None, None, [], 1100, prewarm_recorded=enabled)
                env = shell.call_args.args[0].split("<< 'EOF_BENCH_ENV'")[1].split("EOF_BENCH_ENV")[0]
                self.assertEqual("DM_VK_NOPREWARM=" in env, not enabled)
                self.assertEqual("DM_VK_PREWARM=0" in env, not enabled)
                self.assertEqual("DM_VK_COMPUTE_MET_AHEAD=1" in env, enabled)
                self.assertIn("DM_VK_COMPUTE_FILL=0", env)
                self.assertIn("DM_VK_GPL_WARM=0", env)

    def test_prewarm_rejects_even_a_zero_disable_flag_before_reserving(self):
        b = self.runner
        args = SimpleNamespace(tag="saved", prewarm_recorded=True, env=["DM_VK_NOPREWARM=0"])
        with patch.object(b, "stash_exists", return_value=False), patch.object(b, "sh") as shell:
            with self.assertRaisesRegex(SystemExit, "NOPREWARM"):
                b.cmd_run(args)
            shell.assert_not_called()

    def test_button_input_requires_focus_before_every_press(self):
        import subprocess
        b = self.runner
        with patch.object(b, "sh", return_value="") as shell, patch.object(b, "device_temp_c", return_value=40), \
             patch.object(b.time, "sleep"):
            b.run_pass("focus", 0, 3, 0, 0, None)
        script, = [c.args[0] for c in shell.call_args_list if "input keyevent 96" in c.args[0]]
        for focus, expected in [("test.app", 3), ("test.app.extra", 0), ("other.test.app", 0),
                                ("null", 0), ("switch", 1)]:
            with self.subTest(focus=focus):
                fake = """
dumpsys() {
  name=$target
  if [ "$name" = switch ] && [ "$i" = 0 ]; then name=test.app; fi
  if [ "$name" = null ]; then echo "mCurrentFocus=null"; return; fi
  echo "  mCurrentFocus=Window{abc u0 $name/android.app.NativeActivity}"
}
input() { echo "$*"; }
"""
                result = subprocess.run(["sh", "-c", "target=" + focus + "\n" + fake + script], capture_output=True, text=True)
                self.assertEqual(result.stdout.splitlines(), ["keyevent 96"] * expected)
                self.assertEqual(result.returncode, 0 if expected == 3 else 1)

    def test_screenshot_transfer_cannot_extend_measurement(self):
        b = self.runner
        calls = []

        def shell(command, **kwargs):
            calls.append(command)
            return ""

        with patch.object(b, "sh", side_effect=shell), patch.object(b, "device_temp_c", return_value=45), \
             patch.object(b.time, "sleep"), patch.object(b, "adb", side_effect=lambda args: calls.append(args[0])):
            b.run_pass("sample", 0, 0, 0, 0, "out.png")
        self.assertIn("gpuclk", calls[-5])
        self.assertIn("log.txt", calls[-4])
        self.assertIn("screencap", calls[-3])
        self.assertEqual(calls[-2:], ["am force-stop test.app", "pull"])

    def test_refused_run_does_not_restore_another_benchmark(self):
        b = self.runner
        for existing in (True, False):
            with patch.object(b, "stash_exists", return_value=existing), \
                 patch.object(b, "sh", return_value="BUSY"), \
                 patch.object(b, "restore_daily") as restore, self.assertRaises(SystemExit):
                b.cmd_run(SimpleNamespace(tag="test"))
            restore.assert_not_called()

    def test_owned_run_restores_on_interruption(self):
        b = self.runner
        args = SimpleNamespace(tag="test", host=None, driver=None, env=[], gpu_freq=1100)
        with patch.object(b, "stash_exists", return_value=False), patch.object(b, "sh", return_value="OK"), \
             patch.object(b, "stash_daily", side_effect=KeyboardInterrupt), \
             patch.object(b, "restore_daily") as restore, self.assertRaises(KeyboardInterrupt):
            b.cmd_run(args)
        restore.assert_called_once_with()

    @unittest.skipIf(sys.platform == 'win32', 'Android shell fixture requires POSIX paths and process semantics')
    def test_roster_and_crash_markers_are_per_tag(self):
        import subprocess
        import tempfile
        b = self.runner
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            b.device.FILES = tmp
            b.TMP_DIR = str(root / "bench")
            def shell(script, **kw):
                return subprocess.run(["sh", "-c", "am() { :; }; svc() { :; };\n" + script],
                                      capture_output=True, text=True, check=True).stdout
            for index, name in enumerate((b.DAILY_FILES + " " + b.ROSTER).split()):
                if index % 2 or name in ("env.txt", "vk_pipelines.bin"):
                    (root / name).write_text("daily")
            original = {f.name: (f.read_bytes(), f.stat().st_ino) for f in root.iterdir()}
            with patch.object(b, "app_lib_dir", return_value=tmp), patch.object(b, "sh", side_effect=shell):
                for tag in ("first", "other", "first"):
                    Path(b.TMP_DIR).mkdir()
                    b.stash_daily(tag, None, None, [], 1100)
                    for name in b.BENCH_FILES.split():
                        f = root / name
                        if f.exists():
                            self.assertEqual(f.read_text(), tag)
                        f.write_text(tag)
                    b.save_bench_cache(tag)
                    b.restore_daily()
                    self.assertEqual({f.name: (f.read_bytes(), f.stat().st_ino)
                                      for f in root.iterdir() if f.is_file()}, original)
                warm = root / b.CACHE_REL / "first/vk_pipeline_cache.bin"
                warm.chmod(0o600)
                import os
                os.utime(warm, (1234567890, 1234567890))
                # An interrupted run must not consume a previously warmed tag.
                Path(b.TMP_DIR).mkdir()
                b.stash_daily("first", None, None, [], 0)
                active = root / "vk_pipeline_cache.bin"
                self.assertEqual(active.stat().st_mtime_ns, warm.stat().st_mtime_ns)
                self.assertEqual(active.stat().st_mode, warm.stat().st_mode)
                self.assertNotEqual(active.stat().st_ino, warm.stat().st_ino)
                (root / "vk_pipeline_cache.bin").write_text("incomplete")
                (root / "vk_pipelines.skip").unlink()
                b.restore_daily()
                Path(b.TMP_DIR).mkdir()
                b.stash_daily("first", None, None, [], 0)
                self.assertEqual((root / "vk_pipeline_cache.bin").read_text(), "first")
                self.assertEqual((root / "vk_pipelines.skip").read_text(), "first")
                (root / "vk_pipelines.skip").unlink()
                b.save_bench_cache("first")
                b.restore_daily()
                self.assertFalse((root / b.CACHE_REL / "first/vk_pipelines.skip").exists())
                self.assertEqual({f.name: (f.read_bytes(), f.stat().st_ino)
                                  for f in root.iterdir() if f.is_file()}, original)
                # A failure before the move loop finished must leave untouched files alone.
                Path(b.TMP_DIR).mkdir()
                (Path(b.TMP_DIR) / "tracked").touch()
                (root / b.STASH_REL).mkdir()
                (root / "env.txt").rename(root / b.STASH_REL / "env.txt")
                b.restore_daily()
                self.assertEqual({f.name: (f.read_bytes(), f.stat().st_ino)
                                  for f in root.iterdir() if f.is_file()}, original)

    def test_device_launch_is_not_retried_if_acknowledgement_is_lost(self):
        b = self.runner
        args = SimpleNamespace(screenshot=None, warm_s=1, measure_s=1, cool_to=55,
                               boot_s=1, presses=1, press_interval=1, env=[], host=None, driver=None)
        with patch.object(b, "sh"), patch.object(b, "worker_script", return_value="echo 'sample'"), \
             patch.object(b, "adb", return_value=SimpleNamespace(returncode=255)) as adb:
            with self.assertRaisesRegex(SystemExit, "not acknowledged"):
                b.launch_on_device(args)
            adb.assert_called_once()
            self.assertEqual(adb.call_args.kwargs["retries"], 1)
            self.assertIn("nohup sh -c", adb.call_args.args[0][1])

    @unittest.skipIf(sys.platform == 'win32', 'Android shell fixture requires POSIX paths and process semantics')
    def test_detached_passes_restore_without_host(self):
        import subprocess
        import tempfile
        import time
        import shlex
        b = self.runner
        for mode in ("ok", "busy", "lost-focus", "hot", "failed-restore"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                files, lib, tmp, out = (root / n for n in ("files", "lib", "tmp", "out"))
                for d in (files, lib, out):
                    d.mkdir()
                b.device.FILES, b.TMP_DIR = str(files), str(tmp)
                for name in ("env.txt", "vk_pipeline_cache.bin", "vk_gpl_warm.done", "vk_pipelines.bin"):
                    (files / name).write_text("daily")
                before = {x.name: (x.stat().st_ino, x.read_bytes()) for x in files.iterdir()}
                (lib / "libdmhost.so").write_text("original")
                (out / "test_libdmhost.so").write_text("experiment")
                # A port using the signed provider starts without a private library.
                (out / "test_libvulkan_freedreno.so").write_text("trial driver")
                if mode == "busy":
                    tmp.mkdir()
                    (tmp / "another").touch()
                zone = root / "sys/class/thermal/thermal_zone0"
                zone.mkdir(parents=True)
                (zone / "type").write_text("cpu-test")
                (zone / "temp").write_text("40000")
                battery = root / "sys/class/power_supply/battery"
                battery.mkdir(parents=True)
                (battery / "capacity").write_text("95")
                args = SimpleNamespace(tag="trial", env=[], gpu_freq=900, prewarm_recorded=True,
                                       warm_s=1, measure_s=1, boot_s=0, presses=1,
                                       press_interval=0, cool_to=55)
                with patch.object(b, "app_lib_dir", return_value=str(lib)):
                    worker = b.worker_script(args, str(out))
                # Only replace the device APIs. Use the real stash, cache and restore shell.
                worker = worker.replace("/sys/", str(root / "sys") + "/")
                # The Android worker reads Linux procfs. Supply a monotonic
                # uptime file on hosts such as macOS that lack /proc.
                worker = worker.replace("/proc/", str(root / "proc") + "/")
                (root / "proc").mkdir()
                (root / "proc/uptime").write_text("100.00 0.00")
                (root / "proc/meminfo").write_text("MemAvailable: 2048000 kB")
                fake = """
sleep() {
    echo "$(( $(cut -d. -f1 "$out/../proc/uptime") + $1 )).00 0.00" > "$out/../proc/uptime"
}
am() { :; }
svc() { echo "$*" >> "$out/power"; }
wm() { :; }
input() { echo "$*" >> "$out/keys"; }
screencap() { echo image > "$2"; }
dumpsys() {
    if [ "$1" = thermalservice ]; then echo 'Thermal Status: 0'; return; fi
    if [ "$mode" = lost-focus ]; then echo 'mCurrentFocus=Window{other}'; return; fi
    echo "mCurrentFocus=Window{abc u0 $pkg/android.app.NativeActivity}"
}
pidof() { echo 1234; }
monkey() {
    test "$(cat "$out/../lib/libvulkan_freedreno.so")" = "trial driver" || exit 1
    if [ "$mode" = lost-focus ]; then echo '[hang] submission 10' > "$files/log.txt"; return; fi
    echo 'verified custom Turnip' > "$files/log.txt"
    echo 'timing up to frame 2400' >> "$files/log.txt"
    echo trial > "$files/vk_pipeline_cache.bin"
    if [ "$mode" = hot ]; then echo 106000 > "$zone/temp"; fi
}
cp() {
    if [ "$mode" = failed-restore ] && [ "$1" = "$tmp/daily_libdmhost.so" ]; then return 1; fi
    command cp "$@"
}
"""
                code = f"mode={mode}\nzone={zone}\n" + fake + worker
                # The parent immediately exits. No further commands until status appears.
                subprocess.run(["sh", "-c", f"nohup sh -c {shlex.quote(code)} </dev/null >{out}/run.log 2>&1 &"],
                               check=True, timeout=3)
                for _ in range(160):
                    if (out / "status").exists() and (out / "status").stat().st_size:
                        break
                    time.sleep(0.05)
                log = (out / "run.log").read_text()
                self.assertTrue((out / "status").exists(), log)
                status = (out / "status").read_text().strip()
                if mode == "lost-focus":
                    self.assertIn("[hang] submission 10", log)
                if mode == "busy":
                    self.assertEqual(status, "BUSY")
                    self.assertTrue((tmp / "another").exists())
                    self.assertFalse((out / "power").exists())
                    continue
                if mode == "failed-restore":
                    self.assertEqual(status, "RESTORE_FAILED", log)
                    self.assertEqual((tmp / "daily_libdmhost.so").read_text(), "original")
                    self.assertTrue((files / b.STASH_REL).is_dir())
                    continue
                self.assertEqual(status, "RESTORED_DAILY " + ("OK" if mode == "ok" else "FAILED"), log)
                self.assertFalse(tmp.exists())
                self.assertFalse((files / b.STASH_REL).exists())
                self.assertEqual((lib / "libdmhost.so").read_text(), "original")
                self.assertFalse((lib / "libvulkan_freedreno.so").exists())
                self.assertEqual((out / "power").read_text().splitlines()[-1], "power stayon false")
                for name, state in before.items():
                    path = files / name
                    self.assertEqual((path.stat().st_ino, path.read_bytes()), state)
                if mode == "ok":
                    self.assertTrue((out / "shot.png").exists())
                    self.assertTrue((out / "timings.log").exists())
                    self.assertEqual((out / "keys").read_text().count("keyevent 96"), 2)
                    self.assertEqual((files / b.CACHE_REL / "trial/vk_pipeline_cache.bin").read_text(), "trial\n")
                else:
                    self.assertFalse((out / "shot.png").exists())
                    self.assertFalse((files / b.CACHE_REL / "trial/vk_pipeline_cache.bin").exists())

    def test_collect_requires_completion_and_valid_run_id(self):
        import tempfile
        b = self.runner
        with tempfile.TemporaryDirectory() as out, patch.object(b, "adb") as adb, \
             patch.object(b, "sh", return_value="PENDING") as shell:
            args = SimpleNamespace(run_id="../bad", out=out)
            with self.assertRaisesRegex(SystemExit, "Invalid"):
                b.cmd_collect(args)
            shell.assert_not_called()
            args.run_id = "ab" * 8
            with self.assertRaisesRegex(SystemExit, "completion marker"):
                b.cmd_collect(args)
            adb.assert_not_called()
            shell.return_value = "RESTORED_DAILY OK"
            b.cmd_collect(args)
            self.assertEqual([Path(c.args[0][1]).name for c in adb.call_args_list],
                             ["status", "run.log", "warm.log", "timings.log", "shot.png"])

    @unittest.skipIf(sys.platform == 'win32', 'MSYS shell PIDs differ from native Windows process IDs')
    def test_manual_restore_does_not_stop_a_live_worker(self):
        import os
        import subprocess
        import tempfile
        b = self.runner
        with tempfile.TemporaryDirectory() as tmp:
            b.TMP_DIR = b.device.FILES = tmp
            (Path(tmp) / "worker.pid").write_text(str(os.getpid()))
            with patch.object(b, "app_lib_dir", return_value=tmp), patch.object(b, "sh") as sh:
                b.restore_daily()
            result = subprocess.run(["sh", "-c", "am() { echo stopped; };\n" + sh.call_args.args[0]],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("still running", result.stderr)
            self.assertNotIn("stopped", result.stdout)
