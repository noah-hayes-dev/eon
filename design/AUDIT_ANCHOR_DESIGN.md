# Audit integrity: what the chain catches, and a design for an external anchor

Status: IMPLEMENTED in v0.1.3+ (`eon anchor`, `eon audit-verify --anchors FILE`, tests/test_anchor.py). The attack experiment (tools/audit_attack_experiment.py, output in design/evidence/audit_attack_experiment.txt) was run BEFORE the anchor existed, on the chain alone; its table below describes the chain alone. The section 'Implemented behaviour and trust boundary' at the end is what the shipped code does.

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

## Implemented behaviour and trust boundary
`eon anchor [--out FILE]` prints one JSON line and appends it to `anchors.jsonl` in the state directory and, if given, to FILE: `{anchor_version, chain_id, rows, last_id, head_hash, at, eon}`. `chain_id` is a random value stored in `meta` by migration 3 (existing databases get one when they upgrade). `eon audit-verify --anchors FILE` walks the chain, then checks every anchor and reports one of: DIFFERENT_DATABASE, TRUNCATED, ROWS_REMOVED, HISTORY_CHANGED, BAD_ANCHOR. It prints how many rows were written after the newest good anchor. Exit code 5 if anything fails.

What the tests prove (tests/test_anchor.py), by attack:
| Attack | Chain alone | With a trustworthy anchor |
|---|---|---|
| Edit a past row | caught (row id reported) | the chain catches it; the anchor catches it only if the anchored row itself was the one changed |
| Edit and recompute the hashes after it | not caught | HISTORY_CHANGED, if the edit is at or before the anchored row |
| Delete the last 1, 3 or 5 rows | not caught | TRUNCATED |
| Delete a row in the middle | caught only if the chain is not recomputed | ROWS_REMOVED or HISTORY_CHANGED |
| Rebuild the whole log through the app's code | not caught | TRUNCATED (row ids keep counting up, so the anchored row id no longer exists) |
| Rebuild with the id counter reset | not caught | HISTORY_CHANGED (same ids, different hashes) |
| Truncate then append forged rows (both id variants) | not caught | TRUNCATED or HISTORY_CHANGED |
| Replace with a different database | not caught | DIFFERENT_DATABASE |
| Replace with a database that copies the chain_id | not caught | HISTORY_CHANGED |

Trust boundary, stated plainly:
1. An anchor is only as trustworthy as where it is stored. `anchors.jsonl` in the state directory sits next to the database, so someone who can rewrite one can rewrite the other. It exists to be copied out. Use `--out` to a location this machine cannot silently change (a separate git checkout that is pushed, a file on another machine, a message to Noah).
2. Rows written after the newest anchor are NOT protected against edit-and-recompute, truncation or rebuild. The test `test_LIMIT_rows_after_the_last_anchor_are_not_protected` asserts that this attack passes, and the verify output states how many rows are uncovered.
3. An attacker who controls the anchor store as well as the database wins. `test_LIMIT_attacker_who_controls_the_anchor_store_wins` asserts that too.
4. Nothing here makes EON detect a lie in the first place: the log proves it did not change since the anchor, not that what it recorded was true.
5. Nothing automatic: nobody runs `eon anchor` unless something runs it. The unprotected window is the time since it was last run and copied out.

Mutation checks: skipping the hash comparison fails 4 tests; skipping the chain_id check fails 1. Skipping the row-count check changes nothing, because a truncated log also loses the anchored row id, so that check is redundant for the cases tested.
