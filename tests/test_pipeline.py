import unittest

from eon import goals, pipeline
from tests.helpers import StateCase, FakeFetcher, hn_payload


class TestPipeline(StateCase):
    def mkgoal(self):
        return goals.add_goal(self.store, "AI news", "hn", "ai", "hourly")

    def test_prediction_precedes_action(self):
        self.mkgoal()
        pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))))
        r = self.store.db.execute("SELECT p.ts pts, a.requested_ts ats FROM predictions p JOIN actions a ON a.prediction_id=p.id").fetchone()
        self.assertLessEqual(r["pts"], r["ats"])
        m = self.store.db.execute("SELECT matched FROM measurements").fetchone()
        self.assertEqual(m["matched"], 1)

    def test_second_tick_reports_only_new(self):
        gid = self.mkgoal()
        res1 = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"), ("2", "B"))))
        self.assertIn("First look", res1["reports"][0]["found"])
        # not due again yet
        self.assertEqual(pipeline.tick(self.store, FakeFetcher())["reports"], [])
        self.store.db.execute("UPDATE goals SET next_due_ts=0")
        self.store.db.commit()
        res2 = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"), ("2", "B"), ("3", "C"))))
        rep = res2["reports"][0]
        self.assertIn("1 new", rep["found"])
        self.assertIn("C", rep["found"])
        self.assertNotIn("A (", rep["found"])
        self.assertEqual(rep["needs"], "Nothing.")
        self.store.db.execute("UPDATE goals SET next_due_ts=0")
        self.store.db.commit()
        res3 = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"), ("2", "B"), ("3", "C"))))
        self.assertEqual(res3["reports"][0]["found"], "Nothing new since the last check.")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) c FROM seen_items WHERE goal_id=?", (gid,)).fetchone()["c"], 3)

    def test_failure_is_reported_and_state_unchanged(self):
        gid = self.mkgoal()
        res = pipeline.tick(self.store, FakeFetcher(OSError("network down")))
        rep = res["reports"][0]
        self.assertIn("failed", rep["found"])
        self.assertIn("network down", rep["needs"])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) c FROM seen_items").fetchone()["c"], 0)
        self.assertEqual(self.store.db.execute("SELECT outcome FROM actions").fetchone()["outcome"], "FAILED")
        self.assertEqual(self.store.db.execute("SELECT matched FROM measurements").fetchone()["matched"], 0)
        # the next attempt is scheduled, not lost
        self.assertIsNotNone(goals.get_goal(self.store, gid)["next_due_ts"])

    def test_interrupted_action_recovered(self):
        self.mkgoal()
        step = self.store.db.execute("SELECT id FROM steps").fetchone()["id"]
        self.store.db.execute("INSERT INTO predictions VALUES('p1',?,1.0,'{}')", (step,))
        self.store.db.execute("INSERT INTO actions(id,step_id,prediction_id,requested_ts) VALUES('a1',?,'p1',2.0)", (step,))
        self.store.db.commit()
        res = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))))
        self.assertEqual(res["interrupted_recovered"], ["a1"])
        row = self.store.db.execute("SELECT outcome FROM actions WHERE id='a1'").fetchone()
        self.assertEqual(row["outcome"], "INTERRUPTED")  # and it was not retried: only the new action fetched
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) c FROM actions").fetchone()["c"], 2)

    def test_audit_chain_survives_a_tick(self):
        self.mkgoal()
        pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))))
        self.assertEqual(self.store.audit_verify(), (True, None))


if __name__ == "__main__":
    unittest.main()
