from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from repack_zip import repack


class RepackTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.original = self.work / "original.apk"
        self.output = self.work / "patched.apk"
        self.native = ROOT / "download/libCore.patched.so"
        if not self.native.exists():
            self.native = ROOT / "libCore.patched.so"
        self.swf = self.work / "replacement.swf"
        self.swf.write_bytes(b"CWS-test-replacement")

    def make_apk(self, native=None, duplicate=False):
        with zipfile.ZipFile(self.original, "w") as archive:
            archive.writestr("assets/wormix-mobile.swf", b"old-game")
            archive.writestr("assets/other.swf", b"other-swf")
            archive.writestr("lib/arm64-v8a/libCore.so", native if native is not None else (ROOT / "download/libCore.so").read_bytes())
            archive.writestr("lib/armeabi-v7a/libCore.so", b"different-architecture")
            archive.writestr("resources.arsc", b"untouched-resources")
            archive.writestr("META-INF/CERT.RSA", b"old-signature")
            archive.writestr("META-INF/MANIFEST.MF", b"old-manifest")
            archive.writestr("META-INF/services/example", b"preserve-service")
            if duplicate:
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    archive.writestr("assets/wormix-mobile.swf", b"duplicate")

    def test_only_correct_architecture_and_swf_replaced(self):
        self.make_apk()
        original_bytes = self.original.read_bytes()
        repack(self.original, self.output, self.swf, self.native)
        self.assertEqual(self.original.read_bytes(), original_bytes)
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(archive.read("assets/wormix-mobile.swf"), self.swf.read_bytes())
            self.assertEqual(archive.read("lib/arm64-v8a/libCore.so"), self.native.read_bytes())
            self.assertEqual(archive.read("lib/armeabi-v7a/libCore.so"), b"different-architecture")
            self.assertEqual(archive.read("assets/other.swf"), b"other-swf")
            self.assertEqual(archive.read("resources.arsc"), b"untouched-resources")
            self.assertEqual(archive.read("META-INF/services/example"), b"preserve-service")
            self.assertNotIn("META-INF/CERT.RSA", archive.namelist())
            self.assertNotIn("META-INF/MANIFEST.MF", archive.namelist())

    def test_wrong_build_rejected_without_output(self):
        self.make_apk(native=b"wrong-runtime")
        with self.assertRaisesRegex(ValueError, "does not match"):
            repack(self.original, self.output, self.swf, self.native)
        self.assertFalse(self.output.exists())

    def test_duplicate_paths_and_overwrite_rejected(self):
        self.make_apk(duplicate=True)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            repack(self.original, self.output, self.swf, self.native)
        with self.assertRaisesRegex(ValueError, "overwrite"):
            repack(self.original, self.original, self.swf, self.native)


if __name__ == "__main__":
    unittest.main()
