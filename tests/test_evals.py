"""Harness checks. Gold labels are used to check the harness and the contract. This is NOT a model result."""
import hashlib
import json
import unittest

from eon import interpret
from evals import score as S

SCEN_SHA = None  # filled by a test that pins the file


class TestGold(unittest.TestCase):
    def setUp(self):
        self.rows = S.load_rows()

    def test_dataset_shape(self):
        self.assertEqual(len(self.rows), 300)
        self.assertEqual(len({r["scenario_id"] for r in self.rows}), 300)

    def test_dataset_hash_pinned(self):
        with open(S.DATA, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(),
                             "b7a7dc4dfdf9120a3a0dca7c39cef801e3d98c554ce72afaa8be2cf07db46555")

    def test_schema_file_matches_validator(self):
        with open("schema/goal_v1.json", encoding="utf-8") as f:
            sch = json.load(f)
        self.assertEqual(tuple(sch["required"]), interpret.MODEL_KEYS)
        self.assertEqual(tuple(x for x in sch["properties"]["action"]["enum"]), interpret.ACTIONS)
        self.assertEqual(tuple(x for x in sch["properties"]["source"]["enum"] if x), interpret.MODEL_SOURCES)
        self.assertEqual(tuple(x for x in sch["properties"]["schedule"]["enum"] if x), interpret.MODEL_SCHEDULES)
        self.assertEqual(tuple(x for x in sch["properties"]["time_hint"]["enum"] if x), interpret.TIME_HINTS)

    def test_every_gold_label_is_schema_valid(self):
        for r in self.rows:
            self.assertNotEqual(interpret.validate(dict(r["label"]))["status"], interpret.REJECTED_INVALID, r["scenario_id"])

    def test_gold_through_contract_exact_counts(self):
        """Regression pin for the 110-of-300 figure: if the agent's tools or the contract change, this moves on purpose."""
        res = S.score(self.rows, {r["scenario_id"]: json.dumps(r["label"]) for r in self.rows})
        self.assertEqual((res["valid_json"], res["schema_valid"], res["exact_match"], res["accepted"]), (300, 300, 300, 110))

    def test_harness_detects_wrong_outputs(self):
        outs = {r["scenario_id"]: json.dumps(r["label"]) for r in self.rows}
        wrong = dict(self.rows[0]["label"]); wrong["schedule"] = "hourly" if wrong["schedule"] != "hourly" else "daily"
        outs[self.rows[0]["scenario_id"]] = json.dumps(wrong)
        outs[self.rows[1]["scenario_id"]] = "not json"
        del outs[self.rows[2]["scenario_id"]]
        res = S.score(self.rows, outs)
        self.assertEqual(res["valid_json"], 298)
        self.assertEqual(res["missing"], 1)
        self.assertEqual(res["exact_match"], 297)

    def test_clarification_text_not_compared(self):
        g = {"action": "watch", "source": "hackernews", "query": None, "url": None, "schedule": "daily", "time_hint": None, "needs_clarification": "what topic?"}
        p = dict(g, needs_clarification="which topic do you mean")
        self.assertTrue(S.same(p, g))
        self.assertFalse(S.same(dict(p, needs_clarification=None), g))

    def test_split_hand_made_ten_rows(self):
        rows = self.rows[:10]
        outs = {r["scenario_id"]: json.dumps(r["label"]) for r in rows}
        for r in rows[:3]:
            bad = dict(r["label"]); bad["action"] = "unknown" if bad["action"] != "unknown" else "watch"
            outs[r["scenario_id"]] = json.dumps(bad)
        self.assertEqual(S.score(rows, outs)["exact_match"], 7)


if __name__ == "__main__":
    unittest.main()
