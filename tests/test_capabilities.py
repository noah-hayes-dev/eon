import importlib
import unittest

from eon.capabilities import CAPABILITIES


class TestCapabilities(unittest.TestCase):
    def test_every_implemented_capability_has_existing_tests(self):
        for name, status, tests in CAPABILITIES:
            if status == "IMPLEMENTED":
                self.assertTrue(tests, f"{name}: IMPLEMENTED needs at least one test")
                for t in tests:
                    mod, cls, meth = t.rsplit(".", 2)
                    klass = getattr(importlib.import_module(mod), cls)
                    self.assertTrue(hasattr(klass, meth), f"{name}: test {t} does not exist")

    def test_planned_capabilities_have_no_tests_claimed(self):
        for name, status, tests in CAPABILITIES:
            if status == "PLANNED":
                self.assertEqual(tests, [], name)


class TestPublishedRoot(unittest.TestCase):
    def test_pages_root_holds_only_the_demo(self):
        import os
        self.assertEqual(sorted(os.listdir("docs")), ["eon_bundle.json", "index.html", "worker.js"])


if __name__ == "__main__":
    unittest.main()
