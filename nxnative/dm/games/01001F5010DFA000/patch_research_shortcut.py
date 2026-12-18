"""Research-menu label for the native PLA 1.1.1 research shortcut.

Apply to original 1.1.1 inventory.dat before pasture-tools label additions.
All ten languages receive an English fallback for the new action. Other labels
remain in their original language. Native action 7 is not offered by stock PLA.
"""
from __future__ import annotations

import hashlib
import struct
from patch_definitive_scripts import _message_labels, _read_message, _crypt_message

MESSAGES = "bin/message/English/common/inventory.dat"
LABELS = "bin/message/English/common/inventory.tbl"
LANGUAGES = ('English', 'French', 'German', 'Italian', 'JPN', 'JPN_KANJI', 'Korean', 'Simp_Chinese', 'Spanish', 'Trad_Chinese')
SOURCE_SHA256 = {
    "bin/message/English/common/inventory.dat": "7ebc6cf6a647f9deab292964645b61a68c709188829cb9022bb31db741d8b98f",
    "bin/message/English/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/French/common/inventory.dat": "7ca59e224d078a653fec60037b117ff189e92c84684deb5d781178422190fc39",
    "bin/message/French/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/German/common/inventory.dat": "2ffbe7210d713507b63a6622f92dfdfe0cd03a0d24bfc9f32805f2d78566f4e3",
    "bin/message/German/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/Italian/common/inventory.dat": "4f3e43a0e8528bb940f64821e8a4e4e78a980ed8f8218f8f25d705e8c8bc6370",
    "bin/message/Italian/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/JPN/common/inventory.dat": "df2a2a8b2c7e1ee6305080472cd35ee1be392769cbff46f29f1da7f849b51436",
    "bin/message/JPN/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/JPN_KANJI/common/inventory.dat": "75555060c9236a6d501c02057868921396db3059cea853412cb3677b6daf6b69",
    "bin/message/JPN_KANJI/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/Korean/common/inventory.dat": "e13f67d8507502f0cbc99cac6df7deddbdd76f88477c09461b2739ed3845a072",
    "bin/message/Korean/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/Simp_Chinese/common/inventory.dat": "887b2f2ebaab43c05fa8ab450978cd82c42fde1aaeaf60478536df7bbeb0503a",
    "bin/message/Simp_Chinese/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/Spanish/common/inventory.dat": "d49b28b8b62c2fe7daf0067839f5307dfcb87b8a58d0f959a98f03e74f4ab907",
    "bin/message/Spanish/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
    "bin/message/Trad_Chinese/common/inventory.dat": "d0329321c7caf8babedef8c3385fd1774190abb876adc885f0a14f75dc1ecb20",
    "bin/message/Trad_Chinese/common/inventory.tbl": "e311395cc2e1c995e86a789a69d3d754e02addfb4d2d451a0ae8e0dcc63f09d8",
}
TEXT_REPLACEMENTS = {"msg_ui_inventory_16": "View research"}


def inventory_paths(language: str = "English") -> tuple[str, str]:
    if language not in LANGUAGES:
        raise ValueError(f"Unsupported inventory language: {language}")
    prefix = f"bin/message/{language}/common/inventory"
    return prefix + ".dat", prefix + ".tbl"


def patch_inventory_labels(data: bytes, labels: bytes, language: str = "English") -> bytes:
    """Return new dat; retain tbl and all existing record indices/flags."""
    messages_path, labels_path = inventory_paths(language)
    for path, content in ((messages_path, data), (labels_path, labels)):
        if hashlib.sha256(content).hexdigest() != SOURCE_SHA256[path]:
            raise ValueError(f"Unexpected 1.1.1 research label source: {path}")
    names = _message_labels(labels)
    sections, count, total = struct.unpack_from("<HHI", data)
    if (sections != 1 or struct.unpack_from("<I", data, 12)[0] != 16
            or total != len(data) - 16 or len(names) != count + 1
            or struct.unpack_from("<I", data, 16)[0] != total):
        raise ValueError("Unexpected inventory message layout")
    output = bytearray(data)
    for name, text in TEXT_REPLACEMENTS.items():
        index = names.index(name)
        expected = "つかむ" if language == "JPN" else "n/a"
        if index != 11 or _read_message(data, index).rstrip("\0") != expected:
            raise ValueError(f"Expected unused stock research label: {name}")
        output.extend(b"\0" * (-len(output) % 4))
        position = len(output)
        plain = (text + "\0").encode("utf-16-le")
        words = struct.unpack(f"<{len(plain) // 2}H", plain)
        output.extend(_crypt_message(words, index))
        struct.pack_into("<IH", output, 20 + index * 8, position - 16, len(words))
    output.extend(b"\0" * (-len(output) % 4))
    struct.pack_into("<I", output, 4, len(output) - 16)
    struct.pack_into("<I", output, 16, len(output) - 16)
    return bytes(output)
