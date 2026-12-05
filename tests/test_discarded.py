"""Class fix: a field the validator accepts and then does not use must be recorded and shown. Mock outputs only."""
import json
import random
import io, contextlib
import unittest

from eon import cli, core, goals, interpret as I, pipeline
from eon.store import Store
from tests.helpers import StateCase, FakeFetcher, hn_payload
from tests.test_interpret import out, mock

USED = {"hackernews": {"action", "source", "query", "schedule"}, "wikipedia": {"action", "source", "query", "schedule"},
        "url": {"action", "source", "url", "schedule"}}


class TestDiscarded(StateCase):
    def test_time_hint_is_never_accepted_and_dropped(self):
        """Priority 1: a time of day is part of the instruction. EON cannot honour it, so it asks instead of dropping it."""
        for hint in ("morning", "noon", "evening", "night"):
            r = I.interpret(self.store, "watch HN for ai every day at night", mock(out(query="ai", time_hint=hint)))
            self.assertEqual(r["status"], I.NEEDS_CLARIFICATION, hint)
            self.assertIn("time of day", r["required_clarification"])
            self.assertIsNone(r["goal_id"])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) c FROM goals").fetchone()["c"], 0)

    def test_hint_with_other_missing_info_mentions_both(self):
        r = I.interpret(self.store, "x", mock(out(query=None, time_hint="night")))
        self.assertEqual(r["status"], I.NEEDS_CLARIFICATION)
        self.assertIn("topic", r["required_clarification"])
        self.assertIn("time of day", r["required_clarification"])

    def test_once_with_hint_is_unsupported_not_asked(self):
        r = I.interpret(self.store, "x", mock(out(schedule="once", time_hint="night")))
        self.assertEqual(r["status"], I.UNSUPPORTED)

    def test_same_instruction_without_hint_is_accepted_and_nothing_is_dropped(self):
        r = I.interpret(self.store, "watch HN for ai every day", mock(out(query="ai")))
        self.assertEqual((r["status"], r["discarded"]), (I.ACCEPTED, []))

    def test_discard_notice_still_shown_for_stray_fields(self):
        r = I.interpret(self.store, "x", mock(out(query="ai", url="https://example.org")))
        self.assertEqual(r["status"], I.ACCEPTED)
        self.store.close()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main(["--state", self.dir, "goal", "show", r["goal_id"]])
        self.assertIn("not honoured: url=", buf.getvalue())
        self.store = Store(self.dir)
        res = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))), only=r["goal_id"], now_ts=core.now() + 10 ** 6)
        self.assertIn("Not honoured: url", res["reports"][0]["did"])
        res2 = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))), only=r["goal_id"], now_ts=core.now() + 2 * 10 ** 6)
        self.assertNotIn("Not honoured", res2["reports"][0]["did"])

    def test_no_hint_no_note(self):
        r = I.interpret(self.store, "x", mock(out(query="ai")))
        self.assertEqual(r["discarded"], [])
        res = pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))), only=r["goal_id"], now_ts=core.now() + 10 ** 6)
        self.assertNotIn("Not honoured", res["reports"][0]["did"])

    def test_other_discarded_fields(self):
        r = I.interpret(self.store, "x", mock(out(query="ai", url="https://example.org")))
        self.assertEqual([d["field"] for d in r["discarded"]], ["url"])
        r = I.interpret(self.store, "x", mock(out(source="url", query="stray", url="https://e.org/feed.xml")))
        self.assertEqual([d["field"] for d in r["discarded"]], ["query"])

    def test_every_nonnull_field_is_used_or_reported(self):
        """The class, not the instance: over 4000 fuzzed outputs, every ACCEPTED goal accounts for every non-null field,
        either as used or as reported discarded. A new silently-dropped field would fail here."""
        rng = random.Random(77)
        vals = {"query": ["ai", "Nile"], "url": ["https://e.org/feed.xml", "https://x.org"], "time_hint": ["morning", "night", None],
                "schedule": ["hourly", "daily", "weekly"], "source": ["hackernews", "wikipedia", "url"], "needs_clarification": [None]}
        accepted = 0
        for i in range(4000):
            o = out()
            for k, v in vals.items():
                o[k] = rng.choice(v + [None] if k in ("query", "url") else v)
            o["query"] = None if o["query"] is None else f"{o['query']}{i}"
            v = I.validate(o)
            if v["status"] != I.ACCEPTED:
                continue
            accepted += 1
            nonnull = {k for k, val in o.items() if val is not None}
            reported = {d["field"] for d in v["discarded"]}
            self.assertEqual(nonnull - USED[o["source"]] - reported, set(), o)
            self.assertEqual(reported & USED[o["source"]], set(), o)
        self.assertGreater(accepted, 500)

    def test_gold_rows_with_time_hint_all_ask_a_question(self):
        with open("data/scenarios_v1.jsonl", encoding="utf-8") as fh:
            rows = [json.loads(l) for l in fh]
        asked = accepted_with_hint = 0
        for r in rows:
            if r["label"]["action"] == "watch" and r["label"]["time_hint"] and r["label"]["source"] and r["label"]["schedule"] and (r["label"]["query"] or r["label"]["url"]):
                v = I.validate(dict(r["label"]))
                asked += v["status"] == I.NEEDS_CLARIFICATION
                accepted_with_hint += v["status"] == I.ACCEPTED
        self.assertEqual(accepted_with_hint, 0)
        self.assertEqual(asked, 50)


if __name__ == "__main__":
    unittest.main()
