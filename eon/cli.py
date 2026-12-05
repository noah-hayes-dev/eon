"""Command line. Every command has --json for tests and scripts."""
import argparse
import json
import os
import sys
import datetime

from . import __version__, core, evidence, folders, goals, interpret, pipeline, watch
from .capabilities import CAPABILITIES
from .store import Store

EXIT_OK, EXIT_BAD_INPUT, EXIT_INTERNAL = 0, 2, 5


def _ts(t):
    return None if t is None else datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def _state_dir(args):
    return args.state or os.environ.get("EON_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share", "eon")


def _print(args, obj, text):
    print(json.dumps(obj, indent=2, sort_keys=True) if args.json else text)


def render_report(r):
    return f"Did:       {r['did']}\nFound:     {r['found']}\nNeeds you: {r['needs']}"


def _not_honoured(o):
    disc = json.loads(o["provenance_json"]).get("discarded") or []
    return "".join(f"\nnot honoured: {d['field']}={d['value']!r} ({d['reason']})" for d in disc)


def build_parser():
    p = argparse.ArgumentParser(prog="eon", description="EON: a long-horizon agent core (rules-based, no language model).")
    p.add_argument("--state", help="state directory (default: $EON_HOME or ~/.local/share/eon)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("goal").add_subparsers(dest="sub", required=True)
    a = g.add_parser("add")
    a.add_argument("text")
    src = a.add_mutually_exclusive_group(required=True)
    src.add_argument("--hn", metavar="QUERY", help="watch Hacker News stories matching QUERY")
    src.add_argument("--wikipedia", metavar="TITLE", help="watch the edit history of a Wikipedia page")
    src.add_argument("--feed", metavar="URL", help="watch an RSS or Atom feed")
    a.add_argument("--every", default="daily", choices=list(core.EVERY))
    pr = g.add_parser("propose", help="validate a model's JSON output for a sentence and create a goal only if it passes")
    pr.add_argument("text", help="the user's original sentence")
    pr.add_argument("--model-output", required=True, help="the model's raw JSON output, or @FILE to read it from a file")
    pr.add_argument("--model-id", default="unspecified")
    g.add_parser("list")
    s = g.add_parser("show"); s.add_argument("id")
    c = g.add_parser("cancel"); c.add_argument("id")
    t = sub.add_parser("tick", help="run one step for every goal that is due")
    t.add_argument("--goal")
    t.add_argument("--force", action="store_true", help="run the goal now even if it is not due yet")
    r = sub.add_parser("report"); r.add_argument("id")
    sub.add_parser("status")
    sub.add_parser("capabilities")
    av = sub.add_parser("audit-verify")
    av.add_argument("--anchors", metavar="FILE", help="also check anchor records (one JSON object per line) made by `eon anchor`")
    rs = sub.add_parser("resume", help="check that a goal's folder agrees with the ledger; --recover is the one explicit repair")
    rs.add_argument("id")
    rs.add_argument("--recover", action="store_true", help="rebuild STATE.json from the ledger and quarantine half-written files")
    ev = sub.add_parser("evidence", help="the raw responses EON fetched: list, verify, stats, export")
    evs = ev.add_subparsers(dest="sub", required=True)
    for name, hlp in (("list", "one line per stored response"), ("verify", "re-hash and re-parse every stored response"),
                      ("stats", "count and bytes kept")):
        q = evs.add_parser(name, help=hlp)
        q.add_argument("--goal")
    ee = evs.add_parser("export", help="write the exact bytes that were fetched to a file")
    ee.add_argument("id")
    ee.add_argument("--out", required=True)
    an = sub.add_parser("anchor", help="print the audit log's anchor record and append it to anchors.jsonl in the state directory")
    an.add_argument("--out", metavar="FILE", help="also append the record to FILE (put FILE somewhere this machine cannot rewrite)")
    return p


def main(argv=None, fetcher=watch.default_fetcher):
    args = build_parser().parse_args(argv)
    store = None
    try:
        store = Store(_state_dir(args))
        return _run(args, store, fetcher)
    except core.InvalidInput as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except core.EonError as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_INTERNAL
    finally:
        if store is not None:
            store.close()


def _run(args, store, fetcher):
    if args.cmd == "goal":
        if args.sub == "add":
            st, arg = ("hn", args.hn) if args.hn else ("wikipedia", args.wikipedia) if args.wikipedia else ("feed", args.feed)
            gid = goals.add_goal(store, args.text, st, arg, args.every)
            _print(args, {"goal_id": gid}, f"goal added: {gid}")
        elif args.sub == "propose":
            raw = args.model_output
            if raw.startswith("@"):
                with open(raw[1:], encoding="utf-8") as f:
                    raw = f.read()
            rec = interpret.interpret(store, args.text, lambda _t: raw, model_id=args.model_id, is_mock=None)
            _print(args, rec, f"{rec['status']}" + (f"  goal {rec['goal_id']}" if rec["goal_id"] else "") +
                   (f"\nneeds: {rec['required_clarification']}" if rec["required_clarification"] else "") + "\n" + "; ".join(rec["reasons"]))
            return EXIT_OK if rec["status"] in (interpret.ACCEPTED, interpret.DUPLICATE) else EXIT_BAD_INPUT
        elif args.sub == "list":
            rows = goals.list_goals(store)
            _print(args, [dict(r) for r in rows], "\n".join(f"{r['id']}  {r['state']:<9} every {r['every_seconds']//3600}h  next {_ts(r['next_due_ts'])}  {r['text']}" for r in rows) or "no goals")
        elif args.sub == "show":
            g = goals.get_goal(store, args.id)
            reps = store.db.execute("SELECT * FROM reports WHERE goal_id=? ORDER BY ts", (args.id,)).fetchall()
            o = goals.get_origin(store, args.id)
            fol = folders.folder_for(store, g)
            text = (f"{g['id']}  {g['state']}\nyour instruction: {o['original_instruction']}\ndescription (generated): {g['text']}"
                    f"\norigin: {o['origin']}{_not_honoured(o)}\nsource: {g['source_type']} {g['source_arg']}"
                    f"\nnext check: {_ts(g['next_due_ts'])}\nreports: {len(reps)}\nfolder: {fol}"
                    + (f"\nreason: {g['state_reason']}" if g["state_reason"] else ""))
            _print(args, {"goal": dict(g), "origin": dict(o), "reports": [dict(x) for x in reps], "folder": fol}, text)
        elif args.sub == "cancel":
            goals.cancel_goal(store, args.id)
            _print(args, {"goal_id": args.id, "state": "ABANDONED"}, f"goal {args.id} abandoned")
        return EXIT_OK
    if args.cmd == "tick":
        if args.force and args.goal:
            goals.get_goal(store, args.goal)
            with store.db:
                store.db.execute("UPDATE goals SET next_due_ts=? WHERE id=? AND state='RUNNING'", (core.now(), args.goal))
        res = pipeline.tick(store, fetcher, only=args.goal)
        text = "\n\n".join(f"[{x['goal_id']}]\n{render_report(x)}" for x in res["reports"]) or "nothing due"
        if res["interrupted_recovered"]:
            text += f"\n(recovered {len(res['interrupted_recovered'])} interrupted action(s); not retried)"
        _print(args, res, text)
        return EXIT_OK
    if args.cmd == "report":
        goals.get_goal(store, args.id)
        rows = store.db.execute("SELECT * FROM reports WHERE goal_id=? ORDER BY ts", (args.id,)).fetchall()
        _print(args, [dict(r) for r in rows], "\n\n".join(f"{_ts(r['ts'])}\n{render_report({'did': r['did'], 'found': r['found'], 'needs': r['needs']})}" for r in rows) or "no reports yet")
        return EXIT_OK
    if args.cmd == "status":
        counts = {st: store.db.execute("SELECT COUNT(*) c FROM goals WHERE state=?", (st,)).fetchone()["c"] for st in ("RUNNING", "ABANDONED")}
        ok, bad = store.audit_verify()
        reasons = {r["id"]: r["state_reason"] for r in store.db.execute("SELECT id,state_reason FROM goals WHERE state_reason IS NOT NULL").fetchall()}
        obj = {"version": __version__, "schema_version": store.schema_version(), "state_dir": store.state_dir, "goals": counts,
               "state_reasons": reasons, "audit_chain_ok": ok, "last_test_run": "UNKNOWN (EON does not run its own tests)"}
        _print(args, obj, "\n".join(f"{k}: {v}" for k, v in obj.items()))
        return EXIT_OK
    if args.cmd == "capabilities":
        obj = [{"name": n, "status": s, "tests": t} for n, s, t in CAPABILITIES]
        _print(args, obj, "\n".join(f"{s:<11} {n}" for n, s, t in CAPABILITIES))
        return EXIT_OK
    if args.cmd == "resume":
        if args.recover:
            r = folders.recover(store, args.id)
            _print(args, r, f"recovered {args.id}: STATE.json rebuilt from the ledger ({r['new_state_sha256'][:16]})\n"
                            f"quarantined: {len(r['quarantined'])} file(s)" + ((": " + ", ".join(r["quarantined"])) if r["quarantined"] else "") + f"\nfolder: {r['folder']}")
            return EXIT_OK
        r = folders.resume(store, args.id)
        if not r["ok"] and r["finding"] != "FOLDER_MISSING":
            if store.db.execute("SELECT state_reason FROM goals WHERE id=?", (args.id,)).fetchone()["state_reason"] != "FOLDER_LEDGER_MISMATCH":
                with store.db:
                    store.db.execute("UPDATE goals SET state_reason='FOLDER_LEDGER_MISMATCH', updated_ts=? WHERE id=?", (core.now(), args.id))
                store.audit("eon", "folder.mismatch", {"goal": args.id, "finding": r["finding"]})
        st = r["state"] or {}
        text = (f"{args.id}: " + ("folder and ledger agree" if r["ok"] else f"refused: {r['finding']}")
                + f"\nfolder: {r['folder']}"
                + (f"\nstate: {st.get('state')}  last tick: {st.get('last_tick')}  next check: {_ts(st.get('next_due'))}" if st else "")
                + f"\nrepair: eon resume {args.id} --recover  (rebuilds STATE.json from the ledger, quarantines half-written files)")
        _print(args, r, text)
        return EXIT_OK if r["ok"] else EXIT_INTERNAL
    if args.cmd == "evidence":
        if args.sub == "list":
            rs = evidence.rows(store, args.goal)
            obj = [{k: v for k, v in dict(r).items() if k != "payload"} for r in rs]
            _print(args, obj, "\n".join(f"{r['id']}  {_ts(r['ts'])}  {r['source_type']} {r['source_arg']!r}  {r['size_bytes']}B  {r['sha256'][:16]}  {r['url']}" for r in rs) or "no evidence stored")
        elif args.sub == "verify":
            v = evidence.verify(store, args.goal)
            text = f"evidence checked: {v['checked']}, problems: {len(v['findings'])}"
            text += "".join(f"\n  {x['evidence']} ({x['goal']}): {x['finding']}" for x in v["findings"])
            if not v["checked"]:
                text += "\nno evidence stored yet"
            _print(args, v, text)
            return EXIT_OK if v["ok"] else EXIT_INTERNAL
        elif args.sub == "stats":
            st = evidence.stats(store, args.goal)
            _print(args, st, "\n".join(f"{k}: {v}" for k, v in st.items()))
        elif args.sub == "export":
            r = evidence.export(store, args.id, args.out)
            _print(args, r, f"wrote {r['size_bytes']} bytes of the response from {r['url']}\nsha256 {r['sha256']}\nfile {r['path']}")
        return EXIT_OK
    if args.cmd == "anchor":
        # The audit row for taking the anchor is written first, so the anchor covers it and a quiet log reports 0 uncovered rows.
        store.audit("eon", "anchor.created", {"out": bool(args.out)})
        rec = store.anchor_record()
        line = json.dumps(rec, sort_keys=True)
        for path in (os.path.join(store.state_dir, "anchors.jsonl"), args.out):
            if path:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        _print(args, rec, line)
        return EXIT_OK
    if args.cmd == "audit-verify":
        ok, bad = store.audit_verify()
        res = {"ok": ok, "first_bad_id": bad, "anchors": None}
        lines = ["audit chain OK" if ok else f"audit chain BROKEN at row {bad}"]
        if args.anchors:
            recs = []
            with open(args.anchors, encoding="utf-8") as f:
                for ln in f:
                    if ln.strip():
                        try:
                            recs.append(json.loads(ln))
                        except ValueError:
                            recs.append(None)
            v = store.verify_anchors(recs)
            res["anchors"] = v
            ok = ok and v["ok"]
            res["ok"] = ok
            lines.append(f"anchors checked: {v['checked']}, problems: {len(v['findings'])}")
            lines += [f"  anchor {x['anchor']}: {x['finding']}" for x in v["findings"]]
            if v["rows_after_newest_good_anchor"] is not None:
                lines.append(f"rows written after the newest good anchor (not covered by any anchor): {v['rows_after_newest_good_anchor']}")
        else:
            lines.append("no anchors checked (the chain alone cannot see truncation or a rebuilt log)")
        _print(args, res, "\n".join(lines))
        return EXIT_OK if ok else EXIT_INTERNAL
    return EXIT_BAD_INPUT
