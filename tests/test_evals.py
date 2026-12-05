"""Contract-check harness checks (not model scoring). Gold labels are used to check the harness and the contract. This is NOT a model result."""
import hashlib
import json
import unittest

from eon import interpret
from evals import contract_check as S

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
        """Regression pin for the 60-of-300 figure (110 before time-of-day instructions were refused with a question): if the agent's tools or the contract change, this moves on purpose."""
        res = S.check(self.rows, {r["scenario_id"]: json.dumps(r["label"]) for r in self.rows})
        self.assertEqual((res["valid_json"], res["schema_valid"], res["accepted"]), (300, 300, 60))

    def test_harness_detects_wrong_outputs(self):
        outs = {r["scenario_id"]: json.dumps(r["label"]) for r in self.rows}
        wrong = dict(self.rows[0]["label"]); wrong["schedule"] = "hourly" if wrong["schedule"] != "hourly" else "daily"
        outs[self.rows[0]["scenario_id"]] = json.dumps(wrong)
        outs[self.rows[1]["scenario_id"]] = "not json"
        del outs[self.rows[2]["scenario_id"]]
        res = S.check(self.rows, outs)
        self.assertEqual(res["valid_json"], 298)
        self.assertEqual(res["missing"], 1)
        self.assertNotIn("exact_match", res)       # model accuracy is not measured here


if __name__ == "__main__":
    unittest.main()
