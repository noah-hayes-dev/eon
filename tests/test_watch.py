import json
import unittest

from eon import core, watch
from tests.helpers import FakeFetcher, hn_payload

RSS = b"""<?xml version="1.0"?><rss><channel><item><title>One</title><link>http://x/1</link><guid>g1</guid></item>
<item><title>Two</title><link>http://x/2</link></item></channel></rss>"""
ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><id>a1</id><title>A</title><link href="http://y/1"/></entry></feed>"""


class TestWatch(unittest.TestCase):
    def test_hn(self):
        f = FakeFetcher(hn_payload(("1", "First"), ("2", "Second")))
        items = watch.run("hn", "ai agents", f)
        self.assertEqual([i["id"] for i in items], ["1", "2"])
        self.assertIn("hn.algolia.com", f.urls[0])
        self.assertIn("ai+agents", f.urls[0])

    def test_feed_rss(self):
        items = watch.run("feed", "http://x/feed", FakeFetcher(RSS))
        self.assertEqual([i["id"] for i in items], ["g1", "http://x/2"])

    def test_feed_atom(self):
        items = watch.run("feed", "http://y/feed", FakeFetcher(ATOM))
        self.assertEqual(items[0]["link"], "http://y/1")

    def test_wikipedia(self):
        body = json.dumps({"query": {"pages": {"1": {"revisions": [
            {"revid": 11, "timestamp": "2026-12-01T00:00:00Z", "user": "u", "comment": "fix"}]}}}}).encode()
        items = watch.run("wikipedia", "Nile", FakeFetcher(body))
        self.assertEqual(items[0]["id"], "11")

    def test_garbage_is_an_error_not_a_crash(self):
        for st, raw in [("hn", b"not json"), ("feed", b"<html>no</html>"), ("wikipedia", b'{"query":{"pages":{"-1":{"missing":""}}}}')]:
            with self.assertRaises(core.EonError):
                watch.run(st, "http://x" if st == "feed" else "q", FakeFetcher(raw))

    def test_network_error_is_wrapped(self):
        with self.assertRaises(core.EonError):
            watch.run("hn", "q", FakeFetcher(OSError("down")))

    def test_rejects_non_http_url(self):
        with self.assertRaises(core.InvalidInput):
            watch.default_fetcher("file:///etc/passwd")


if __name__ == "__main__":
    unittest.main()
