# Audit integrity: what the chain catches, and a design for an external anchor

Status: DESIGN. The anchor is not implemented. The experiment below ran against the current code (tools/audit_attack_experiment.py, output in design/evidence/audit_attack_experiment.txt).

## What exists today
Each audit row stores prev_hash and hash = SHA-256(prev_hash | ts | actor | action | detail). `eon audit-verify` walks the rows from the first and recomputes.

## The three attacks are different
| Attack | What the attacker does | Today's `audit-verify` | With an external anchor |
|---|---|---|---|
| A. Edit history | change a past row, leave the rest | CAUGHT at that row (experiment case 1) | caught |
| B. Truncation | delete the last N rows | NOT caught (cases 2, 3: `(True, None)`) | CAUGHT if N reaches back past the last anchor (row count falls below anchored count) |
| C. Edit and recompute | change a row and recompute every hash after it | NOT caught (case 4) | CAUGHT for rows at or before the last anchor (anchored hash no longer matches); NOT caught for rows after it |
| D. Full replacement | swap in a different, internally consistent database or rebuild the log | NOT caught (cases 5, 6) | CAUGHT if the anchor store was out of the attacker's reach; NOT caught otherwise |

Plain reading: the chain alone detects only crude edits (A). Anything done by someone who can read this open-source code and write the database file passes. The chain is tamper-evident against accident and careless edits, not against a deliberate attacker with file access.

## Design: external anchor
An anchor is a small record of the log's state, stored somewhere the EON machine cannot silently rewrite:

    {"chain_id": "<random id made when the database was created>", "rows": 412, "last_id": 412, "head_hash": "<hex>", "at": "<utc time>", "eon": "<version>"}

1. `chain_id`: a random value stored in `meta` at creation and included in every anchor. A replacement database has a different chain_id, so case D by naive replacement is visible.
2. `eon anchor`: prints the anchor line and appends it to a local file `anchors.log`. A local file alone is NOT an anchor (the same attacker can edit it). It exists to be copied out.
3. Where it goes (free, no new accounts beyond ones Noah already has):
   - a commit to a separate public GitHub repo (git history is append-only for anyone who cloned it, and timestamps are GitHub's, not the laptop's), or
   - the same line sent to Noah's phone or email, where he can see a missing or odd one.
4. `eon audit-verify --anchors FILE`: besides the chain walk, for each anchor check (a) chain_id equals the database's, (b) rows is not above the current count, (c) the row with id last_id has hash head_hash. Report which check failed: "truncated", "history changed after anchor N", or "different database".
5. Cadence: after every tick that wrote rows, or every N rows. The unprotected window is exactly the rows since the last anchor. A cadence of "every tick" means an attacker can only forge after the most recent tick.

## What stays unsolved
- Rows written after the last anchor are protected only by the chain (attack A), not against B, C, D.
- If the attacker also controls the anchor store, no anchor helps.
- A signing key kept on the same machine does not help: the attacker who can edit the file can read the key. Signing only helps if the key lives elsewhere. It is not proposed here.
- Anchoring proves the log did not change since the anchor, not that what was logged was true.

## What would be built, in order (not started)
1. chain_id in meta (migration), 2. `eon anchor`, 3. `--anchors` in audit-verify with the three named failure messages, 4. tests that replay cases 1 to 6 from the experiment and assert the table above, including that C and D after the last anchor are NOT caught (so the doc cannot overclaim).
