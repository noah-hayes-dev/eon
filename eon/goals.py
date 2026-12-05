"""Goal ledger: create, list, show, cancel. State lives in SQLite."""
import json

from . import core

SOURCES = ("hn", "wikipedia", "feed")


def add_goal(store, text: str, source_type: str, source_arg: str, every: str = "daily") -> str:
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
        store.db.execute("INSERT INTO goals VALUES(?,?,?,?,?,?,?,?,?)",
                         (gid, text.strip(), "RUNNING", source_type, source_arg.strip(), core.EVERY[every], t, t, t))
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


def list_goals(store):
    return store.db.execute("SELECT * FROM goals ORDER BY created_ts").fetchall()


def cancel_goal(store, gid: str):
    get_goal(store, gid)
    with store.db:
        store.db.execute("UPDATE goals SET state='ABANDONED', next_due_ts=NULL, updated_ts=? WHERE id=?", (core.now(), gid))
    store.audit("user", "goal.cancel", {"goal": gid})
