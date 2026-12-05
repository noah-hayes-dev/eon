"""Item 4: every goal keeps the user's original instruction and its provenance. Mock model outputs only."""
import json
import sqlite3
import unittest

from eon import goals, interpret as I, pipeline, core
from eon.store import MIGRATIONS, Store
from tests.helpers import StateCase, FakeFetcher, hn_payload
from tests.test_interpret import out, mock

AR = "عايز أتابع أخبار الأمن السيبراني على هاكر نيوز كل يوم"


class TestOriginalInstruction(StateCase):
    def origin(self, gid):
        return goals.get_origin(self.store, gid)

    def test_interpreted_goal_keeps_original_and_provenance(self):
        r = I.interpret(self.store, AR, mock(out(query="الأمن السيبراني")), model_id="mock-1", model_version="v0")
        o = self.origin(r["goal_id"])
        self.assertEqual(o["original_instruction"], AR)                    # the user's own words, byte for byte
        self.assertEqual(o["origin"], "interpretation")
        self.assertEqual(o["interpretation_event_id"], r["event_id"])
        prov = json.loads(o["provenance_json"])
        self.assertEqual(prov["model_id"], "mock-1")
        self.assertTrue(prov["is_mock"])
        self.assertEqual(prov["input_sha256"], r["provenance"]["input_sha256"])
        self.assertEqual(prov["model_output"]["query"], "الأمن السيبراني")

    def test_generated_text_and_original_disagree(self):
        """The model heard 'cybersecurity' where the user said something else. The goal row must show both, never merge them."""
        said = "watch football scores on Hacker News every hour"
        r = I.interpret(self.store, said, mock(out(query="cybersecurity", schedule="hourly")))
        g = goals.get_goal(self.store, r["goal_id"])
        o = self.origin(r["goal_id"])
        self.assertNotIn("football", g["text"])                              # generated description follows the validated spec
        self.assertEqual(o["original_instruction"], said)                    # original untouched
        self.assertNotEqual(o["original_instruction"], o["generated_description"])
        self.assertEqual(o["generated_description"], g["text"])

    def test_direct_goal_original_is_its_text(self):
        gid = goals.add_goal(self.store, "  New posts about ai  ", "hn", "ai", "daily")
        o = self.origin(gid)
        self.assertEqual((o["origin"], o["original_instruction"]), ("direct", "New posts about ai"))
        self.assertIsNone(o["interpretation_event_id"])

    def test_origin_is_append_only(self):
        gid = I.interpret(self.store, AR, mock(out()))["goal_id"]
        for sql in ("UPDATE goal_origin SET original_instruction='x'", "DELETE FROM goal_origin",
                    "UPDATE goal_origin SET generated_description='y'"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.store.db.execute(sql)
        self.assertEqual(self.origin(gid)["original_instruction"], AR)

    def test_cancel_and_tick_never_touch_origin(self):
        r = I.interpret(self.store, AR, mock(out()))
        before = dict(self.origin(r["goal_id"]))
        pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))), only=r["goal_id"], now_ts=core.now() + 10 ** 6)
        goals.cancel_goal(self.store, r["goal_id"])
        self.assertEqual(dict(self.origin(r["goal_id"])), before)

    def test_every_goal_has_an_origin_row(self):
        I.interpret(self.store, AR, mock(out()))
        goals.add_goal(self.store, "x", "hn", "y", "daily")
        n = self.store.db.execute("SELECT COUNT(*) c FROM goals g LEFT JOIN goal_origin o ON o.goal_id=g.id WHERE o.goal_id IS NULL").fetchone()["c"]
        self.assertEqual(n, 0)

    def test_migration_backfills_old_database_honestly(self):
        """Build a version-1 database by hand with a goal in it, open with current code, check the backfill says what it cannot know."""
        import tempfile
        d = tempfile.mkdtemp(prefix="eon-mig-")
        db = sqlite3.connect(d + "/eon.db")
        db.executescript(MIGRATIONS[0][1])
        import hashlib
        db.execute("INSERT INTO meta VALUES('migration_1',?)", (hashlib.sha256(MIGRATIONS[0][1].encode()).hexdigest(),))
        db.execute("INSERT INTO meta VALUES('schema_version','1')")
        db.execute("INSERT INTO goals VALUES('goal_old','Old text','RUNNING','hn','ai',3600,1,1,2)")
        db.commit(); db.close()
        s = Store(d)
        self.addCleanup(s.close)
        o = goals.get_origin(s, "goal_old")
        self.assertEqual(o["origin"], "pre_origin_tracking")
        self.assertIn("not recorded", o["provenance_json"])
        self.assertEqual(s.schema_version(), MIGRATIONS[-1][0])



if __name__ == "__main__":
    unittest.main()
