"""CONTRACT CHECK, not a model scorer. Stdlib only.

Question answered: would the EON agent's contract (eon.interpret.validate) accept this output, and is it well-formed?
  valid_json   : output parses to a JSON object
  schema_valid : valid JSON that passes the schema check (exact keys, allowed values)
  accepted     : the agent would create a goal from it
This file does NOT measure whether a model is right. Model quality (accuracy against the labels, per-language
results, baseline comparison) is scored only by the model lane's evaluation harness, so there is one source of truth.
Usage: python -m evals.contract_check PREDICTIONS.jsonl   (one {"scenario_id":..., "output": "<raw model text>"} per line)
       python -m evals.contract_check --gold               (runs the gold labels: a check of the harness and contract, not of any model)"""
import json
import sys

from eon import interpret

DATA = "data/scenarios_v1.jsonl"


def load_rows(path=DATA, split=None):
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    return [r for r in rows if split is None or r["split"] == split]


def check(rows, outputs):
    """outputs: dict scenario_id -> raw model output (str/dict/None)."""
    n = len(rows)
    c = {"valid_json": 0, "schema_valid": 0, "accepted": 0, "missing": 0}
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
    return {"rows": n, **c, **{k + "_rate": (round(c[k] / n, 4) if n else None) for k in ("valid_json", "schema_valid", "accepted")}}


def main(argv):
    rows = load_rows()
    if argv and argv[0] == "--gold":
        res = check(rows, {r["scenario_id"]: json.dumps(r["label"]) for r in rows})
    else:
        with open(argv[0], encoding="utf-8") as f:
            outs = {}
            for l in f:
                if l.strip():
                    d = json.loads(l)
                    outs[d["scenario_id"]] = d["output"]
        res = check(rows, outs)
    print(json.dumps(res, indent=2, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
