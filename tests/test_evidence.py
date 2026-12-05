"""Priority 3: evidence retention. The raw response is kept, so a past report can be re-checked later.
The tests that assert what is NOT caught are there so the documentation cannot overclaim."""
import contextlib
import io
import json
import os
import tempfile
import unittest
import zlib

from eon import cli, evidence, goals, pipeline
from tests.helpers import StateCase, FakeFetcher, hn_payload


def run_cli(argv, fetcher=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(argv, fetcher=fetcher) if fetcher else cli.main(argv)
    return rc, out.getvalue() + err.getvalue()


class TestEvidence(StateCase):
    def mkgoal(self, text="AI news", arg="ai"):
        return goals.add_goal(self.store, text, "hn", arg, "hourly")

    def tick(self, payload=None):
        with self.store.db:
            self.store.db.execute("UPDATE goals SET next_due_ts=0")
        return pipeline.tick(self.store, FakeFetcher(payload if payload is not None else hn_payload(("1", "A"), ("2", "B"))))

    def one(self):
        rows = evidence.rows(self.store)
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_raw_bytes_are_kept_exactly(self):
        self.mkgoal()
        payload = hn_payload(("1", "A"), ("2", "B"))
        self.tick(payload)
        r = self.one()
        self.assertEqual(zlib.decompress(bytes(r["payload"])), payload)
        self.assertEqual(r["sha256"], evidence._sha(payload))
        self.assertEqual(r["size_bytes"], len(payload))
        self.assertEqual(json.loads(r["items_json"]), ["1", "2"])
        self.assertEqual(r["url"], "https://hn.algolia.com/api/v1/search_by_date?query=ai&tags=story&hitsPerPage=20")
        self.assertEqual(r["parse_ok"], 1)

    def test_evidence_hash_is_in_the_audit_chain(self):
        self.mkgoal()
        self.tick()
        r = self.one()
        aud = [json.loads(x["detail_json"]) for x in self.store.db.execute("SELECT detail_json FROM audit WHERE action='evidence.stored'").fetchall()]
        self.assertEqual(len(aud), 1)
        self.assertEqual(aud[0]["sha256"], r["sha256"])
        self.assertEqual(aud[0]["evidence"], r["id"])
        ok, bad = self.store.audit_verify()
        self.assertTrue(ok, bad)

    def test_verify_passes_on_untouched_evidence(self):
        self.mkgoal()
        self.tick()
        v = evidence.verify(self.store)
        self.assertTrue(v["ok"], v["findings"])
        self.assertEqual(v["checked"], 1)

    def test_tampered_payload_is_caught_by_the_hash(self):
        self.mkgoal()
        self.tick()
        eid = self.one()["id"]
        other = zlib.compress(b'{"hits":[{"objectID":"999","title":"injected"}]}', 9)
        with self.store.db:
            self.store.db.execute("UPDATE evidence SET payload=? WHERE id=?", (other, eid))
        v = evidence.verify(self.store)
        self.assertFalse(v["ok"])
        self.assertIn("HASH_MISMATCH", [f["finding"] for f in v["findings"]])

    def test_tamper_with_recomputed_hash_is_caught_by_the_audit_row(self):
        """An attacker who can write the evidence table can recompute the stored hash. The hash in the
        audit chain is the copy they also have to rewrite, which the chain and any anchor expose."""
        self.mkgoal()
        self.tick()
        r = self.one()
        other = b'{"hits":[{"objectID":"999","title":"injected"}]}'
        with self.store.db:
            self.store.db.execute("UPDATE evidence SET payload=?, sha256=?, size_bytes=?, items_json=? WHERE id=?",
                                  (zlib.compress(other, 9), evidence._sha(other), len(other), json.dumps(["999"]), r["id"]))
        v = evidence.verify(self.store)
        self.assertEqual([f["finding"] for f in v["findings"]], ["NOT_IN_AUDIT"])

    def test_changed_size_metadata_is_caught(self):
        """Metadata can be edited without touching the payload; the recorded size is checked against the bytes."""
        self.mkgoal()
        self.tick()
        with self.store.db:
            self.store.db.execute("UPDATE evidence SET size_bytes=size_bytes+7")
        v = evidence.verify(self.store)
        self.assertEqual([f["finding"] for f in v["findings"]], ["SIZE_MISMATCH"])

    def test_changed_item_list_is_caught(self):
        self.mkgoal()
        self.tick()
        with self.store.db:
            self.store.db.execute("UPDATE evidence SET items_json=?", (json.dumps(["1"]),))
        v = evidence.verify(self.store)
        self.assertIn("ITEMS_CHANGED", [f["finding"] for f in v["findings"]])

    def test_unreadable_response_is_still_kept(self):
        self.mkgoal()
        res = self.tick(b"<html>not json</html>")
        self.assertIn("could not read the response", res["reports"][0]["needs"])
        r = self.one()
        self.assertEqual(r["parse_ok"], 0)
        self.assertEqual(zlib.decompress(bytes(r["payload"])), b"<html>not json</html>")
        self.assertTrue(evidence.verify(self.store)["ok"])  # nothing to re-parse, so nothing to compare

    def test_verify_is_offline(self):
        """Verification must not touch the network: it re-reads stored bytes only."""
        self.mkgoal()
        self.tick()

        self.assertTrue(evidence.verify(self.store)["ok"])
        # and the module has no fetch call site at all
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "eon", "evidence.py")) as f:
            self.assertNotIn("fetch(", f.read())

    def test_export_gives_bytes_anyone_can_hash(self):
        self.mkgoal()
        payload = hn_payload(("1", "A"))
        self.tick(payload)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "raw.json")
            r = evidence.export(self.store, self.one()["id"], path)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), payload)
            self.assertEqual(r["sha256"], evidence._sha(payload))

    def test_stats(self):
        self.mkgoal()
        self.tick()
        st = evidence.stats(self.store)
        self.assertEqual(st["count"], 1)
        self.assertEqual(st["raw_bytes"], self.one()["size_bytes"])
        self.assertLess(st["stored_bytes"], st["raw_bytes"])

    def test_cli_list_verify_stats_export(self):
        self.mkgoal()
        self.tick()
        eid = self.one()["id"]
        rc, out = run_cli(["--state", self.dir, "--json", "evidence", "list"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(json.loads(out)), 1)
        self.assertNotIn("payload", json.loads(out)[0])
        rc, out = run_cli(["--state", self.dir, "evidence", "verify"])
        self.assertEqual(rc, 0)
        self.assertIn("problems: 0", out)
        rc, out = run_cli(["--state", self.dir, "evidence", "stats"])
        self.assertEqual(rc, 0)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.json")
            rc, out = run_cli(["--state", self.dir, "evidence", "export", eid, "--out", path])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.getsize(path) > 0)

    def test_cli_verify_exits_5_on_a_problem(self):
        self.mkgoal()
        self.tick()
        with self.store.db:
            self.store.db.execute("UPDATE evidence SET items_json='[]'")
        rc, out = run_cli(["--state", self.dir, "evidence", "verify"])
        self.assertEqual(rc, 5)
        self.assertIn("ITEMS_CHANGED", out)

    def test_nothing_is_deleted(self):
        """No prune or delete command exists: retention is unbounded by design, and deletion needs approval."""
        self.mkgoal()
        for i in range(3):
            self.tick(hn_payload((str(i), "t")))
        self.assertEqual(len(evidence.rows(self.store)), 3)
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "eon", "evidence.py")) as f:
            src = f.read()
        self.assertNotIn("DELETE FROM", src.upper())
        self.assertNotIn("def prune", src)
        self.assertNotIn("def delete", src)
        with self.assertRaises(SystemExit) as cm:
            run_cli(["--state", self.dir, "evidence", "prune"])
        self.assertEqual(cm.exception.code, 2)
