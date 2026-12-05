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


@unittest.skipUnless(__import__("os").path.isdir("docs"), "the docs directory is not in the browser build")
class TestPublishedRoot(unittest.TestCase):
    def test_pages_root_holds_only_the_demo(self):
        import os
        self.assertEqual(sorted(os.listdir("docs")), ["eon_bundle.json", "index.html", "worker.js"])

    def test_the_browser_bundle_matches_the_sources(self):
        """The page runs docs/eon_bundle.json. If it drifts from eon/*.py the demo runs older code than the repo,
        which is how the capability list on the page went a milestone out of date."""
        import json
        import os
        with open(os.path.join("docs", "eon_bundle.json")) as f:
            bundle = json.load(f)
        pkg = os.path.join("eon")
        sources = {}
        for name in sorted(os.listdir(pkg)):
            if name.endswith(".py"):
                with open(os.path.join(pkg, name)) as f:
                    sources[name] = f.read()
        self.assertEqual(bundle, sources, "run python3 tools/build_demo.py")


if __name__ == "__main__":
    unittest.main()
