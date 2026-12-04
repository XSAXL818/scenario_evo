import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_preflight():
    spec = importlib.util.spec_from_file_location("preflight", ROOT / "scripts" / "preflight.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


preflight = load_preflight()


class PythonVersionGateTests(unittest.TestCase):
    def test_the_vendored_client_abi_is_accepted(self):
        # vendor/carla_1_0 ships a cp310 extension, so 3.10 must pass.
        self.assertTrue(preflight.python_supported((3, 10, 21)))
        self.assertTrue(preflight.python_supported((3, 10, 0, "final", 0)))

    def test_other_interpreters_are_rejected(self):
        for version in ((3, 9, 18), (3, 11, 9), (3, 12, 7), (3, 13, 0)):
            self.assertFalse(preflight.python_supported(version),
                             f"{version} cannot load the cp310 extension")

    def test_required_version_is_declared(self):
        self.assertEqual(preflight.REQUIRED_PYTHON, (3, 10))

    def test_vendored_client_is_present_and_hashed(self):
        path = preflight.find_carla_pyd()
        self.assertIsNotNone(path, "vendor/carla_1_0/carla*.pyd must exist")
        self.assertEqual(len(preflight.sha256_of(path)), 64)

    def test_current_interpreter_matches_the_recorded_expectation(self):
        # The suite itself must run on the documented interpreter, otherwise the numbers it
        # produces cannot be reproduced by a reader following the docs.
        self.assertTrue(preflight.python_supported(sys.version_info),
                        f"tests are running on {sys.version.split()[0]}, docs require 3.10")


if __name__ == "__main__":
    unittest.main()
