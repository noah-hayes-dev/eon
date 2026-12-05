"""One tick: for each due goal run PREDICT -> ACT -> MEASURE -> LEARN(record) -> REPORT.

Only the 'watch' tool exists. REASON is not implemented (one fixed step per goal)."""
import json

from . import core, evidence, folders, goals, watch


def recover_interrupted(store):
    """Any action with a request but no result was cut off. Mark it INTERRUPTED. Never retried here."""
    rows = store.db.execute("SELECT id FROM actions WHERE finished_ts IS NULL").fetchall()
    with store.db:
        for r in rows:
            store.db.execute("UPDATE actions SET finished_ts=?, outcome='INTERRUPTED', error='process ended before a result was recorded' WHERE id=?",
                             (core.now(), r["id"]))
    for r in rows:
        store.audit("eon", "action.interrupted", {"action": r["id"]})
    return [r["id"] for r in rows]


def due_goals(store, now_ts, only=None):
    q = "SELECT * FROM goals WHERE state='RUNNING' AND next_due_ts IS NOT NULL AND next_due_ts<=?"
    args = [now_ts]
    if only:
        q += " AND id=?"
        args.append(only)
    return store.db.execute(q + " ORDER BY next_due_ts", args).fetchall()


def tick_goal(store, goal, fetcher):
    gid = goal["id"]
    step = store.db.execute("SELECT * FROM steps WHERE goal_id=? ORDER BY ordinal LIMIT 1", (gid,)).fetchone()
    first_run = store.db.execute("SELECT COUNT(*) c FROM seen_items WHERE goal_id=?", (gid,)).fetchone()["c"] == 0 and \
        store.db.execute("SELECT COUNT(*) c FROM actions a JOIN steps s ON s.id=a.step_id WHERE s.goal_id=? AND a.outcome='OK'", (gid,)).fetchone()["c"] == 0
    # PREDICT: written before the action
    pid = core.new_id("pred")
    expected = {"fetch": "ok", "new_items": "unknown"}
    with store.db:
        store.db.execute("INSERT INTO predictions VALUES(?,?,?,?)", (pid, step["id"], core.now(), json.dumps(expected)))
    # ACT
    aid = core.new_id("act")
    with store.db:
        store.db.execute("INSERT INTO actions(id,step_id,prediction_id,requested_ts) VALUES(?,?,?,?)", (aid, step["id"], pid, core.now()))
    store.audit("eon", "action.request", {"action": aid, "tool": "watch", "source": goal["source_type"]})
    items, error = None, None
    url, raw, kept = None, None, None
    try:
        url, raw = watch.fetch(goal["source_type"], goal["source_arg"], fetcher)
        items = watch.parse(goal["source_type"], raw)
    except core.EonError as e:
        error = str(e)
    # record the outcome, and new items, in one transaction
    new = []
    if raw is not None:  # the bytes arrived: keep them even when they could not be read
        kept = evidence.store_raw(store, goal_id=gid, action_id=aid, source_type=goal["source_type"],
                                  source_arg=goal["source_arg"], url=url, raw=raw, items=items,
                                  parse_ok=error is None)
    with store.db:
        if error is None:
            for it in items:
                exists = store.db.execute("SELECT 1 FROM seen_items WHERE goal_id=? AND item_id=?", (gid, it["id"])).fetchone()
                if not exists:
                    store.db.execute("INSERT INTO seen_items VALUES(?,?,?,?,?,?)", (gid, it["id"], it["title"], it["link"], core.now(), aid))
                    new.append(it)
            store.db.execute("UPDATE actions SET finished_ts=?, outcome='OK', output_json=? WHERE id=?",
                             (core.now(), json.dumps({"fetched": len(items), "new": len(new)}), aid))
        else:
            store.db.execute("UPDATE actions SET finished_ts=?, outcome='FAILED', error=? WHERE id=?", (core.now(), error, aid))
        # MEASURE
        matched = 1 if error is None else 0
        store.db.execute("INSERT INTO measurements VALUES(?,?,?,?,?,?)",
                         (core.new_id("meas"), pid, aid, matched, json.dumps({"expected_fetch": "ok", "actual_fetch": "ok" if matched else "failed"}), core.now()))
        # schedule: success or failure, try again after one interval
        next_due = core.now() + goal["every_seconds"]
        store.db.execute("UPDATE goals SET next_due_ts=?, updated_ts=? WHERE id=?", (next_due, core.now(), gid))
    store.audit("eon", "action.finish", {"action": aid, "outcome": "OK" if error is None else "FAILED"})
    report = write_report(store, goal, items, new, error, first_run)
    if error is None:
        clear_source_failure(store, gid)
    else:
        note_source_failure(store, gid, error)
    tick_no = store.db.execute("SELECT COUNT(*) c FROM reports WHERE goal_id=?", (gid,)).fetchone()["c"]
    fresh = store.db.execute("SELECT * FROM goals WHERE id=?", (gid,)).fetchone()
    folders.write_tick(store, fresh, tick_no, expected, items or [], new, kept["evidence_id"] if kept else None,
                       report, next_due)
    return report


def consecutive_failures(store, gid):
    rows = store.db.execute("SELECT a.outcome FROM actions a JOIN steps s ON s.id=a.step_id WHERE s.goal_id=? "
                            "ORDER BY a.requested_ts DESC", (gid,)).fetchall()
    n = 0
    for r in rows:
        if r["outcome"] != "FAILED":
            break
        n += 1
    return n


def note_source_failure(store, gid, error):
    """A run of failed checks is a reason to show the user, not a reason to stop trying."""
    n = consecutive_failures(store, gid)
    if n >= 3:
        reason = f"SOURCE_FAILING: {n} checks in a row failed, last: {error}"
        with store.db:
            store.db.execute("UPDATE goals SET state_reason=?, updated_ts=? WHERE id=?", (reason, core.now(), gid))
        store.audit("eon", "goal.source_failing", {"goal": gid, "failures": n})


def clear_source_failure(store, gid):
    row = store.db.execute("SELECT state_reason FROM goals WHERE id=?", (gid,)).fetchone()
    if row and (row["state_reason"] or "").startswith("SOURCE_FAILING"):
        with store.db:
            store.db.execute("UPDATE goals SET state_reason=NULL WHERE id=?", (gid,))


def write_report(store, goal, items, new, error, first_run):
    src = f"{goal['source_type']} '{goal['source_arg']}'"
    if error is None:
        did = f"Checked {src}: read {len(items)} items."
        if first_run:
            o = goals.get_origin(store, goal["id"])
            for d in (json.loads(o["provenance_json"]).get("discarded") or []) if o else []:
                did += f" Not honoured: {d['field']} '{d['value']}' ({d['reason']})."
        if first_run:
            found = f"First look. {len(items)} items recorded as the starting point. Latest: " + "; ".join(i["title"] for i in items[:3])
        elif new:
            found = f"{len(new)} new since last check: " + "; ".join(f"{i['title']} ({i['link']})" for i in new[:10])
        else:
            found = "Nothing new since the last check."
        needs = "Nothing."
    else:
        did = f"Tried to check {src}."
        found = "Nothing. The check failed, so the stored list is unchanged."
        needs = f"Your attention: {error}. EON will try again at the next interval."
    rid = core.new_id("rep")
    with store.db:
        store.db.execute("INSERT INTO reports VALUES(?,?,?,?,?,?)", (rid, goal["id"], core.now(), did, found, needs))
    return {"report_id": rid, "goal_id": goal["id"], "did": did, "found": found, "needs": needs}


def block_if_corrupt(store, goal):
    """A goal row that fails the same checks add_goal applies is never executed. Returns a report or None."""
    bad = None
    if goal["source_type"] not in goals.SOURCES:
        bad = f"unsupported source_type {goal['source_type']!r}"
    elif not str(goal["source_arg"]).strip():
        bad = "empty source_arg"
    elif goal["every_seconds"] not in core.EVERY.values():
        bad = f"invalid interval {goal['every_seconds']!r}"
    if bad is None:
        return None
    with store.db:
        store.db.execute("UPDATE goals SET state='BLOCKED', state_reason=?, next_due_ts=NULL, updated_ts=? WHERE id=?",
                         (f"BLOCKED_INVALID_STATE: {bad}", core.now(), goal["id"]))
    store.audit("eon", "goal.blocked", {"goal": goal["id"], "reason": bad})
    rid = core.new_id("rep")
    did, found, needs = "Did not run this goal.", "Nothing.", f"Your attention: the stored goal is invalid ({bad}). It is blocked, not deleted."
    with store.db:
        store.db.execute("INSERT INTO reports VALUES(?,?,?,?,?,?)", (rid, goal["id"], core.now(), did, found, needs))
    return {"report_id": rid, "goal_id": goal["id"], "did": did, "found": found, "needs": needs}


def tick(store, fetcher=watch.default_fetcher, only=None, now_ts=None):
    interrupted = recover_interrupted(store)
    reports = []
    for g in due_goals(store, now_ts if now_ts is not None else core.now(), only):
        reports.append(block_if_corrupt(store, g) or tick_goal(store, g, fetcher))
    return {"interrupted_recovered": interrupted, "reports": reports}
