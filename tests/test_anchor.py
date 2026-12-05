"""Priority 2: external anchoring. Tests the four cases Noah named (edit, truncation, chain rebuild, replacement)
and the limits that remain. The tests that assert something is NOT detected exist so the documentation cannot overclaim."""
import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest

from eon import cli
from eon.store import Store
from tests.helpers import StateCase


def fill(s, n=6):
    for i in range(n):
        s.audit("t", f"a{i}", {"i": i})


def rehash(db, start):
    prev = "0" * 64 if start == 1 else db.execute("SELECT hash FROM audit WHERE id=?", (start - 1,)).fetchone()[0]
    for r in db.execute("SELECT id,ts,actor,action,detail_json FROM audit WHERE id>=? ORDER BY id", (start,)).fetchall():
        h = hashlib.sha256(f"{prev}|{r[1]!r}|{r[2]}|{r[3]}|{r[4]}".encode()).hexdigest()
        db.execute("UPDATE audit SET prev_hash=?, hash=? WHERE id=?", (prev, h, r[0]))
        prev = h
    db.commit()


class TestAnchor(StateCase):
    def setUp(self):
        super().setUp()
        fill(self.store)
        self.anchor = self.store.anchor_record()

    def v(self, anchors=None):
        return self.store.verify_anchors(anchors if anchors is not None else [self.anchor])

    def names(self, res):
        return [f["finding"] for f in res["findings"]]

    def test_clean(self):
        r = self.v()
        self.assertTrue(r["ok"])
        self.assertEqual(r["rows_after_newest_good_anchor"], 0)
        self.assertEqual(self.store.audit_verify(), (True, None))
        self.assertEqual(len(self.anchor["chain_id"]), 32)

    # 1 historical edit
    def test_edit_is_caught_by_the_chain_not_the_anchor_unless_recomputed(self):
        self.store.db.execute("UPDATE audit SET detail_json='{\"i\": 99}' WHERE id=3"); self.store.db.commit()
        self.assertEqual(self.store.audit_verify(), (False, 3))     # chain catches it
        self.assertTrue(self.v()["ok"])                              # the anchor alone does not: the anchored row itself is unchanged

    def test_edit_with_recompute_is_caught_by_the_anchor(self):
        self.store.db.execute("UPDATE audit SET detail_json='{\"i\": 99}' WHERE id=3"); rehash(self.store.db, 3)
        self.assertEqual(self.store.audit_verify(), (True, None))    # the chain is fooled
        self.assertEqual(self.names(self.v()), ["HISTORY_CHANGED"])

    # 2 truncation
    def test_truncation_caught(self):
        for keep in (5, 3, 1):
            d = tempfile.mkdtemp(); s = Store(d); fill(s); a = s.anchor_record()
            s.db.execute("DELETE FROM audit WHERE id>?", (keep,)); s.db.commit()
            self.assertEqual(s.audit_verify(), (True, None), "the chain alone is fooled by truncation")
            self.assertEqual([f["finding"] for f in s.verify_anchors([a])["findings"]], ["TRUNCATED"], keep)
            s.close()

    def test_row_removed_from_the_middle_caught(self):
        self.store.db.execute("DELETE FROM audit WHERE id=2"); self.store.db.commit()
        self.assertNotEqual(self.names(self.v()), [])

    # 3 chain rebuild. Two variants: through the app's own code (row ids keep counting up) and by an attacker who
    # also resets the id counter. Both are caught, under different names.
    def test_rebuild_of_whole_log_caught(self):
        self.store.db.execute("DELETE FROM audit"); self.store.db.commit()
        fill(self.store)
        self.assertEqual(self.store.audit_verify(), (True, None))
        self.assertEqual(self.names(self.v()), ["TRUNCATED"])        # anchored row id 6 no longer exists (ids now 7 to 12)

    def test_rebuild_with_id_counter_reset_caught(self):
        self.store.db.execute("DELETE FROM audit"); self.store.db.execute("DELETE FROM sqlite_sequence WHERE name='audit'"); self.store.db.commit()
        fill(self.store)
        self.assertEqual(self.store.audit_verify(), (True, None))
        self.assertEqual(self.names(self.v()), ["HISTORY_CHANGED"])

    def test_truncate_then_append_forged_rows_caught(self):
        self.store.db.execute("DELETE FROM audit WHERE id>4"); self.store.db.commit()
        fill(self.store, 3)
        self.assertEqual(self.store.audit_verify(), (True, None))
        self.assertEqual(self.names(self.v()), ["TRUNCATED"])

    def test_truncate_then_append_with_id_counter_reset_caught(self):
        self.store.db.execute("DELETE FROM audit WHERE id>4"); self.store.db.execute("UPDATE sqlite_sequence SET seq=4 WHERE name='audit'"); self.store.db.commit()
        fill(self.store, 3)
        self.assertEqual(self.store.audit_verify(), (True, None))
        self.assertEqual(self.names(self.v()), ["HISTORY_CHANGED"])

    # 4 replacement
    def test_replacement_by_a_different_database_caught(self):
        d = tempfile.mkdtemp(); other = Store(d); fill(other, 6)
        self.addCleanup(other.close)
        self.assertEqual(other.audit_verify(), (True, None))
        self.assertEqual(self.names(other.verify_anchors([self.anchor])), ["DIFFERENT_DATABASE"])

    def test_replacement_that_copies_chain_id_still_caught_by_hash(self):
        d = tempfile.mkdtemp(); other = Store(d); self.addCleanup(other.close)
        other.db.execute("UPDATE meta SET value=? WHERE key='chain_id'", (self.store.chain_id(),)); other.db.commit()
        fill(other, 6)
        self.assertEqual(self.names(other.verify_anchors([self.anchor])), ["HISTORY_CHANGED"])

    # limits that remain: asserted so they stay documented
    def test_LIMIT_rows_after_the_last_anchor_are_not_protected(self):
        fill(self.store, 4)                                          # rows 7 to 10, after the anchor
        self.store.db.execute("UPDATE audit SET detail_json='{\"forged\": 1}' WHERE id=9"); rehash(self.store.db, 9)
        r = self.v()
        self.assertTrue(r["ok"])                                     # NOT detected: the anchor cannot see past itself
        self.assertEqual(r["rows_after_newest_good_anchor"], 4)      # but the report says how many rows are uncovered

    def test_LIMIT_attacker_who_controls_the_anchor_store_wins(self):
        self.store.db.execute("DELETE FROM audit"); self.store.db.commit()
        fill(self.store, 6)
        forged = self.store.anchor_record()                          # attacker writes a matching anchor too
        self.assertTrue(self.v([forged])["ok"])                      # NOT detected

    def test_newest_of_several_anchors_governs_uncovered_count(self):
        fill(self.store, 3); a2 = self.store.anchor_record(); fill(self.store, 2)
        r = self.v([self.anchor, a2])
        self.assertTrue(r["ok"])
        self.assertEqual(r["rows_after_newest_good_anchor"], 2)

    def test_bad_anchor_records(self):
        r = self.v([{"rows": 1}, {"chain_id": 5, "rows": "x", "last_id": 1, "head_hash": "h"}, None])
        self.assertEqual(self.names(r), ["BAD_ANCHOR"] * 3)

    def test_empty_log_cannot_be_anchored(self):
        d = tempfile.mkdtemp(); s = Store(d); self.addCleanup(s.close)
        from eon import core
        with self.assertRaises(core.InvalidInput):
            s.anchor_record()


class TestAnchorCli(StateCase):
    def run_cli(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--state", self.dir, "--json", *argv])
        return code, buf.getvalue()

    def test_anchor_then_verify_then_truncate(self):
        fill(self.store); self.store.close()
        out_file = os.path.join(self.dir, "elsewhere.jsonl")
        code, o = self.run_cli("anchor", "--out", out_file)
        self.assertEqual(code, 0)
        rec = json.loads(o)
        with open(out_file) as f:
            self.assertEqual(json.loads(f.readline()), rec)
        with open(os.path.join(self.dir, "anchors.jsonl")) as f:
            self.assertEqual(json.loads(f.readline()), rec)
        code, o = self.run_cli("audit-verify", "--anchors", out_file)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(o)["anchors"]["findings"], [])
        code, o = self.run_cli("audit-verify")
        self.assertEqual(code, 0)                                    # chain only
        self.assertIsNone(json.loads(o)["anchors"])
        s = Store(self.dir)
        s.db.execute("DELETE FROM audit WHERE id>3"); s.db.commit(); s.close()
        code, o = self.run_cli("audit-verify")
        self.assertEqual(code, 0)                                    # chain alone still fooled, and says so in text mode
        code, o = self.run_cli("audit-verify", "--anchors", out_file)
        self.assertEqual(code, 5)
        self.assertEqual(json.loads(o)["anchors"]["findings"][0]["finding"], "TRUNCATED")
        self.store = Store(self.dir)

    def test_malformed_anchor_line_is_reported(self):
        fill(self.store); self.store.close()
        bad = os.path.join(self.dir, "bad.jsonl")
        with open(bad, "w") as f:
            f.write("not json\n")
        code, o = self.run_cli("audit-verify", "--anchors", bad)
        self.assertEqual(code, 5)
        self.store = Store(self.dir)


if __name__ == "__main__":
    unittest.main()
