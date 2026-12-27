# The player's settings, kept in <user dir>/config.json: toolchain paths, the output folder, the device. The GUI's setup screen and `porter config` write them;
# command-line options win over them.
import json

from porter.paths import user_dir

KEYS = {
    'turnip_mode': 'shared for the signed NX2A Turnip package, empty for a bundled driver',
    'sysdata': "folder of the console's system data titles as plain files (<title ID>/ each), for games that read system data",
    'ndk': 'Android NDK folder (r27c)',
    'dotnet': 'dotnet executable (.NET SDK 10)',
    'adb': 'adb executable (platform-tools)',
    'out': 'folder for the APK and data pack (empty = the game folder)',
    'device': 'adb serial of the device to install on (empty = the only one connected)',
    'language': 'game language code (empty = English)',
    'icons': 'folder of app icon images named after the games (<name>.png / .jpg), for packages without control data (a NUP or dump without it)',
}


def path():
    return user_dir() / 'config.json'


def load():
    try: c = json.loads(path().read_text(encoding='utf-8'))
    except (OSError, ValueError): c = {}
    return {k: c.get(k, '') for k in KEYS}


def save(c):
    p = path(); tmp = p.with_suffix('.tmp')
    # Preserve fields owned by other porter builds sharing this file.
    try: current = json.loads(p.read_text(encoding='utf-8'))
    except FileNotFoundError: current = {}
    current.update({k: c[k] for k in KEYS if k in c})
    tmp.write_text(json.dumps(current, indent=2), encoding='utf-8')
    tmp.replace(p)


def set_value(key, value):
    if key not in KEYS: raise KeyError(f'unknown setting {key!r}: one of {", ".join(KEYS)}')
    if key == 'turnip_mode' and value not in ('', 'shared', 'bundled'):
        raise KeyError('turnip_mode must be shared or bundled')
    save({key: value})
