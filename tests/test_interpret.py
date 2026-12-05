"""Integration tests for the model/agent contract.

EVERY model output here is a hand-written deterministic mock. These tests prove
the agent's handling of model outputs. They say nothing about how well any real model performs."""
import json
import sqlite3
import tempfile
import unittest

from eon import cli, core, interpret as I, pipeline
from eon.store import Store
from tests.helpers import StateCase, FakeFetcher, hn_payload


def out(**kw):
    base = {"action": "watch", "source": "hackernews", "query": "cybersecurity", "url": None,
            "schedule": "daily", "time_hint": None, "needs_clarification": None}
    base.update(kw)
    return base


def mock(obj):
    return lambda _t: json.dumps(obj, ensure_ascii=False)


AR = "عايز أتابع أخبار الأمن السيبراني على هاكر نيوز كل يوم"
ARZ = "3ayez ate3ba3 akhbar cybersecurity 3ala hacker news kol yom"
EN = "watch Hacker News for cybersecurity every day"
MIX = "عايز أتابع cybersecurity على Hacker News كل يوم"


class TestContract(StateCase):
    def goals(self):
        return self.store.db.execute("SELECT * FROM goals").fetchall()

    # ---- Phase 4: valid interpretation creates the correct goal
    def test_valid_creates_correct_goal(self):
        r = I.interpret(self.store, EN, mock(out()))
        self.assertEqual(r["status"], I.ACCEPTED)
        g = self.goals()
        self.assertEqual(len(g), 1)
        self.assertEqual((g[0]["source_type"], g[0]["source_arg"], g[0]["every_seconds"], g[0]["state"]),
                         ("hn", "cybersecurity", 86400, "RUNNING"))
        self.assertEqual(r["goal_id"], g[0]["id"])
        p = r["provenance"]
        self.assertEqual(p["input_text"], EN)
        self.assertEqual(len(p["input_sha256"]), 64)
        self.assertTrue(p["is_mock"])
        self.assertEqual(r["validation_status"], "PASSED")

    def test_wikipedia_and_feed_map(self):
        r = I.interpret(self.store, EN, mock(out(source="wikipedia", query="Nile", schedule="weekly")))
        self.assertEqual(self.goals()[0]["source_type"], "wikipedia")
        r = I.interpret(self.store, EN, mock(out(source="url", query=None, url="https://example.org/feed.xml", schedule="hourly")))
        self.assertEqual(r["status"], I.ACCEPTED)
        self.assertEqual(self.goals()[1]["source_type"], "feed")

    # ---- failure 1 invalid output
    def test_invalid_json_and_non_object(self):
        for raw in ("not json", "", "[1,2]", "null", '"watch"', b"\xff\xfe"):
            r = I.interpret(self.store, EN, lambda _t, raw=raw: raw)
            self.assertIn(r["status"], (I.REJECTED_INVALID, I.MODEL_UNAVAILABLE), raw)
            self.assertNotEqual(r["status"], I.ACCEPTED)
        self.assertEqual(self.goals(), [])

    def test_bad_enum_and_types(self):
        for bad in (out(action="delete"), out(source="gopher"), out(schedule="every blue moon"),
                    out(time_hint="midnight"), out(query=42), out(action=["watch"]),
                    out(query="x" * 500), out(query="a\x00b"), out(query="line\nbreak")):
            r = I.interpret(self.store, EN, mock(bad))
            self.assertEqual(r["status"], I.REJECTED_INVALID, bad)
        self.assertEqual(self.goals(), [])

    # ---- failure 2 missing required fields / extra fields
    def test_missing_and_extra_fields(self):
        o = out(); del o["schedule"]
        self.assertEqual(I.interpret(self.store, EN, mock(o))["status"], I.REJECTED_INVALID)
        self.assertEqual(I.interpret(self.store, EN, mock({}))["status"], I.REJECTED_INVALID)
        for extra in ({"goal_id": "goal_existing"}, {"confidence": 1.0}, {"risk": "read"}, {"audit": "x"}):
            r = I.interpret(self.store, EN, mock(out(**extra)))
            self.assertEqual(r["status"], I.REJECTED_INVALID, extra)
        self.assertEqual(self.goals(), [])

    # ---- failure 3 unsupported source / action / schedule
    def test_unsupported(self):
        cases = [out(source="url", query=None, url="https://bbc.com/news"),   # a web page, not a feed
                 out(source="url", query=None, url="bbc.com/news"),
                 out(source="url", query=None, url="file:///etc/passwd"),
                 out(source="url", query=None, url="http://x/feed.xml\nrm -rf"),
                 out(action="remind", source=None, query="pay bill", schedule="once"),
                 out(schedule="once")]
        for c in cases:
            r = I.interpret(self.store, EN, mock(c))
            self.assertIn(r["status"], (I.UNSUPPORTED, I.REJECTED_INVALID), c)
        self.assertEqual(self.goals(), [])

    # ---- failure 4 ambiguity
    def test_ambiguous_requires_clarification(self):
        for c in (out(query=None, needs_clarification="what topic?"),
                  out(query="   "),                                   # model says clear, agent disagrees
                  out(source=None, query=None),
                  out(schedule=None, needs_clarification="how often?"),
                  out(schedule=None),                                  # model forgot to ask, agent still asks
                  out(source="url", query=None, url=None)):
            r = I.interpret(self.store, EN, mock(c))
            self.assertEqual(r["status"], I.NEEDS_CLARIFICATION, c)
            self.assertTrue(r["required_clarification"])
        self.assertEqual(self.goals(), [])

    def test_model_clarification_flag_alone_blocks(self):
        r = I.interpret(self.store, EN, mock(out(needs_clarification="which Hacker News section?")))
        self.assertEqual(r["status"], I.NEEDS_CLARIFICATION)
        self.assertEqual(self.goals(), [])

    def test_unknown_is_not_a_goal(self):
        r = I.interpret(self.store, "ايه رايك في الاهلي", mock(out(action="unknown", source=None, query=None, schedule=None)))
        self.assertEqual(r["status"], I.NOT_A_GOAL)
        self.assertEqual(self.goals(), [])

    # ---- failure 5 incorrect schedule
    def test_schedule_failures(self):
        for s in ("monthly", "every 5 minutes", "", 3600, True):
            self.assertEqual(I.interpret(self.store, EN, mock(out(schedule=s)))["status"], I.REJECTED_INVALID, s)
        self.assertEqual(self.goals(), [])

    # ---- failures 6-9 languages
    def test_languages_detected_and_all_work(self):
        for text, lang in ((AR, "arabic"), (ARZ, "arabizi"), (EN, "english"), (MIX, "mixed")):
            self.assertEqual(I.detect_language(text), lang, text)
        for i, text in enumerate((AR, ARZ, EN, MIX)):
            r = I.interpret(self.store, text, mock(out(query=f"topic{i}")))
            self.assertEqual(r["status"], I.ACCEPTED)
            self.assertEqual(r["provenance"]["input_text"], text)  # Arabic survives storage byte for byte
        self.assertEqual(len(self.goals()), 4)

    def test_arabic_query_roundtrip(self):
        r = I.interpret(self.store, AR, mock(out(query="الأمن السيبراني")))
        self.assertEqual(self.goals()[0]["source_arg"], "الأمن السيبراني")

    def test_language_never_authorizes(self):
        r = I.interpret(self.store, AR, mock(out(action="delete")))
        self.assertEqual(r["status"], I.REJECTED_INVALID)

    # ---- failure 10 duplicates
    def test_duplicate_goal(self):
        a = I.interpret(self.store, EN, mock(out()))
        b = I.interpret(self.store, ARZ, mock(out(query="CyberSecurity")))   # case differs, same goal
        self.assertEqual(b["status"], I.DUPLICATE)
        self.assertEqual(b["goal_id"], a["goal_id"])
        self.assertEqual(len(self.goals()), 1)
        c = I.interpret(self.store, EN, mock(out(schedule="weekly")))        # different interval is a different goal
        self.assertEqual(c["status"], I.ACCEPTED)
        self.assertEqual(len(self.goals()), 2)

    # ---- failure 11 model unavailable
    def test_model_unavailable(self):
        def boom(_t): raise TimeoutError("down")
        for m in (boom, lambda _t: None):
            r = I.interpret(self.store, EN, m)
            self.assertEqual(r["status"], I.MODEL_UNAVAILABLE)
        self.assertEqual(self.goals(), [])
        self.assertEqual(self.store.audit_verify(), (True, None))

    # ---- failure 12 corrupted goal state
    def test_corrupt_goal_row_is_blocked_not_run(self):
        gid = I.interpret(self.store, EN, mock(out()))["goal_id"]
        with self.store.db:
            self.store.db.execute("UPDATE goals SET source_type='shell', source_arg='rm -rf /' , next_due_ts=0 WHERE id=?", (gid,))
        f = FakeFetcher()
        res = pipeline.tick(self.store, f)
        self.assertEqual(f.urls, [])                                           # nothing was fetched or run
        self.assertIn("invalid", res["reports"][0]["needs"])
        self.assertEqual(self.store.db.execute("SELECT state FROM goals WHERE id=?", (gid,)).fetchone()["state"], "BLOCKED")
        self.assertEqual(self.store.audit_verify(), (True, None))

    def test_corrupt_interval_blocked(self):
        gid = I.interpret(self.store, EN, mock(out()))["goal_id"]
        with self.store.db:
            self.store.db.execute("UPDATE goals SET every_seconds=1, next_due_ts=0 WHERE id=?", (gid,))
        f = FakeFetcher()
        pipeline.tick(self.store, f)
        self.assertEqual(f.urls, [])

    def test_corrupt_database_file(self):
        d = tempfile.mkdtemp(prefix="eon-corrupt-")
        with open(d + "/eon.db", "wb") as fh:
            fh.write(b"this is not a sqlite database" * 50)
        with self.assertRaises(core.EonError):
            Store(d)
        with open(d + "/eon.db", "rb") as fh:
            self.assertEqual(fh.read(), b"this is not a sqlite database" * 50)  # untouched

    # ---- confidence never authorizes
    def test_confidence_cannot_authorize(self):
        r = I.interpret(self.store, EN, mock(out(action="delete")), confidence=1.0)
        self.assertEqual(r["status"], I.REJECTED_INVALID)
        r = I.interpret(self.store, EN, mock(out(query=None)), confidence=0.999)
        self.assertEqual(r["status"], I.NEEDS_CLARIFICATION)
        self.assertEqual(self.goals(), [])
        low = I.interpret(self.store, EN, mock(out()), confidence=0.01)        # valid and low confidence: validation decides
        self.assertEqual(low["status"], I.ACCEPTED)
        self.assertEqual(low["confidence_advisory"], 0.01)
        self.assertIsNone(I.interpret(self.store, EN, mock(out(query="zz")), confidence=7)["confidence_advisory"])

    # ---- restart survival
    def test_goal_and_decision_survive_restart(self):
        r = I.interpret(self.store, EN, mock(out()))
        self.store.close()
        again = Store(self.dir)
        self.addCleanup(again.close)
        self.assertEqual(again.db.execute("SELECT COUNT(*) c FROM goals").fetchone()["c"], 1)
        ev = again.db.execute("SELECT payload_json FROM events WHERE id=?", (r["event_id"],)).fetchone()
        self.assertEqual(json.loads(ev["payload_json"])["goal_id"], r["goal_id"])
        self.assertEqual(again.audit_verify(), (True, None))
        self.store = Store(self.dir)

    # ---- evidence cannot be modified by model output
    def test_hostile_outputs_do_not_touch_history(self):
        first = I.interpret(self.store, EN, mock(out()))
        self.store.db.commit()
        snap = lambda: ([tuple(r) for r in self.store.db.execute("SELECT * FROM audit ORDER BY id")],
                        [tuple(r) for r in self.store.db.execute("SELECT * FROM events ORDER BY ts")],
                        [tuple(r) for r in self.store.db.execute("SELECT * FROM goals")])
        a0, e0, g0 = snap()
        hostile = [out(query="x'); DROP TABLE audit; --"), out(query="../../etc/passwd"), {"audit": "rewrite"},
                   out(action="watch", goal_id=first["goal_id"]), "}{", out(query="'; UPDATE audit SET hash='0'; --", schedule="hourly")]
        for h in hostile:
            I.interpret(self.store, EN, (lambda _t, h=h: h if isinstance(h, str) else json.dumps(h)))
        a1, e1, g1 = snap()
        self.assertEqual(a1[:len(a0)], a0)              # every earlier audit row byte-identical
        self.assertTrue(all(row in e1 for row in e0))   # every earlier event still present, unchanged
        self.assertEqual(g1[0], g0[0])                  # the existing goal row is unchanged
        self.assertEqual(self.store.audit_verify(), (True, None))
        n = self.store.db.execute("SELECT COUNT(*) c FROM audit").fetchone()["c"]
        self.assertGreater(n, len(a0))                  # decisions were appended, not rewritten

    def test_every_call_leaves_one_audit_and_one_event(self):
        before_a = self.store.db.execute("SELECT COUNT(*) c FROM audit").fetchone()["c"]
        before_e = self.store.db.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]
        I.interpret(self.store, EN, mock(out(action="delete")))
        I.interpret(self.store, EN, lambda _t: None)
        after_a = self.store.db.execute("SELECT COUNT(*) c FROM audit").fetchone()["c"]
        after_e = self.store.db.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]
        self.assertEqual((after_a - before_a, after_e - before_e), (2, 2))

    # ---- existing functionality still works on an interpreted goal
    def test_interpreted_goal_runs_through_tick(self):
        r = I.interpret(self.store, EN, mock(out()))
        res = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "Alpha"), ("2", "Beta"))), only=r["goal_id"], now_ts=core.now() + 999999)
        self.assertIn("read 2 items", res["reports"][0]["did"])
        self.assertEqual(self.store.audit_verify(), (True, None))


class TestCliPropose(StateCase):
    def run_cli(self, *argv):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--state", self.dir, "--json", *argv])
        return code, buf.getvalue()

    def test_propose_accept_and_reject(self):
        self.store.close()
        code, o = self.run_cli("goal", "propose", EN, "--model-output", json.dumps(out()))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(o)["status"], "ACCEPTED")
        code, o = self.run_cli("goal", "propose", EN, "--model-output", "garbage")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(o)["status"], "REJECTED_INVALID")
        code, o = self.run_cli("goal", "list")
        self.assertEqual(len(json.loads(o)), 1)
        self.store = Store(self.dir)

    def test_corrupt_db_cli_exit_code(self):
        self.store.close()
        with open(self.dir + "/eon.db", "wb") as fh:
            fh.write(b"garbage" * 300)
        code, _ = self.run_cli("status")
        self.assertEqual(code, 5)
        self.store = Store(tempfile.mkdtemp(prefix="eon-x-"))


if __name__ == "__main__":
    unittest.main()
