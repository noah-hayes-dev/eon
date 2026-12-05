"""Folder per goal: a resume point a restarted process can read, and a place a person can look.

STATE.json is the resume point. The SQLite ledger stays authoritative for history and holds the
audit chain; GOAL.md and LOG.md are mirrors. A mismatch between STATE.json and the ledger is never
resolved silently: `eon resume` refuses and `eon resume --recover` is the one explicit way forward.

The write order is: temp files, rename, STATE.json (temp then rename), then the ledger row that
records STATE.json's hash. A crash after any step leaves a state the ledger row will not match.

EON_CRASH_AT is a test hook: when it names a boundary, the process SIGKILLs itself there, so the
crash tests exercise a real kill rather than an exception."""
import hashlib
import json
import os
import re
import signal

from . import core, evidence

STATE = "STATE.json"
BOUNDARIES = ("after_temps", "after_rename", "after_state", "before_ledger")


def _crash(point):
    if os.environ.get("EON_CRASH_AT") == point:
        os.kill(os.getpid(), signal.SIGKILL)


def _sha(b) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(path, data: bytes):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _rename_all(paths):
    for p in paths:
        os.replace(p + ".tmp", p)


def root(store) -> str:
    return os.path.join(store.state_dir, "goals")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:40].strip("-") or "goal")


def folder_for(store, goal) -> str:
    """Assign once, then never renumber."""
    row = store.db.execute("SELECT folder FROM goal_folder WHERE goal_id=?", (goal["id"],)).fetchone()
    if row:
        return os.path.join(root(store), row["folder"])
    n = store.db.execute("SELECT COUNT(*) c FROM goal_folder").fetchone()["c"] + 1
    name = f"{n:04d}-{_slug(goal['text'])}"
    with store.db:
        store.db.execute("INSERT INTO goal_folder VALUES(?,?,?)", (goal["id"], name, core.now()))
    return os.path.join(root(store), name)


def seen_hash(store, gid) -> str:
    ids = sorted(r["item_id"] for r in store.db.execute("SELECT item_id FROM seen_items WHERE goal_id=?", (gid,)).fetchall())
    return _sha("\n".join(ids).encode())


def _audit_head(store):
    r = store.db.execute("SELECT id, hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    return (r["id"], r["hash"]) if r else (0, None)


def state_dict(store, goal, tick_no, next_due, audit_head):
    return {"schema_version": 1, "goal_id": goal["id"], "state": goal["state"],
            "state_reason": goal["state_reason"], "last_tick": tick_no, "last_tick_ts": core.now(),
            "next_due": None if next_due is None else round(float(next_due), 6),
            "seen_hash": seen_hash(store, goal["id"]), "audit_head_at_tick": audit_head[1],
            "audit_head_id_at_tick": audit_head[0], "written_ts": core.now()}


def goal_md(store, goal) -> bytes:
    o = store.db.execute("SELECT * FROM goal_origin WHERE goal_id=?", (goal["id"],)).fetchone()
    lines = [f"# {goal['text']}", "",
             f"- goal id: `{goal['id']}`",
             f"- state: {goal['state']}" + (f" ({goal['state_reason']})" if goal["state_reason"] else ""),
             f"- original instruction: {o['original_instruction'] if o else '(not recorded)'}",
             f"- origin: {o['origin'] if o else 'unknown'}",
             f"- source: {goal['source_type']} {goal['source_arg']}",
             f"- every: {goal['every_seconds']} seconds",
             f"- next check: {goal['next_due_ts']}", "",
             "This file is a readable mirror. Resume reads STATE.json and the ledger, never this file."]
    return ("\n".join(lines) + "\n").encode()


def log_section(tick_no, report, new_count, fetched) -> bytes:
    return (f"\n## tick {tick_no:04d} ({core.now():.0f})\n\n"
            f"Did:       {report['did']}\nFound:     {report['found']}\nNeeds you: {report['needs']}\n"
            f"\nfetched {fetched} items, {new_count} new\n").encode()


def write_tick(store, goal, tick_no, prediction, items, new_items, evidence_id, report, next_due):
    """Write one tick's folder. Returns the STATE.json hash. Crashes at EON_CRASH_AT if it is set."""
    folder = folder_for(store, goal)
    tick = os.path.join(folder, "ticks", f"t{tick_no:04d}")
    files = {}
    files[os.path.join(tick, "prediction.json")] = json.dumps(prediction, indent=2, sort_keys=True).encode()
    files[os.path.join(tick, "observation.json")] = json.dumps({"fetched": len(items), "new": [i["id"] for i in new_items],
                                                               "items": items}, indent=2, sort_keys=True).encode()
    if evidence_id:
        raw = evidence.raw_bytes(store, evidence_id)
        files[os.path.join(tick, "evidence", f"{evidence_id}.raw")] = raw
        files[os.path.join(tick, "evidence", f"{evidence_id}.sha256")] = (_sha(raw) + "\n").encode()
    if report["needs"] != "Nothing.":
        files[os.path.join(folder, "errors", f"t{tick_no:04d}.txt")] = (report["needs"] + "\n").encode()
    files[os.path.join(folder, "GOAL.md")] = goal_md(store, goal)
    log_path = os.path.join(folder, "LOG.md")
    old_log = b""
    if os.path.exists(log_path):
        with open(log_path, "rb") as f:
            old_log = f.read()
    files[log_path] = old_log + log_section(tick_no, report, len(new_items), len(items))
    os.makedirs(os.path.join(folder, "artifacts"), exist_ok=True)
    os.makedirs(os.path.join(folder, "quarantine"), exist_ok=True)
    st = state_dict(store, goal, tick_no, next_due, _audit_head(store))
    st_bytes = json.dumps(st, indent=2, sort_keys=True).encode()
    paths = sorted(files)
    for p in paths:
        _write(p, files[p])
    _crash("after_temps")
    _rename_all(paths)
    _crash("after_rename")
    _write(os.path.join(folder, STATE), st_bytes)
    os.replace(os.path.join(folder, STATE) + ".tmp", os.path.join(folder, STATE))
    _crash("after_state")
    _crash("before_ledger")
    store.audit("eon", "folder.written", {"goal": goal["id"], "folder": os.path.basename(folder), "tick": tick_no,
                                          "state_sha256": _sha(st_bytes), "evidence": evidence_id})
    return _sha(st_bytes)


def _last_folder_row(store, gid):
    for r in store.db.execute("SELECT id,action,detail_json FROM audit WHERE action IN ('folder.written','folder.recovered') ORDER BY id DESC").fetchall():
        d = json.loads(r["detail_json"])
        if d.get("goal") == gid:
            return {"id": r["id"], "action": r["action"], "detail": d,
                    "state_sha256": d.get("state_sha256") or d.get("new_state_sha256")}
    return None


def read_state(folder):
    p = os.path.join(folder, STATE)
    if not os.path.exists(p):
        return None, None
    with open(p, "rb") as f:
        raw = f.read()
    try:
        return json.loads(raw), raw
    except ValueError:
        return None, raw


def resume(store, gid):
    """Compare STATE.json with the ledger. Read-only. Never repairs anything."""
    goal = store.db.execute("SELECT * FROM goals WHERE id=?", (gid,)).fetchone()
    if goal is None:
        raise core.InvalidInput(f"no such goal: {gid}")
    folder = folder_for(store, goal)
    st, raw = read_state(folder)
    last = _last_folder_row(store, gid)
    out = {"goal": gid, "folder": folder, "ok": True, "finding": None, "state": st,
           "ledger_state_sha256": last["state_sha256"] if last else None}
    if not os.path.isdir(folder):
        out.update(ok=False, finding="FOLDER_MISSING")
    elif st is None:
        out.update(ok=False, finding="STATE_MISSING" if raw is None else "STATE_UNREADABLE")
    elif last is None:
        out.update(ok=False, finding="NO_LEDGER_ROW")
    elif _sha(raw) != last["state_sha256"]:
        out.update(ok=False, finding="STATE_DOES_NOT_MATCH_LEDGER")
    elif st.get("seen_hash") != seen_hash(store, gid):
        out.update(ok=False, finding="SEEN_SET_DOES_NOT_MATCH_STATE")
    elif st.get("audit_head_at_tick") and not store.db.execute("SELECT 1 FROM audit WHERE hash=?", (st["audit_head_at_tick"],)).fetchone():
        out.update(ok=False, finding="AUDIT_HEAD_NOT_IN_CHAIN")
    elif st.get("next_due") is not None and goal["next_due_ts"] is not None and abs(st["next_due"] - goal["next_due_ts"]) > 1e-6:
        out.update(ok=False, finding="NEXT_DUE_DOES_NOT_MATCH_STATE")
    return out


def recover(store, gid):
    """The one explicit way forward: rebuild STATE.json from the ledger, quarantine what was half-written."""
    goal = store.db.execute("SELECT * FROM goals WHERE id=?", (gid,)).fetchone()
    if goal is None:
        raise core.InvalidInput(f"no such goal: {gid}")
    folder = folder_for(store, goal)
    st, raw = read_state(folder)
    old_sha = _sha(raw) if raw is not None else None
    quarantined = []
    qdir = os.path.join(folder, "quarantine")
    os.makedirs(qdir, exist_ok=True)
    stamp = f"{core.now():.0f}"
    for base, _dirs, names in os.walk(folder):
        if base == qdir:
            continue
        for n in names:
            if n.endswith(".tmp") or (base == folder and n == STATE and old_sha is not None):
                src = os.path.join(base, n)
                dst = os.path.join(qdir, f"{stamp}-{os.path.relpath(src, folder).replace(os.sep, '_')}")
                os.replace(src, dst)
                quarantined.append(os.path.basename(dst))
    tick_no = store.db.execute("SELECT COUNT(*) c FROM reports WHERE goal_id=?", (gid,)).fetchone()["c"]
    st2 = state_dict(store, goal, tick_no, goal["next_due_ts"], _audit_head(store))
    st_bytes = json.dumps(st2, indent=2, sort_keys=True).encode()
    _write(os.path.join(folder, STATE), st_bytes)
    os.replace(os.path.join(folder, STATE) + ".tmp", os.path.join(folder, STATE))
    with store.db:
        store.db.execute("UPDATE goals SET state_reason=NULL, updated_ts=? WHERE id=? AND state_reason='FOLDER_LEDGER_MISMATCH'", (core.now(), gid))
    store.audit("eon", "folder.recovered", {"goal": gid, "old_state_sha256": old_sha, "new_state_sha256": _sha(st_bytes),
                                            "quarantined": quarantined, "tick": tick_no})
    return {"goal": gid, "folder": folder, "old_state_sha256": old_sha, "new_state_sha256": _sha(st_bytes),
            "quarantined": quarantined, "tick": tick_no}
