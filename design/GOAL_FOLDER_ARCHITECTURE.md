# Folder-per-goal architecture (IMPLEMENTED, schema migration 5)

Principle: a restarted process recovers the goal's actual recorded state. It never infers continuity from anything it cannot read back from disk, and when what it reads disagrees with itself it stops and says so.

## What each goal must keep, where it lives today, and where it will live

| Requirement | Today (v0.1.3, SQLite) | Gap today | Folder design (`goals/<NNNN>-<slug>/`) |
|---|---|---|---|
| Original instruction | `goal_origin.original_instruction` (append-only, tested) | none | `GOAL.md` (mirror), ledger stays authoritative |
| Current state | `goals.state` (RUNNING, ABANDONED, BLOCKED), `updated_ts` | no reason stored with the state | `STATE.json`: state, state_reason, last_tick, head hash |
| Execution history | `actions` (request, finish, outcome), audit rows | none | `LOG.md` mirror, one section per tick |
| Predictions | `predictions` table | only one fixed prediction ("fetch ok, new items unknown") | `ticks/tNNNN/prediction.json` |
| Observations | `seen_items` (id, title, link, first seen) | titles and links only; the fetched source payload is NOT kept | `ticks/tNNNN/observation.json` |
| Evidence | audit chain; `measurements` (matched, delta) | raw fetched payload not retained, so a past report cannot be re-checked against what was fetched | `ticks/tNNNN/evidence/` raw payload plus its SHA-256, hash recorded in the ledger |
| Outputs | `reports` (did, found, needs) | none | `artifacts/` and `LOG.md` |
| Errors and stopping reasons | `actions.error`; audit detail for cancel/block | a cancel has no reason field; BLOCKED reason lives only in audit detail | `STATE.json.state_reason` and `errors/` |
| Next scheduled action | `goals.next_due_ts`, `every_seconds` | none | `STATE.json.next_due` |

The three "gap" cells in the middle column are real and are the reasons to build folders: evidence retention, a stored stopping reason, and a richer prediction.

## Layout
```
goals/0001-watch-hn-ai-agents/
  GOAL.md            original instruction, generated description, origin, source, interval, status (readable mirror)
  STATE.json         authoritative resume point (see below)
  LOG.md             one section per tick: Did / Found / Needs you (readable mirror)
  ticks/t0001/       prediction.json, observation.json, evidence/<payload> + .sha256
  artifacts/         outputs produced for the user
  errors/            one file per failed action
  quarantine/        half-written files moved aside by recovery, never deleted
```
STATE.json fields: schema_version, goal_id, state, state_reason, last_tick, last_tick_ts, next_due, seen_hash (hash of the seen-item set), audit_head_at_tick, written_ts.

## Authority
STATE.json is authoritative for resume. The SQLite ledger is authoritative for history and holds the audit chain. GOAL.md and LOG.md are mirrors a person can read; resume ignores edits to them, because editing Markdown must not break the chain. The original instruction is read from the ledger, never from GOAL.md.

## Write order (one tick)
1. write evidence and artifact to temp files; 2. rename them into place; 3. write STATE.json (temp then rename); 4. append the ledger row recording the SHA-256 of STATE.json. A crash after any step leaves a state that step 4's hash will not match.

## Resume
`eon resume <goal-id>`: read STATE.json, read the ledger's last "folder written" row for that goal, compare hashes and the audit head. Match: continue. Mismatch: refuse the automatic resume, report which side is ahead, mark the goal with state_reason "folder and ledger disagree". Folder missing: report it and offer rebuild from the ledger (history survives; evidence payloads do not).

`eon resume <goal-id> --recover`: the one explicit way forward. Re-run that tick from the ledger's last good row, move the half-written files into `quarantine/`, append an audit row "folder.recovered" with the old and new hashes. Needs a person or a CLI call; it never runs by itself.

## Stopping reasons (every non-running state must carry one)
USER_CANCELLED (with time), BLOCKED_INVALID_STATE (what failed validation), FOLDER_LEDGER_MISMATCH, SOURCE_FAILING (N consecutive failed ticks, last error), NEEDS_USER (a question waiting). A goal in any of these shows the reason in `eon status` and in its next report's "Needs you".

## Tests that must exist before the capability is called implemented
1. folder created with the expected files; 2. a kill test at each write boundary (after temp files, after rename, after STATE.json, before the ledger row), each leaving a refused resume and a working `--recover`; 3. hand-edited STATE.json is refused; 4. two goals share no files; 5. folder deleted while the ledger is intact: reported, no crash; 6. after recovery the audit chain verifies and the next tick runs; 7. a restarted process shows the same state, next_due and seen set as before the kill (no invented continuity).

## Known limits
Folders do not fix audit truncation (design/AUDIT_ANCHOR_DESIGN.md). In the browser the tree is virtual (IndexedDB). Evidence retention costs disk and may hold third-party content; a retention limit and a note about what is stored belong in the README before it ships.

## Implemented behaviour (v0.1.4)

Built as specified above, with four decisions worth naming:

1. **STATE.json is a projection of the ledger, not a second source of truth.** `--recover` rebuilds it
   from SQLite (state, reason, next due, seen set, audit head) and appends a `folder.recovered` audit
   row carrying the old and new hashes. The crashed tick's files are moved to `quarantine/`, never
   deleted. So recovery restores the recorded state; it does not resurrect an uncommitted tick's files.
2. **The kill is real.** `EON_CRASH_AT` names a write boundary and the process SIGKILLs itself there,
   so there is no exception handler, no `atexit`, no flush. The tests assert `returncode == -9`. This
   is a test hook in production code; it does nothing unless the variable is set.
3. **SOURCE_FAILING is shown, not a stop.** After three failed checks in a row the goal keeps its
   RUNNING state and carries `state_reason = "SOURCE_FAILING: N checks in a row failed, last: ..."`,
   which clears on the next success. Stopping a goal because a feed was down for three hours would be
   worse than telling the user. NEEDS_USER has no producer yet and is not implemented.
4. **A mismatch is recorded when someone looks.** `eon resume` is read-only; the CLI writes the
   `FOLDER_LEDGER_MISMATCH` reason and a `folder.mismatch` audit row when it refuses. Nothing checks
   the folder on every tick, so a mismatch sits unnoticed until a resume or a report is asked for.

What `eon resume` compares: STATE.json's own hash against the ledger's last `folder.written` (or
`folder.recovered`) row, the seen-set hash, the audit hash STATE.json points at (so a rebuilt chain
is noticed), and the next due time. Any disagreement refuses the resume with the finding named.

Limits, unchanged from the design: folders do not fix audit truncation
(`design/AUDIT_ANCHOR_DESIGN.md`), the browser demo has no filesystem tree (IndexedDB only), and
evidence files in `ticks/` duplicate what the `evidence` table holds, which is a deliberate second
copy of the raw bytes at the point of use.

Mutation checks (`design/evidence/folder_mutations.txt`): dropping the STATE.json-versus-ledger
comparison, making the crash hook a no-op, and leaving half-written files in place each make at least
one test fail.

A real run is in `design/evidence/folder_cli_run.txt`: a live tick, the folder tree, `resume` agreeing,
a SIGKILL mid-write (`returncode=-9`), `resume` refusing with exit 5, `--recover` quarantining the
half-written STATE.json, `resume` agreeing again, and the audit chain verifying.
