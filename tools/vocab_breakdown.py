"""Prints the vocabulary-gap tables for data/scenarios_v1.jsonl from the gold labels and the live validator.
Run: python3 tools/vocab_breakdown.py   (from the repo root). Nothing is hand-counted."""
import collections
import json
import sys

sys.path.insert(0, ".")
from eon import interpret as I

rows = [json.loads(l) for l in open("data/scenarios_v1.jsonl", encoding="utf-8")]
res = {r["scenario_id"]: I.validate(dict(r["label"])) for r in rows}
print(f"rows: {len(rows)}   splits: {dict(collections.Counter(r['split'] for r in rows))}\n")
print("| kind | what it asks for | rows | agent outcome | why |")
print("|---|---|---|---|---|")
why = {}
for kind in sorted({r["kind"] for r in rows}):
    rs = [r for r in rows if r["kind"] == kind]
    st = collections.Counter(res[r["scenario_id"]]["status"] for r in rs)
    for status, n in st.items():
        sample = next(r for r in rs if res[r["scenario_id"]]["status"] == status)
        reason = "; ".join(res[sample["scenario_id"]]["reasons"])
        print(f"| {kind} | {sample['label']['action']} | {n} | {status} | {reason} |")
acc = [r for r in rows if res[r["scenario_id"]]["status"] == "ACCEPTED"]
th = sum(1 for r in rows if res[r["scenario_id"]]["status"] == "NEEDS_CLARIFICATION" and r["label"]["time_hint"] and r["label"]["action"] == "watch" and r["label"]["source"])
print(f"\nACCEPTED rows: {len(acc)}. A further {th} watch rows were refused with a question only because they carry a time of day (the agent cannot honour it).")
print("\nschedule among reminders:", dict(collections.Counter(r["label"]["schedule"] for r in rows if r["label"]["action"] == "remind")))
print("\nquoted rows (scenario card text, not real user speech):")
for kind in sorted({r["kind"] for r in rows}):
    for r in [x for x in rows if x["kind"] == kind][:2]:
        print(f"- {r['scenario_id']} [{kind}] \"{r['desc']}\" -> {res[r['scenario_id']]['status']}")
