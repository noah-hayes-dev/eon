"""Goal ledger: create, list, show, cancel. State lives in SQLite."""
import json

from . import core

SOURCES = ("hn", "wikipedia", "feed")


def add_goal(store, text: str, source_type: str, source_arg: str, every: str = "daily", origin: dict = None) -> str:
    """text is the goal description. origin (from interpret.py) carries the user's original instruction and provenance;
    without it the goal is a direct user command and the text IS the original instruction."""
    if not text.strip():
        raise core.InvalidInput("goal text is empty")
    if source_type not in SOURCES:
        raise core.InvalidInput(f"source must be one of {SOURCES}")
    if not source_arg.strip():
        raise core.InvalidInput("source argument is empty")
    if every not in core.EVERY:
        raise core.InvalidInput(f"every must be one of {tuple(core.EVERY)}")
    gid = core.new_id("goal")
    t = core.now()
    with store.db:
        store.db.execute("INSERT INTO goals(id,text,state,source_type,source_arg,every_seconds,created_ts,updated_ts,next_due_ts)"
                         " VALUES(?,?,?,?,?,?,?,?,?)",
                         (gid, text.strip(), "RUNNING", source_type, source_arg.strip(), core.EVERY[every], t, t, t))
        if origin is None:
            origin = {"origin": "direct", "original_instruction": text.strip(), "interpretation_event_id": None,
                      "provenance": {"entered_by": "user via goal add"}}
        store.db.execute("INSERT INTO goal_origin VALUES(?,?,?,?,?,?)",
                         (gid, origin["original_instruction"], text.strip(), origin["origin"],
                          origin.get("interpretation_event_id"), json.dumps(origin["provenance"], sort_keys=True, ensure_ascii=False)))
        sid = core.new_id("step")
        store.db.execute("INSERT INTO steps VALUES(?,?,?,?,?,?)",
                         (sid, gid, 1, "watch", json.dumps({"source": source_type, "arg": source_arg.strip()}), "read"))
    store.audit("user", "goal.add", {"goal": gid, "source": source_type})
    return gid


def get_goal(store, gid: str):
    row = store.db.execute("SELECT * FROM goals WHERE id=?", (gid,)).fetchone()
    if row is None:
        raise core.InvalidInput(f"no such goal: {gid}")
    return row


def get_origin(store, gid: str):
    return store.db.execute("SELECT * FROM goal_origin WHERE goal_id=?", (gid,)).fetchone()


def list_goals(store):
    return store.db.execute("SELECT * FROM goals ORDER BY created_ts").fetchall()


def cancel_goal(store, gid: str, reason: str = None):
    get_goal(store, gid)
    reason = reason or f"USER_CANCELLED at {core.now():.0f}"
    with store.db:
        store.db.execute("UPDATE goals SET state='ABANDONED', state_reason=?, next_due_ts=NULL, updated_ts=? WHERE id=?",
                         (reason, core.now(), gid))
    store.audit("user", "goal.cancel", {"goal": gid, "reason": reason})
