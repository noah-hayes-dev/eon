"""Scoring for model outputs on data/scenarios_v1.jsonl. Stdlib only.

Metrics (fixed before any model result existed):
  valid_json   : output parses to a JSON object
  schema_valid : valid_json and exactly the goal_v1 keys with allowed values
  exact_match  : schema_valid and every field equals the label; needs_clarification
                 is compared as null vs non-null only (the text is not compared)
  accepted     : the agent contract (eon.interpret.validate) would create a goal
Usage: python -m evals.score PREDICTIONS.jsonl   (one {"scenario_id":..., "output": "<raw model text>"} per line)
       python -m evals.score --gold              (scores the gold labels: a check of the harness, not of any model)"""
import json
import sys

from eon import interpret

DATA = "data/scenarios_v1.jsonl"


def load_rows(path=DATA, split=None):
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    return [r for r in rows if split is None or r["split"] == split]


def same(pred, gold):
    for k in interpret.MODEL_KEYS:
        if k == "needs_clarification":
            if (pred[k] is None) != (gold[k] is None):
                return False
        elif pred[k] != gold[k]:
            return False
    return True


def score(rows, outputs):
    """outputs: dict scenario_id -> raw model output (str/dict/None)."""
    n = len(rows)
    c = {"valid_json": 0, "schema_valid": 0, "exact_match": 0, "accepted": 0, "missing": 0}
    for r in rows:
        raw = outputs.get(r["scenario_id"])
        if raw is None:
            c["missing"] += 1
            continue
        obj, err = interpret.parse_model_output(raw)
        if err:
            continue
        c["valid_json"] += 1
        v = interpret.validate(obj)
        if v["status"] == interpret.REJECTED_INVALID:
            continue
        c["schema_valid"] += 1
        if v["status"] == interpret.ACCEPTED:
            c["accepted"] += 1
        if same(obj, r["label"]):
            c["exact_match"] += 1
    return {"rows": n, **c, **{k + "_rate": (round(c[k] / n, 4) if n else None) for k in ("valid_json", "schema_valid", "exact_match", "accepted")}}


def main(argv):
    rows = load_rows()
    if argv and argv[0] == "--gold":
        res = score(rows, {r["scenario_id"]: json.dumps(r["label"]) for r in rows})
    else:
        with open(argv[0], encoding="utf-8") as f:
            outs = {}
            for l in f:
                if l.strip():
                    d = json.loads(l)
                    outs[d["scenario_id"]] = d["output"]
        res = score(rows, outs)
    print(json.dumps(res, indent=2, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
