# EON

EON keeps checking something for you across days and tells you what changed.

You give it a goal and a public source. Each time it runs ("a tick") it looks at the source, remembers what it saw last time, and writes a short report: what it did, what it found, and what it needs from you. State is kept in a local SQLite file, so it picks up where it stopped after a restart.

This is version 0.1.3. It is small. The list below is everything it does.

## What it does today

- Keeps goals in a local SQLite database (add, list, show, cancel).
- Watches three kinds of source: Hacker News search, the edit history of a Wikipedia page, and RSS or Atom feeds.
- On each tick: writes a prediction before it acts, fetches the source, records the outcome, compares it with the prediction, and saves what is new.
- Writes a report with three parts: Did, Found, Needs you.
- Records a failed check as failed, leaves its stored list unchanged, and says so in "Needs you".
- Marks an action that was cut off mid-way as INTERRUPTED the next time it starts. It does not retry it.
- Keeps a hash-chained audit log and can detect if a past entry was altered.
- `eon anchor` writes a record you can keep somewhere this machine cannot rewrite, and `eon audit-verify --anchors` uses it to catch truncation, a rebuilt log or a replaced database. What it cannot catch is written in `design/AUDIT_ANCHOR_DESIGN.md`.
- Keeps the raw response behind every check, compressed, with its url, time, size and SHA-256, so a past report can be re-checked later (`eon evidence list`, `verify`, `stats`, `export`). Nothing is ever deleted.
- Gives each goal a folder: `STATE.json` is the resume point, `GOAL.md` and `LOG.md` are readable mirrors, each tick keeps its prediction, observation and evidence, and `eon resume` refuses if the folder and the ledger disagree. `eon resume --recover` rebuilds the folder from the ledger and moves half-written files to `quarantine/` instead of deleting them.
- Records why a goal stopped or is struggling: `USER_CANCELLED`, `BLOCKED_INVALID_STATE`, `FOLDER_LEDGER_MISMATCH`, and `SOURCE_FAILING` after three failed checks in a row.
- Refuses a time of day with a question instead of accepting the instruction and ignoring that part of it (`design/TIME_HINT_DECISION.md`).
- Applies numbered, checksummed database migrations and refuses to open a database made by different code.

`eon capabilities` prints this list from the code, with the tests that back each item.

- Validates a model's JSON output before any goal exists (`eon goal propose`, contract in `contract/eon.interpretation.1.json`, path explained in `design/MODEL_TO_AGENT.md`). The tests for this use hand-written mock outputs. No trained model is connected.
- Blocks a stored goal whose source or interval is invalid instead of running it.

## What it does not do

- It does not use a language model. It does not plan, reason or understand free text. You tell it the source with a flag.
- It does not run in the background. Something else (cron, a timer, you) has to run `eon tick`.
- It has no approval queue, no shell tool, no memory of facts beyond items it has seen, and no self-improvement. These are planned, not built.
- It has no web interface yet.

## Try it

Needs Python 3.10 or newer. No other packages.

```sh
python3 -m eon goal add "New AI agent posts on Hacker News" --hn "ai agents" --every hourly
python3 -m eon tick
python3 -m eon tick --goal GOAL_ID --force   # run again now to see "nothing new" or the new items
python3 -m eon report GOAL_ID
python3 -m eon status
python3 -m eon evidence list                 # the raw responses it kept, with hashes
python3 -m eon resume GOAL_ID                # does the goal's folder still agree with the ledger?
python3 -m eon anchor --out /path/offsite.jsonl   # a record to keep off this machine
```

State is stored in `~/.local/share/eon` (or `$EON_HOME`, or `--state DIR`). Add `--json` before the command for machine-readable output.

## Tests

```sh
python3 -m unittest discover -s tests -t . -v
```

The tests use a fake fetcher and need no network. Each test gets its own state directory.

## Known limits

- Tested on Python 3.10.12 only. The CI file lists 3.10 to 3.13 but has not run yet.
- A source that changes its format will make a check fail. EON reports this, it does not guess.
- The Wikipedia source uses English Wikipedia only.

## License

MIT. See LICENSE.

## Where things are
- `docs/` is the published demo site (GitHub Pages): only `index.html`, `worker.js` and `eon_bundle.json`. A test keeps it that way.
- `design/` holds design notes, the vocabulary breakdown and recorded evidence. These are not published on the demo site.
