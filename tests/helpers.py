import json
import shutil
import tempfile
import unittest

from eon.store import Store


class StateCase(unittest.TestCase):
    """Every test gets its own state directory, so tests never collide."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="eon-test-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.store = Store(self.dir)
        self.addCleanup(self.store.close)


def hn_payload(*items):
    return json.dumps({"hits": [{"objectID": i, "title": t} for i, t in items]}).encode()


class FakeFetcher:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls = []

    def __call__(self, url, timeout=15):
        self.urls.append(url)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
