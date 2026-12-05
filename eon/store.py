"""SQLite store with numbered, checksummed migrations and a hash-chained audit log."""
import hashlib
import json
import os
import sqlite3

from . import core

MIGRATIONS = [
    (1, """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE events(id TEXT PRIMARY KEY, ts REAL NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL, payload_json TEXT NOT NULL);
CREATE TABLE goals(id TEXT PRIMARY KEY, text TEXT NOT NULL, state TEXT NOT NULL,
  source_type TEXT NOT NULL, source_arg TEXT NOT NULL, every_seconds INTEGER NOT NULL,
  created_ts REAL NOT NULL, updated_ts REAL NOT NULL, next_due_ts REAL);
CREATE TABLE steps(id TEXT PRIMARY KEY, goal_id TEXT NOT NULL REFERENCES goals(id), ordinal INTEGER NOT NULL,
  tool TEXT NOT NULL, args_json TEXT NOT NULL, risk TEXT NOT NULL CHECK(risk IN('read','write','consequential')));
CREATE TABLE predictions(id TEXT PRIMARY KEY, step_id TEXT NOT NULL REFERENCES steps(id), ts REAL NOT NULL, expected_json TEXT NOT NULL);
CREATE TABLE actions(id TEXT PRIMARY KEY, step_id TEXT NOT NULL REFERENCES steps(id), prediction_id TEXT NOT NULL REFERENCES predictions(id),
  requested_ts REAL NOT NULL, finished_ts REAL, outcome TEXT CHECK(outcome IN('OK','FAILED','INTERRUPTED')), output_json TEXT, error TEXT);
CREATE TABLE measurements(id TEXT PRIMARY KEY, prediction_id TEXT NOT NULL REFERENCES predictions(id), action_id TEXT NOT NULL REFERENCES actions(id),
  matched INTEGER NOT NULL, delta_json TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE seen_items(goal_id TEXT NOT NULL REFERENCES goals(id), item_id TEXT NOT NULL, title TEXT NOT NULL, link TEXT,
  first_seen_ts REAL NOT NULL, action_id TEXT NOT NULL, PRIMARY KEY(goal_id,item_id));
CREATE TABLE reports(id TEXT PRIMARY KEY, goal_id TEXT NOT NULL REFERENCES goals(id), ts REAL NOT NULL, did TEXT NOT NULL, found TEXT NOT NULL, needs TEXT NOT NULL);
CREATE TABLE audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail_json TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
"""),
    (2, """
CREATE TABLE goal_origin(
  goal_id TEXT PRIMARY KEY REFERENCES goals(id),
  original_instruction TEXT NOT NULL,
  generated_description TEXT NOT NULL,
  origin TEXT NOT NULL CHECK(origin IN('direct','interpretation','pre_origin_tracking')),
  interpretation_event_id TEXT,
  provenance_json TEXT NOT NULL);
CREATE TRIGGER goal_origin_no_update BEFORE UPDATE ON goal_origin BEGIN SELECT RAISE(ABORT,'goal_origin is append-only'); END;
CREATE TRIGGER goal_origin_no_delete BEFORE DELETE ON goal_origin BEGIN SELECT RAISE(ABORT,'goal_origin is append-only'); END;
INSERT INTO goal_origin SELECT id, text, text, 'pre_origin_tracking', NULL,
  '{"note":"goal existed before origin tracking; original instruction was not recorded separately, this is the text stored at the time"}' FROM goals;
"""),
    (3, """
INSERT OR IGNORE INTO meta(key,value) VALUES('chain_id', lower(hex(randomblob(16))));
"""),
    (4, """
CREATE TABLE evidence(
  id TEXT PRIMARY KEY, goal_id TEXT, action_id TEXT, ts REAL NOT NULL,
  source_type TEXT NOT NULL, source_arg TEXT NOT NULL, url TEXT NOT NULL,
  sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, encoding TEXT NOT NULL,
  payload BLOB NOT NULL, items_json TEXT NOT NULL, parse_ok INTEGER NOT NULL);
CREATE INDEX evidence_goal ON evidence(goal_id, ts);
"""),
    (5, """
ALTER TABLE goals ADD COLUMN state_reason TEXT;
CREATE TABLE goal_folder(goal_id TEXT PRIMARY KEY REFERENCES goals(id), folder TEXT NOT NULL, created_ts REAL NOT NULL);
"""),
]


def _checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode()).hexdigest()


class Store:
    def __init__(self, state_dir: str):
        self.state_dir = state_dir
        os.makedirs(state_dir, exist_ok=True)
        self.path = os.path.join(state_dir, "eon.db")
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            self._migrate()
        except sqlite3.DatabaseError as e:
            self.db.close()
            raise core.EonError(f"state database is unreadable or corrupted ({e}); nothing was changed") from e

    def close(self):
        self.db.close()

    def _applied(self):
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
            return {}
        return {int(r["key"].split("_")[1]): r["value"]
                for r in self.db.execute("SELECT key,value FROM meta WHERE key LIKE 'migration_%'")}

    def _migrate(self):
        applied = self._applied()
        for ver, sql in MIGRATIONS:
            if ver in applied:
                if applied[ver] != _checksum(sql):
                    raise core.EonError(f"migration {ver} checksum mismatch: database was made by different code")
                continue
            self.db.executescript(sql)  # DDL commits implicitly; each migration is one script
            with self.db:
                self.db.execute("INSERT INTO meta(key,value) VALUES(?,?)", (f"migration_{ver}", _checksum(sql)))
                self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(ver),))

    def schema_version(self) -> int:
        return int(self.db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()["value"])

    def audit(self, actor: str, action: str, detail: dict):
        prev = self.db.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = prev["hash"] if prev else "0" * 64
        ts = core.now()
        d = json.dumps(detail, sort_keys=True)
        h = hashlib.sha256(f"{prev_hash}|{ts!r}|{actor}|{action}|{d}".encode()).hexdigest()
        with self.db:
            self.db.execute("INSERT INTO audit(ts,actor,action,detail_json,prev_hash,hash) VALUES(?,?,?,?,?,?)",
                            (ts, actor, action, d, prev_hash, h))

    def audit_verify(self):
        """Return (ok, first_bad_id)."""
        prev_hash = "0" * 64
        for r in self.db.execute("SELECT * FROM audit ORDER BY id"):
            h = hashlib.sha256(f"{prev_hash}|{r['ts']!r}|{r['actor']}|{r['action']}|{r['detail_json']}".encode()).hexdigest()
            if r["prev_hash"] != prev_hash or r["hash"] != h:
                return False, r["id"]
            prev_hash = r["hash"]
        return True, None

    def chain_id(self) -> str:
        return self.db.execute("SELECT value FROM meta WHERE key='chain_id'").fetchone()["value"]

    def anchor_record(self) -> dict:
        """The state of the audit log, small enough to store somewhere this machine cannot silently rewrite."""
        from . import __version__
        import datetime
        row = self.db.execute("SELECT COUNT(*) c, MAX(id) m FROM audit").fetchone()
        head = self.db.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        if head is None:
            raise core.InvalidInput("the audit log is empty; nothing to anchor")
        return {"anchor_version": 1, "chain_id": self.chain_id(), "rows": row["c"], "last_id": row["m"], "head_hash": head["hash"],
                "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "eon": __version__}

    def verify_anchors(self, records: list) -> dict:
        """Check anchors against the log. Findings use these names:
        DIFFERENT_DATABASE  chain_id differs (a different or replaced database)
        TRUNCATED           the log has fewer rows than the anchor recorded, or the anchored row is gone
        ROWS_REMOVED        a row at or before the anchored row was deleted
        HISTORY_CHANGED     the anchored row exists but its hash differs (edit, recompute or rebuild)
        BAD_ANCHOR          the anchor record is malformed
        Rows after the newest anchor are reported as uncovered; nothing about them is claimed."""
        findings, newest = [], None
        mine = self.chain_id()
        total = self.db.execute("SELECT COUNT(*) c FROM audit").fetchone()["c"]
        for i, a in enumerate(records, 1):
            try:
                cid, n, last, head = a["chain_id"], int(a["rows"]), int(a["last_id"]), a["head_hash"]
                if not isinstance(cid, str) or not isinstance(head, str):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                findings.append({"anchor": i, "finding": "BAD_ANCHOR"})
                continue
            if cid != mine:
                findings.append({"anchor": i, "finding": "DIFFERENT_DATABASE"})
                continue
            row = self.db.execute("SELECT hash FROM audit WHERE id=?", (last,)).fetchone()
            if total < n or row is None:
                findings.append({"anchor": i, "finding": "TRUNCATED", "anchor_rows": n, "log_rows": total})
                continue
            upto = self.db.execute("SELECT COUNT(*) c FROM audit WHERE id<=?", (last,)).fetchone()["c"]
            if upto != n:
                findings.append({"anchor": i, "finding": "ROWS_REMOVED", "anchor_rows": n, "rows_up_to_anchor": upto})
            elif row["hash"] != head:
                findings.append({"anchor": i, "finding": "HISTORY_CHANGED", "at_row": last})
            else:
                newest = n if newest is None else max(newest, n)
        return {"ok": not findings, "checked": len(records), "findings": findings,
                "rows_after_newest_good_anchor": None if newest is None else total - newest}

    def event(self, source: str, kind: str, payload: dict, eid: str = None) -> str:
        eid = eid or core.new_id("ev")
        with self.db:
            self.db.execute("INSERT INTO events VALUES(?,?,?,?,?)",
                            (eid, core.now(), source, kind, json.dumps(payload, sort_keys=True)))
        return eid
