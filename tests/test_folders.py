"""Priority 4: a folder per goal, and recovery proven after a real process kill.

The crash tests run a child process that SIGKILLs itself at a named write boundary, so nothing
gets a chance to clean up: no exception handler, no atexit, no flush. What is on disk afterwards is
what a power loss would leave."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from eon import cli, folders, goals, pipeline
from eon.store import Store
from tests.helpers import StateCase, FakeFetcher, hn_payload

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = """
import sys
from eon import pipeline
from eon.store import Store
from tests.helpers import FakeFetcher, hn_payload
s = Store(sys.argv[1])
pipeline.tick(s, FakeFetcher(hn_payload(("1", "A"), ("2", "B"))), only=sys.argv[2])
s.close()
"""


def child_tick(state_dir, gid, crash_at=None):
    env = dict(os.environ)
    env.pop("EON_CRASH_AT", None)
    if crash_at:
        env["EON_CRASH_AT"] = crash_at
    return subprocess.run([sys.executable, "-c", CHILD, state_dir, gid], cwd=REPO, env=env, capture_output=True, text=True)


def eon(args, state_dir):
    env = dict(os.environ)
    env.pop("EON_CRASH_AT", None)
    return subprocess.run([sys.executable, "-m", "eon", "--state", state_dir] + args, cwd=REPO, env=env, capture_output=True, text=True)


class TestFolderLayout(StateCase):
    def mkgoal(self, text="AI news", arg="ai"):
        return goals.add_goal(self.store, text, "hn", arg, "hourly")

    def tick(self, gid, payload=None):
        with self.store.db:
            self.store.db.execute("UPDATE goals SET next_due_ts=0 WHERE id=?", (gid,))
        return pipeline.tick(self.store, FakeFetcher(payload if payload is not None else hn_payload(("1", "A"), ("2", "B"))), only=gid)

    def folder(self, gid):
        return folders.folder_for(self.store, goals.get_goal(self.store, gid))

    def test_folder_holds_everything_the_goal_needs(self):
        gid = self.mkgoal()
        self.tick(gid)
        folder = self.folder(gid)
        self.assertTrue(folder.startswith(os.path.join(self.dir, "goals")))
        self.assertTrue(os.path.basename(folder).endswith("-ai-news"))
        for rel in ("GOAL.md", "STATE.json", "LOG.md", "artifacts", "quarantine"):
            self.assertTrue(os.path.exists(os.path.join(folder, rel)), rel)
        tick = os.path.join(folder, "ticks", "t0001")
        for rel in ("prediction.json", "observation.json"):
            self.assertTrue(os.path.exists(os.path.join(tick, rel)), rel)
        ev = os.path.join(tick, "evidence")
        names = sorted(os.listdir(ev))
        self.assertEqual(len(names), 2, names)  # the raw payload and its .sha256
        raw = open(os.path.join(ev, names[0]), "rb").read()
        self.assertEqual(raw, hn_payload(("1", "A"), ("2", "B")))
        self.assertEqual(open(os.path.join(ev, names[1])).read().strip(), folders._sha(raw))
        st = json.loads(open(os.path.join(folder, "STATE.json")).read())
        self.assertEqual(st["goal_id"], gid)
        self.assertEqual(st["state"], "RUNNING")
        self.assertEqual(st["last_tick"], 1)
        self.assertEqual(st["seen_hash"], folders.seen_hash(self.store, gid))
        self.assertTrue(st["audit_head_at_tick"])
        self.assertIn("original instruction: AI news", open(os.path.join(folder, "GOAL.md")).read())
        log = open(os.path.join(folder, "LOG.md")).read()
        self.assertIn("## tick 0001", log)
        self.assertIn("Did:", log)
        obs = json.loads(open(os.path.join(tick, "observation.json")).read())
        self.assertEqual(obs["new"], ["1", "2"])

    def test_second_tick_appends_and_keeps_the_first(self):
        gid = self.mkgoal()
        self.tick(gid)
        self.tick(gid, hn_payload(("3", "C")))
        folder = self.folder(gid)
        self.assertEqual(sorted(os.listdir(os.path.join(folder, "ticks"))), ["t0001", "t0002"])
        self.assertEqual(open(os.path.join(folder, "LOG.md")).read().count("## tick"), 2)

    def test_two_goals_share_no_files(self):
        a = self.mkgoal("AI news", "ai")
        b = self.mkgoal("Climate policy", "climate")
        self.tick(a)
        fa, fb = self.folder(a), self.folder(b)
        self.assertNotEqual(fa, fb)
        self.assertTrue(os.path.basename(fa).startswith("0001-"), fa)
        self.assertTrue(os.path.basename(fb).startswith("0002-"), fb)
        self.assertEqual(sorted(os.listdir(os.path.join(fa, "ticks"))), ["t0001"])
        self.assertFalse(os.path.exists(os.path.join(fb, "ticks")))

    def test_resume_agrees_after_a_normal_tick(self):
        gid = self.mkgoal()
        self.tick(gid)
        r = folders.resume(self.store, gid)
        self.assertTrue(r["ok"], r["finding"])
        self.assertEqual(r["state"]["last_tick"], 1)

    def test_hand_edited_state_is_refused(self):
        gid = self.mkgoal()
        self.tick(gid)
        p = os.path.join(self.folder(gid), "STATE.json")
        st = json.loads(open(p).read())
        st["next_due"] = st["next_due"] + 999
        open(p, "w").write(json.dumps(st, indent=2, sort_keys=True))
        self.assertEqual(folders.resume(self.store, gid)["finding"], "STATE_DOES_NOT_MATCH_LEDGER")

    def test_hand_edited_seen_set_is_refused(self):
        gid = self.mkgoal()
        self.tick(gid)
        with self.store.db:
            self.store.db.execute("DELETE FROM seen_items WHERE goal_id=? AND item_id='1'", (gid,))
        self.assertEqual(folders.resume(self.store, gid)["finding"], "SEEN_SET_DOES_NOT_MATCH_STATE")

    def test_folder_deleted_is_reported_and_rebuildable(self):
        gid = self.mkgoal()
        self.tick(gid)
        folder = self.folder(gid)
        shutil.rmtree(folder)
        r = folders.resume(self.store, gid)
        self.assertFalse(r["ok"])
        self.assertEqual(r["finding"], "FOLDER_MISSING")
        rec = folders.recover(self.store, gid)
        self.assertIsNone(rec["old_state_sha256"])
        self.assertTrue(folders.resume(self.store, gid)["ok"])
        self.tick(gid, hn_payload(("3", "C")))
        self.assertEqual(json.loads(open(os.path.join(folder, "STATE.json")).read())["last_tick"], 2)


@unittest.skipIf(sys.platform == "emscripten", "a subprocess cannot be killed from inside the browser")
class TestCrashBoundaries(unittest.TestCase):
    """One state directory per boundary: a kill in one case cannot leak into the next."""

    def fresh(self):
        d = tempfile.mkdtemp(prefix="eon-crash-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        s = Store(d)
        self.addCleanup(s.close)
        gid = goals.add_goal(s, "AI news", "hn", "ai", "hourly")
        return d, s, gid, folders.folder_for(s, goals.get_goal(s, gid))

    def test_a_real_kill_at_each_write_boundary(self):
        for point in folders.BOUNDARIES:
            with self.subTest(boundary=point):
                d, s, gid, folder = self.fresh()
                res = child_tick(d, gid, crash_at=point)
                self.assertEqual(res.returncode, -9, f"{point}: child did not die by SIGKILL: {res.stderr[-300:]}")
                # the tick's ledger work is committed; the folder write is not
                self.assertEqual(s.db.execute("SELECT COUNT(*) c FROM seen_items WHERE goal_id=?", (gid,)).fetchone()["c"], 2)
                self.assertFalse(folders.resume(s, gid)["ok"], f"{point}: a half-written folder was accepted")
                # the CLI refuses and records why, exit 5
                r = eon(["resume", gid], d)
                self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
                self.assertIn("refused", r.stdout)
                self.assertEqual(goals.get_goal(s, gid)["state_reason"], "FOLDER_LEDGER_MISMATCH")
                # the one explicit way forward
                r = eon(["resume", gid, "--recover"], d)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertTrue(folders.resume(s, gid)["ok"], f"{point}: still refused after recovery")
                self.assertIsNone(goals.get_goal(s, gid)["state_reason"])
                # the chain still verifies and the next tick runs
                ok, bad = s.audit_verify()
                self.assertTrue(ok, bad)
                with s.db:
                    s.db.execute("UPDATE goals SET next_due_ts=0")
                pipeline.tick(s, FakeFetcher(hn_payload(("1", "A"), ("2", "B"), ("3", "C"))), only=gid)
                self.assertTrue(folders.resume(s, gid)["ok"])
                self.assertEqual(json.loads(open(os.path.join(folder, "STATE.json")).read())["last_tick"], 2)

    def test_recovery_quarantines_instead_of_deleting(self):
        d, s, gid, folder = self.fresh()
        res = child_tick(d, gid, crash_at="after_temps")
        self.assertEqual(res.returncode, -9)
        tick_dir = os.path.join(folder, "ticks", "t0001")
        self.assertTrue([n for n in os.listdir(tick_dir) if n.endswith(".tmp")])
        rec = folders.recover(s, gid)
        self.assertTrue(rec["quarantined"], "nothing was quarantined")
        self.assertEqual(len(os.listdir(os.path.join(folder, "quarantine"))), len(rec["quarantined"]))
        self.assertEqual([n for n in os.listdir(tick_dir) if n.endswith(".tmp")], [])
        self.assertTrue(folders.resume(s, gid)["ok"])

    def test_restarted_process_shows_the_same_state(self):
        """No invented continuity: the state, next due time and seen set a new process reads are the recorded ones."""
        d, s, gid, folder = self.fresh()
        self.assertEqual(child_tick(d, gid, crash_at="after_state").returncode, -9)

        def snapshot():
            r = eon(["--json", "goal", "show", gid], d)
            self.assertEqual(r.returncode, 0, r.stderr)
            g = json.loads(r.stdout)["goal"]
            n = s.db.execute("SELECT COUNT(*) c FROM seen_items WHERE goal_id=?", (gid,)).fetchone()["c"]
            return (g["state"], round(g["next_due_ts"], 3), n, folders.seen_hash(s, gid))

        before = snapshot()
        self.assertEqual(eon(["resume", gid, "--recover"], d).returncode, 0)
        self.assertEqual(snapshot(), before)
        st = json.loads(open(os.path.join(folder, "STATE.json")).read())
        self.assertEqual(st["state"], before[0])
        self.assertEqual(round(st["next_due"], 3), before[1])
        self.assertEqual(st["seen_hash"], before[3])


class TestStoppingReasons(StateCase):
    def test_cancel_records_a_reason(self):
        gid = goals.add_goal(self.store, "AI news", "hn", "ai", "hourly")
        goals.cancel_goal(self.store, gid)
        g = goals.get_goal(self.store, gid)
        self.assertEqual(g["state"], "ABANDONED")
        self.assertTrue(g["state_reason"].startswith("USER_CANCELLED at"), g["state_reason"])

    @unittest.skipIf(sys.platform == "emscripten", "the CLI is a subprocess, which the browser cannot run")
    def test_status_shows_the_reason(self):
        gid = goals.add_goal(self.store, "AI news", "hn", "ai", "hourly")
        goals.cancel_goal(self.store, gid)
        r = eon(["--json", "status"], self.dir)
        self.assertIn(gid, json.loads(r.stdout)["state_reasons"])

    def test_blocked_goal_records_the_validation_failure(self):
        gid = goals.add_goal(self.store, "AI news", "hn", "ai", "hourly")
        with self.store.db:
            self.store.db.execute("UPDATE goals SET source_type='shell' WHERE id=?", (gid,))
        pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))))
        g = goals.get_goal(self.store, gid)
        self.assertEqual(g["state"], "BLOCKED")
        self.assertTrue(g["state_reason"].startswith("BLOCKED_INVALID_STATE: unsupported source_type"), g["state_reason"])

    def test_repeated_source_failure_is_shown_and_then_cleared(self):
        gid = goals.add_goal(self.store, "AI news", "hn", "ai", "hourly")
        for _ in range(3):
            with self.store.db:
                self.store.db.execute("UPDATE goals SET next_due_ts=0")
            pipeline.tick(self.store, FakeFetcher(OSError("connection refused")))
        g = goals.get_goal(self.store, gid)
        self.assertEqual(g["state"], "RUNNING")  # it keeps trying; the reason is shown, not a stop
        self.assertTrue(g["state_reason"].startswith("SOURCE_FAILING: 3 checks in a row failed"), g["state_reason"])
        with self.store.db:
            self.store.db.execute("UPDATE goals SET next_due_ts=0")
        pipeline.tick(self.store, FakeFetcher(hn_payload(("1", "A"))))
        self.assertIsNone(goals.get_goal(self.store, gid)["state_reason"])
