import unittest

from eon import core, goals
from tests.helpers import StateCase


class TestGoals(StateCase):
    def test_add_and_list(self):
        gid = goals.add_goal(self.store, "AI news", "hn", "ai", "daily")
        rows = goals.list_goals(self.store)
        self.assertEqual([r["id"] for r in rows], [gid])
        self.assertEqual(rows[0]["state"], "RUNNING")
        self.assertEqual(rows[0]["every_seconds"], 86400)

    def test_cancel(self):
        gid = goals.add_goal(self.store, "x", "hn", "ai")
        goals.cancel_goal(self.store, gid)
        g = goals.get_goal(self.store, gid)
        self.assertEqual(g["state"], "ABANDONED")
        self.assertIsNone(g["next_due_ts"])

    def test_rejects_bad_input(self):
        for args in [("", "hn", "ai", "daily"), ("t", "nope", "ai", "daily"), ("t", "hn", " ", "daily"), ("t", "hn", "ai", "yearly")]:
            with self.assertRaises(core.InvalidInput):
                goals.add_goal(self.store, *args)

    def test_unknown_goal(self):
        with self.assertRaises(core.InvalidInput):
            goals.get_goal(self.store, "goal_missing")


if __name__ == "__main__":
    unittest.main()
