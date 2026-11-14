"""Source ZIP inventory regression; operates without game ZIP in CI."""
import io
import unittest
import zipfile

from physics_source_inventory import inventory


class PhysicsInventoryTests(unittest.TestCase):
    def test_named_functions_constructors_and_opaque_closures(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr(
                "scripts/ru/pragmatix/wormix/physics/model/FakePhysicModel.pcode",
                'public function FakePhysicModel() { }\n'
                'trait method QName(PackageNamespace(""),"nextState")\n'
                'trait getter QName(PackageNamespace(""),"speedX")\n'
                'newfunction 123456\n'
            )
            z.writestr(
                "scripts/ru/pragmatix/wormix/weapons/ammo/GroundBreakerMissile.pcode",
                "newfunction 30010"
            )
        with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as zipped:
            result = inventory(zipped)
        self.assertEqual(result["physics_file_count"], 1)
        self.assertEqual(result["physics_named_entries"], 3)
        self.assertEqual(result["physics_anonymous_refs"], 1)
        self.assertFalse(result["method_level_verification_complete"])
        row = result["source_files"][0]
        self.assertEqual(row["anonymous_method_refs"], ["123456"])
        self.assertEqual(row["members"][0]["name"], "nextState")
        self.assertEqual(row["members"][2]["kind"], "constructor")
        self.assertEqual(
            result["source_dependency_summary"][
                "scripts/ru/pragmatix/wormix/weapons/ammo/GroundBreakerMissile.pcode"
            ]["newfunction_refs"], 1)
        self.assertTrue(all(x["port_status"] == "UNVERIFIED"
                            for x in row["members"]))


if __name__ == "__main__":
    unittest.main()
