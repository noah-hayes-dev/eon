# How the model connects to the agent (and how to reproduce every claim here)

No model is connected. Nothing in this repository calls one. The path below is the interface a future model will have to pass through; every test uses hand-written outputs.

## The path, one step per file
1. `schema/goal_v1.json`: the seven fields a model must output. A test checks it matches the validator.
2. `eon/interpret.py`: `interpret(store, sentence, model_callable)`. Parses the model's text, validates every field itself, then decides. Outcomes: ACCEPTED, NEEDS_CLARIFICATION, REJECTED_INVALID, UNSUPPORTED, NOT_A_GOAL, DUPLICATE, MODEL_UNAVAILABLE. Only ACCEPTED creates a goal. Confidence is never read.
3. `eon/goals.py` `add_goal`: stores the goal and, in the same transaction, `goal_origin` (the sentence the user said, the generated description, the provenance). `goal_origin` cannot be updated or deleted.
4. `eon/pipeline.py`: runs only goals whose stored source and interval pass the same checks, and only the read-only watch tool.
5. Contract text: `contract/eon.interpretation.1.json`. Data: `data/scenarios_v1.jsonl` (300 generated scenario cards, hash in `data/MANIFEST.json`).

## Reproduce (Python 3.10 or newer, no packages)
```
python3 -m unittest discover -s tests -t . -v          # all tests
python3 -m evals.contract_check --gold                 # gold labels through the contract: 110 of 300 accepted
python3 tools/vocab_breakdown.py                       # the vocabulary gap tables
python3 tools/capability_report.py                     # capabilities in three buckets, each line with its tests
python3 tools/audit_attack_experiment.py               # six attacks on the audit log
EO=$(mktemp -d); python3 -m eon --state $EO goal propose "watch Hacker News for ai every day" \
  --model-output '{"action":"watch","source":"hackernews","query":"ai","url":null,"schedule":"daily","time_hint":null,"needs_clarification":null}'
python3 -m eon --state $EO goal show GOAL_ID_FROM_ABOVE   # prints your instruction and the generated description separately
```

## What is not in this repository
- Any trained model or checkpoint (none exists).
- The model lane's training data splits (train_v2, dev_v2, test_v2, heldout_handwritten) and its evaluation harness. Their counts appear in `data/MANIFEST.json` as claims, not as reproducible files.
- Model quality scoring. `evals/contract_check.py` answers only whether the agent accepts an output. It does not say whether a model is right.
