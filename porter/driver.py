# Replace the custom Turnip library of an installed port, preserving game data.
import json, re, shlex, subprocess, sys, tempfile
from pathlib import Path

from porter import datapack, paths
from porter.adb import AdbError
from porter.paths import DM
from porter.upstream import BuildError, say

ROW = 'DM_VK_DRIVER'
LIBRARY = 'libvulkan_freedreno.so'


def require_turnip(value=None):
    """Catch missing bundles and incompatible overrides before building or installing.
    The native loader checks the actual Vulkan device and resolved ABI at launch.
    """
    name = str(value or 'bundled').strip()
    if name.lower() in ('system', 'none'):
        raise BuildError('All games require custom Turnip. The system driver is unsupported.')
    if name.lower() in ('bundled', paths.DEFAULT_BUNDLED_DRIVER):
        path = paths.bundled_driver()
        if not path:
            raise BuildError('The required custom Turnip bundle is missing from drivers/')
    else:
        path = Path(name).expanduser()
    if not path.is_file() or path.suffix != '.so':
        raise BuildError(f'Custom Turnip library not found: {path}')
    data = path.read_bytes()
    if not data.startswith(b'\x7fELF\x02\x01') or data[18:20] != b'\xb7\x00' or b'tu_x_dyn_slots\x00' not in data:
        raise BuildError(f'{path} lacks the required arm64 custom Turnip ABI')
    return path.resolve()


def env_with_driver(text):
    """Keep exactly one canonical selector, including for an older host."""
    lines = text.splitlines(); out, done = [], False
    for ln in lines:
        if re.match(rf'\s*{ROW}\s*=', ln):
            if not done: out.append(f'{ROW}={LIBRARY}'); done = True
            continue
        out.append(ln)
    if not done: out.append(f'{ROW}={LIBRARY}')
    return '\n'.join(out) + '\n'


def installed_apk(adb, package):   # the installed APK's path on the device (ports are one APK, no splits)
    rows = [ln[len('package:'):].strip() for ln in adb.shell(f'pm path {shlex.quote(package)}', check=False).splitlines() if ln.startswith('package:')]
    if not rows: raise BuildError(f'{package} is not installed on the device')
    return rows[0]


def swap(adb, package, driver):
    """Install a custom Turnip build using the same APK signer."""
    driver = require_turnip(driver)
    with tempfile.TemporaryDirectory(prefix='nx2a_driver_') as t:
        src, out = Path(t) / 'installed.apk', Path(t) / 'driver.apk'
        say(f'{package}: pulling the installed APK')
        adb.run('pull', installed_apk(adb, package), src, timeout=600)
        r = subprocess.run([sys.executable, str(DM / 'android/apk/apkdriver.py'), str(src), str(out), str(paths.signing_key())]
                           + ['--driver', str(driver)], capture_output=True, text=True, errors='replace')
        if r.returncode: raise BuildError((r.stderr.strip() or r.stdout.strip()).splitlines()[-1])
        res = json.loads(r.stdout.strip().splitlines()[-1])
        adb.shell(f'am force-stop {shlex.quote(package)}', check=False)
        say(f'{package}: installing the APK with custom Turnip')
        try: adb.install(out, package)
        except AdbError as e: raise BuildError(str(e)) from e
        env = f'{datapack.files_folder(package)}/env.txt'
        new = Path(t) / 'env.txt'; new.write_text(env_with_driver(adb.read_text(env)), encoding='utf-8', newline='\n')
        adb.run('push', new, env)
    say(f'{package}: {ROW}={LIBRARY}')
    return dict(res, package=package)


def install_shared(adb, value):
    """Replace only the library package. Never uninstall on signature mismatch."""
    package = 'org.nx2a.turnip'
    driver = require_turnip(value)
    key = paths.signing_key()
    if not Path(key).is_file():
        raise BuildError('Use the existing port signing key for NX2A Turnip')
    version = (adb.version_code(package) or 0) + 1
    with tempfile.TemporaryDirectory(prefix='nx2a_turnip_') as folder:
        out = Path(folder) / 'NX2ATurnip.apk'
        result = subprocess.run([sys.executable, str(DM / 'android/apk/mkapk.py'),
                                 str(driver), str(out), str(key), '--turnip-provider', '--release',
                                 '--version-code', str(version), '--version-name', str(version)],
                                capture_output=True, text=True, errors='replace')
        if result.returncode:
            raise BuildError(result.stderr.strip() or 'Turnip packaging failed')
        try:
            adb.install(out, package)
        except AdbError as e:
            raise BuildError(str(e)) from e
    say(f'Installed NX2A Turnip {version}. Restart shared ports to use it.')
    return dict(package=package, version=version, driver=driver.name)
