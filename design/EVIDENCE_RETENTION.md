# Evidence retention (Priority 3)

Status: IMPLEMENTED (schema migration 4). Commands: `eon evidence list|verify|stats|export`.

## The question this answers

A report says "20 items, these three are new". Months later, can someone else check that claim
without trusting EON's database or EON's code?

Before this change: no. EON kept the derived items (`seen_items`) and a report text. If a stored
item were edited, or the parser had been wrong, nothing could be re-derived from the original
response, because the response was thrown away.

Now: every fetch is kept exactly as it arrived, with the url, the source, the time, the size, the
sha256 of the bytes, and the item ids derived from it. `eon evidence export` writes those exact
bytes to a file, so a stranger can hash and parse them with their own tools.

## What is stored, and why compressed

One row per fetch, in the `evidence` table:

| column | meaning |
| --- | --- |
| `id` | `ev_...` |
| `goal_id`, `action_id` | the goal and the action row this fetch belongs to |
| `ts` | when EON stored it |
| `source_type`, `source_arg`, `url` | what was asked for and the exact url fetched |
| `sha256`, `size_bytes` | hash and length of the **uncompressed** response |
| `encoding`, `payload` | `zlib`, the bytes compressed at level 9 |
| `items_json` | item ids derived from the bytes at fetch time |
| `parse_ok` | 1 when the response could be read as the source type, 0 when it could not |

Format choice was measured, not guessed (real fetches, `design/evidence/evidence_size.txt`):

- HN search, 20 hits: 20,305 raw -> 4,505 bytes (22%).
- HN search, longer query: 29,068 raw -> 6,568 bytes (23%).
- Wikipedia 10 revisions: 2,241 raw -> 947 bytes (42%).

Keeping raw bytes was the alternative and is 4-5x larger. Compressing first and hashing the
uncompressed bytes keeps both properties: small on disk, and hashable by anyone who exports it.
One goal checked hourly for 30 days is 720 rows: about 2.9-3.2 MB compressed, 14.6 MB uncompressed.

**Nothing is ever deleted.** There is no prune or delete command, and a test asserts there is none.
Unbounded growth is the deliberate cost, because deleting evidence needs Noah's approval.

## What `eon evidence verify` checks

Read-only, offline (a test asserts `evidence.py` has no fetch call site). For each row:

1. decode the payload (`DECODE_FAILED` if it will not decompress);
2. compare its length with `size_bytes` (`SIZE_MISMATCH`);
3. recompute sha256 and compare with the stored hash (`HASH_MISMATCH`);
4. compare the stored hash with the hash EON wrote into the audit log when it stored the row
   (`NOT_IN_AUDIT`);
5. re-parse the bytes with the same parser and compare the derived item ids with `items_json`
   (`ITEMS_CHANGED`).

Exit code 5 if anything is found. It says "no evidence stored yet" when the table is empty, so an
empty result is never read as a clean bill of health.

Each mutation of the checking code was made and the tests re-run (`design/evidence/evidence_mutations.txt`):
dropping the hash comparison, the audit comparison, the item comparison and the size comparison each
makes at least one test fail, so the tests are the reason the checks exist and not decoration.

## The trust boundary, stated plainly

- **It proves the stored copy is unchanged since EON stored it.** It does not prove the source said
  it: a source that lies is stored faithfully. A verifier who distrusts the source must fetch the
  url again, and the source may legitimately have changed since.
- **It does not prove the report text followed from the evidence.** Each row is linked to its action
  id, so the report can be traced back, but the wording of a report is not hashed.
- **An attacker who can write both the evidence row and the audit log** can edit a payload, recompute
  its hash and rewrite the `evidence.stored` audit row. That breaks the hash chain from that row on,
  which `eon audit-verify` reports, and any anchor taken before the edit also reports it. The same
  limit as the audit log: detection depends on a copy of the chain (an anchor) outside the attacker's
  reach. See `design/AUDIT_ANCHOR_DESIGN.md`.
- **What the fetcher keeps is bytes only.** HTTP status, headers, redirects and the response's own
  timestamps are not stored, because the fetcher does not return them. A response body that is
  identical but served with a different status would be indistinguishable here. Not fixed in this
  milestone; it is a change to the fetcher's return type and belongs with the next fetch change.
- **A response that could not be parsed is still kept** (`parse_ok = 0`), which is the case where
  evidence matters most. Verification then skips the item comparison, because there are no items to
  compare, and the row still gets the hash and audit checks.

## Where it lives

- `eon/watch.py`: `fetch()` returns `(url, raw bytes)` and `parse()` reads them; `run()` is the pair.
  Splitting them is what makes the bytes available to keep. A static test pins the fetch and parse
  call sites to `pipeline.py` only.
- `eon/evidence.py`: `store_raw`, `rows`, `verify`, `stats`, `export`, `audited_hashes`.
- `eon/pipeline.py`: after a fetch, the bytes are stored before the items are recorded, and the
  evidence row's hash goes into the audit log.
- `eon/store.py`: migration 4.

If the process dies between storing the evidence and recording the items, the evidence row exists
with no matching `seen_items` rows. That is the safe direction: the bytes are kept, the goal's next
due time is unchanged, and the next tick re-fetches. No cleanup pass exists and none is needed.

## Reproducing it

`design/evidence/evidence_cli_run.txt` is a real run against the live Hacker News API: a goal, a
tick, `evidence list/stats/verify`, `export` with `sha256sum` and a parse outside EON, then two
attacks on the table (replace the payload; replace it and recompute the row's hash) with the exact
findings and exit codes.
