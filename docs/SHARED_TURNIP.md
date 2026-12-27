# Shared Turnip on Android

Each device needs one signed `org.nx2a.turnip` package. It has no launcher activity. Each shared game loads the package’s arm64 driver directly at startup. Game data, settings, pipeline caches and loader hooks stay with the game. Keep the same signing key for the games and driver.

## Setup

If this is your first port, build one standalone APK first to create the signing key. Keep that key private and backed up.

From the project root, with the target device connected and the existing port signing key configured, run

```sh
python3 -m porter driver --shared bundled --device SERIAL
python3 -m porter config turnip_mode shared
```

Replace `SERIAL` with the device identifier from `adb devices`. Build and install the ports as usual. You can also choose `--vulkan-driver shared` for one build. Existing self-contained APKs need a one-time rebuild and in-place update. Installing an older self-contained APK again puts that game back on its bundled custom driver. To intentionally make a standalone build use `--vulkan-driver bundled`.

## Update or roll back

Save the previous custom driver file. Close the games and repeat the first command with `bundled` or the path to the desired .so file on each device. The command increments the package version even when installing an earlier driver. Reopen a game to pick up the change. Game APKs need no update. Avoid uninstalling the driver package because shared games require it.

The loader checks the package signature against the game and resolves the current native library directory on every new process. A missing or untrusted package stops startup. There is no system GPU driver fallback. To check the selected path after launching a game, run

```sh
adb -s SERIAL logcat -d -s NX2ATurnip:I
```

Look for the latest loading message for the game process. The path should contain `org.nx2a.turnip-`. Verify custom Turnip initialization in the game log as well.

## Benchmarking

Follow [the isolated benchmark procedure](BENCHMARKING.md). A temporary driver override goes into the tested game's library directory. Cleanup restores the original file or its absence. Confirm daily restoration before starting a normal game. Do not update the shared package during a benchmark.
