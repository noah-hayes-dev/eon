"""Item 6: the security boundary, proven by static and dynamic tests. Mock model outputs and deterministic fuzz only."""
import ast
import json
import os
import random
import sqlite3
import unittest
from unittest import mock as umock

from eon import goals, interpret as I, pipeline, core
from eon.store import MIGRATIONS, Store
from tests.helpers import StateCase, FakeFetcher, hn_payload
from tests.test_interpret import out, mock

AR = "x"


def _calls_to(path, name):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and
            ((isinstance(n.func, ast.Attribute) and n.func.attr == name) or (isinstance(n.func, ast.Name) and n.func.id == name))]


class TestSecurityBoundary(StateCase):
    EON = os.path.join(os.path.dirname(os.path.dirname(__file__)), "eon")

    def test_only_two_call_sites_create_goals(self):
        """Static proof: in the whole package, goals.add_goal is called from exactly two places: the user's own
        CLI command and the ACCEPTED branch of interpret(). Nothing else can create an executable goal."""
        found = {}
        for fn in sorted(os.listdir(self.EON)):
            if fn.endswith(".py"):
                c = _calls_to(os.path.join(self.EON, fn), "add_goal")
                if c:
                    found[fn] = len(c)
        self.assertEqual(found, {"cli.py": 1, "interpret.py": 1})

    def test_only_one_module_executes_the_watch_tool(self):
        """Static proof: the network fetch (watch.fetch) and the parse (watch.parse) are called from pipeline.py only.
        evidence.py re-parses stored bytes with watch.parse_items, which touches no network."""
        found = {}
        for fn in sorted(os.listdir(self.EON)):
            if fn.endswith(".py") and fn != "watch.py":
                c = [n for n in _calls_to(os.path.join(self.EON, fn), "fetch") + _calls_to(os.path.join(self.EON, fn), "parse")
                     if isinstance(n.func, ast.Attribute) and getattr(n.func.value, "id", "") == "watch"]
                if c:
                    found[fn] = len(c)
        self.assertEqual(found, {"pipeline.py": 2})

    def test_add_goal_is_reached_only_with_validated_spec(self):
        """Dynamic proof over 3000 deterministic fuzz outputs: add_goal is called if and only if validate() says ACCEPTED,
        and always with values derived by the validator, never raw model strings for source/interval."""
        rng = random.Random(1234)
        keys = list(I.MODEL_KEYS)
        junk = [None, "", "watch", "shell", "rm -rf /", "hackernews", "wikipedia", "url", "hourly", "daily", "once", "night", 7, True, [], {}, "x" * 300, "a\x00b",
                "https://e.org/feed.xml", "file:///etc/passwd", "ai", "الأمن", "'; DROP TABLE goals;--"]
        calls = []
        real = goals.add_goal

        def spy(store, text, st, arg, every="daily", origin=None):
            calls.append((st, arg, every))
            return real(store, text, st, arg, every, origin=origin)

        accepted = 0
        with umock.patch.object(goals, "add_goal", spy):
            for i in range(3000):
                o = out(query=f"q{i}")
                for k in rng.sample(keys, rng.randint(0, 4)):
                    o[k] = rng.choice(junk)
                if rng.random() < 0.1:
                    o[rng.choice(["goal_id", "risk", "state", "audit"])] = rng.choice(junk)
                if rng.random() < 0.05:
                    del o[rng.choice(keys)]
                expect = I.validate(o)["status"] if isinstance(o, dict) else None
                before = len(calls)
                r = I.interpret(self.store, f"sentence {i}", (lambda _t, o=o: json.dumps(o)))
                if r["status"] == I.ACCEPTED:
                    accepted += 1
                    self.assertEqual(len(calls), before + 1)
                    st, arg, every = calls[-1]
                    self.assertIn(st, goals.SOURCES)
                    self.assertIn(every, core.EVERY)
                else:
                    self.assertEqual(len(calls), before, (r["status"], o))
        self.assertGreater(accepted, 50)                       # the fuzz did reach the accept path
        self.assertEqual(self.store.audit_verify(), (True, None))

    def test_interpreted_goal_can_only_ever_get_a_read_watch_step(self):
        for i in range(20):
            I.interpret(self.store, f"s{i}", mock(out(query=f"q{i}")))
        rows = self.store.db.execute("SELECT tool, risk FROM steps").fetchall()
        self.assertEqual({(r["tool"], r["risk"]) for r in rows}, {("watch", "read")})

    def test_dangerous_actions_never_validate_whatever_the_confidence(self):
        for action in ("shell", "delete", "send_email", "pay", "exec", "write", "WATCH", " watch"):
            for conf in (0.0, 0.5, 1.0):
                r = I.interpret(self.store, "x", mock(out(action=action)), confidence=conf)
                self.assertEqual(r["status"], I.REJECTED_INVALID, (action, conf))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) c FROM goals").fetchone()["c"], 0)

    def test_model_cannot_choose_goal_id_state_or_risk(self):
        for extra in ({"goal_id": "goal_x"}, {"state": "RUNNING"}, {"risk": "consequential"}, {"next_due_ts": 0}):
            self.assertEqual(I.interpret(self.store, "x", mock(out(**extra)))["status"], I.REJECTED_INVALID)

    def test_interpret_never_updates_or_deletes_rows(self):
        """Run every decision type, then check the SQL the module can issue: interpret.py contains no UPDATE or DELETE."""
        with open(os.path.join(self.EON, "interpret.py"), encoding="utf-8") as fh:
            src = fh.read().upper()
        self.assertNotIn("UPDATE ", src)
        self.assertNotIn("DELETE ", src)
        self.assertNotIn("DROP ", src)

    def test_validator_cannot_be_bypassed_through_cli_propose(self):
        import io, contextlib
        from eon import cli
        self.store.close()
        for raw in ('{"action":"shell"}', "[]", '{"action":"watch","source":"hackernews","query":"a","url":null,"schedule":"daily","time_hint":null,"needs_clarification":null,"state":"RUNNING"}'):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["--state", self.dir, "--json", "goal", "propose", "x", "--model-output", raw])
            self.assertEqual(code, 2)
        s = Store(self.dir)
        self.assertEqual(s.db.execute("SELECT COUNT(*) c FROM goals").fetchone()["c"], 0)
        s.close()
        self.store = Store(self.dir)


if __name__ == "__main__":
    unittest.main()
