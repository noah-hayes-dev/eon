"""Evidence retention: keep the raw bytes EON fetched, so a later report can be re-checked.

The payload is stored exactly as fetched (zlib-compressed, hash of the uncompressed bytes),
with the url, the source, the time, and the item ids derived from it. `verify` recomputes the
hash, decodes the payload, re-parses it with the same parser, and compares the derived items
with the ones recorded at fetch time. Nothing here deletes anything."""
import hashlib
import json
import zlib

from . import core, watch

ENCODING = "zlib"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def store_raw(store, *, goal_id, action_id, source_type, source_arg, url, raw, items, parse_ok):
    """Record one fetched response. Returns the evidence row as a dict (payload excluded)."""
    eid = core.new_id("ev")
    ids = [it["id"] for it in items or []]
    payload = zlib.compress(raw, 9)
    with store.db:
        store.db.execute("INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (eid, goal_id, action_id, core.now(), source_type, source_arg, url,
                          _sha(raw), len(raw), ENCODING, payload, json.dumps(ids), 1 if parse_ok else 0))
    rec = {"evidence_id": eid, "url": url, "sha256": _sha(raw), "size_bytes": len(raw),
           "stored_bytes": len(payload), "items": len(ids), "parse_ok": bool(parse_ok)}
    store.audit("eon", "evidence.stored", {"evidence": eid, "goal": goal_id, "action": action_id,
                                           "url": url, "sha256": rec["sha256"], "size_bytes": len(raw)})
    return rec


def rows(store, goal_id=None):
    q = "SELECT id,goal_id,action_id,ts,source_type,source_arg,url,sha256,size_bytes,encoding,payload,items_json,parse_ok FROM evidence"
    args = []
    if goal_id:
        q += " WHERE goal_id=?"
        args.append(goal_id)
    return store.db.execute(q + " ORDER BY ts", args).fetchall()


def audited_hashes(store):
    """sha256 values EON recorded in the audit log when it stored evidence."""
    out = {}
    for r in store.db.execute("SELECT detail_json FROM audit WHERE action='evidence.stored'").fetchall():
        d = json.loads(r["detail_json"])
        out[d.get("evidence")] = d.get("sha256")
    return out


def verify(store, goal_id=None):
    """Re-check every stored payload. Read-only. Findings say what no longer matches."""
    audit = audited_hashes(store)
    findings, checked = [], 0
    for r in rows(store, goal_id):
        checked += 1
        f = []
        try:
            payload = bytes(r["payload"])
            raw = zlib.decompress(payload) if r["encoding"] == ENCODING else None
        except zlib.error:
            raw = None
        if raw is None:
            f.append("DECODE_FAILED")
        else:
            if len(raw) != r["size_bytes"]:
                f.append("SIZE_MISMATCH")
            if _sha(raw) != r["sha256"]:
                f.append("HASH_MISMATCH")
        if audit.get(r["id"]) != r["sha256"]:
            f.append("NOT_IN_AUDIT")
        if raw is not None and r["parse_ok"]:
            try:
                ids = [it["id"] for it in watch.parse_items(r["source_type"], raw)]
            except (core.EonError, KeyError, ValueError, TypeError):
                ids = None
            if ids != json.loads(r["items_json"]):
                f.append("ITEMS_CHANGED")
        for x in f:
            findings.append({"evidence": r["id"], "goal": r["goal_id"], "finding": x})
    return {"ok": not findings, "checked": checked, "findings": findings}


def stats(store, goal_id=None):
    rs = rows(store, goal_id)
    return {"count": len(rs),
            "raw_bytes": sum(r["size_bytes"] for r in rs),
            "stored_bytes": sum(len(bytes(r["payload"])) for r in rs),
            "first_ts": min((r["ts"] for r in rs), default=None),
            "last_ts": max((r["ts"] for r in rs), default=None)}


def raw_bytes(store, evidence_id) -> bytes:
    r = store.db.execute("SELECT payload, encoding FROM evidence WHERE id=?", (evidence_id,)).fetchone()
    if r is None:
        raise core.InvalidInput(f"no evidence {evidence_id}")
    return zlib.decompress(bytes(r["payload"])) if r["encoding"] == ENCODING else bytes(r["payload"])


def export(store, evidence_id, path):
    """Write the exact bytes that were fetched, so anyone can hash and parse them outside EON."""
    r = store.db.execute("SELECT * FROM evidence WHERE id=?", (evidence_id,)).fetchone()
    if r is None:
        raise core.InvalidInput(f"no evidence {evidence_id}")
    raw = zlib.decompress(bytes(r["payload"])) if r["encoding"] == ENCODING else bytes(r["payload"])
    with open(path, "wb") as fh:
        fh.write(raw)
    store.audit("eon", "evidence.exported", {"evidence": evidence_id, "path": path, "sha256": _sha(raw)})
    return {"evidence_id": evidence_id, "path": path, "sha256": _sha(raw), "size_bytes": len(raw),
            "url": r["url"], "source_type": r["source_type"], "source_arg": r["source_arg"]}
