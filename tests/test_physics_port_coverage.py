"""Auditable coverage tests, including private AVM2 QName member names."""
from pathlib import Path
import io
import json
import sys
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from physics_port_coverage import coverage, PARTIAL, SOURCE_PORTED
from physics_source_inventory import inventory

PREFIX = "scripts/ru/pragmatix/wormix/physics/"


class PhysicsCoverageTests(unittest.TestCase):
    def _fixture(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for source in sorted(set(SOURCE_PORTED) | set(PARTIAL)):
                entries = SOURCE_PORTED.get(source, set()) | PARTIAL.get(source, set())
                lines = []
                for kind, name in sorted(entries):
                    if kind == "constructor":
                        lines.append(f"public function {name}() {{ }}")
                    elif name in ("recalc", "isPointInCircle"):
                        # Private nested QName: regex must return method NAME,
                        # not a namespace ID like 708 or 1026.
                        lines.append(
                            f'trait {kind} QName(PrivateNamespace("*","708"),"{name}")')
                    else:
                        lines.append(
                            f'trait {kind} QName(PackageNamespace(""),"{name}")')
                if source == "Physics.pcode":
                    lines.append('trait method QName(PackageNamespace(""),"unknownStep")')
                archive.writestr(PREFIX + source, "\n".join(lines))
        buf.seek(0)
        return buf

    def test_private_method_names_are_not_namespace_identifiers(self):
        with zipfile.ZipFile(self._fixture()) as archive:
            sources = inventory(archive)["source_files"]
        found = {m["name"] for file in sources for m in file["members"]}
        self.assertIn("recalc", found)
        self.assertIn("isPointInCircle", found)
        self.assertNotIn("708", found)

    def test_every_declared_translation_is_counted_with_remaining_unknown(self):
        with zipfile.ZipFile(self._fixture()) as archive:
            result = coverage(archive)
        stats = result["port_coverage"]
        self.assertEqual(stats["source_ported_members"], 117)
        self.assertEqual(stats["partially_ported_members"], 14)
        self.assertEqual(stats["unported_members"], 1)
        self.assertEqual(stats["not_fully_source_ported_members"], 15)
        self.assertEqual(stats["denominator_named_physics_members"], 132)
        self.assertFalse(stats["full_game_logic_percentage_is_known"])
        self.assertEqual(stats["live_engine_verification"], "NOT VERIFIED")
        self.assertEqual(stats["still_to_port_pct"], round(100 * 15 / 132, 2))

    def test_coverage_entries_cannot_claim_live_game_verification(self):
        with zipfile.ZipFile(self._fixture()) as archive:
            result = coverage(archive)
        for file in result["source_files"]:
            for method in file["members"]:
                self.assertFalse(method["verified_against_live_AIR"])


if __name__ == "__main__":
    unittest.main()
