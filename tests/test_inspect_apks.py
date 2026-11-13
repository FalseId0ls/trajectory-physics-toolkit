from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from inspect_apks import MISSING_IN_LOG, compare, dex_classes


def fake_dex(name):
    descriptor = ("L" + name.replace(".", "/") + ";").encode()
    data = bytearray(152)
    data[:8] = b"dex\n035\0"
    struct.pack_into("<4I", data, 56, 1, 112, 1, 116)
    struct.pack_into("<2I", data, 96, 1, 120)
    struct.pack_into("<I", data, 112, 152)
    length = len(descriptor)
    while length >= 128:
        data.append((length & 127) | 128)
        length >>= 7
    data.append(length)
    data.extend(descriptor + b"\0")
    return bytes(data)


class ApkInspectionTests(unittest.TestCase):
    def test_dex_descriptors_preserve_trailing_L(self):
        self.assertEqual(dex_classes(fake_dex("example.URL")), {"example.URL"})
        name = "example." + "Long" * 40
        self.assertEqual(dex_classes(fake_dex(name)), {name})

    def test_invalid_dex_rejected(self):
        with self.assertRaises(ValueError):
            dex_classes(b"invalid")

    def test_removed_extension_class_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            original, failing = Path(temporary) / "original.apk", Path(temporary) / "failing.apk"
            for path, name in [(original, MISSING_IN_LOG[0]), (failing, "other.Class")]:
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("classes.dex", fake_dex(name))
                    archive.writestr("assets/wormix-mobile.swf", b"FWS-demo")
            result = compare(original, failing)
            self.assertTrue(result["original"]["logged_extension_classes_present"][MISSING_IN_LOG[0]])
            self.assertFalse(result["failing"]["logged_extension_classes_present"][MISSING_IN_LOG[0]])
            self.assertEqual(result["changed_important_files"], ["classes.dex"])


if __name__ == "__main__":
    unittest.main()
