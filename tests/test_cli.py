import contextlib
import io
import json
import unittest

from eon.cli import main
from eon.store import MIGRATIONS
from tests.helpers import StateCase, FakeFetcher, hn_payload


class TestCli(StateCase):
    def run_cli(self, *argv, fetcher=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--state", self.dir, *argv], fetcher=fetcher or FakeFetcher())
        return code, out.getvalue(), err.getvalue()

    def test_add_tick_report_flow_json(self):
        code, out, _ = self.run_cli("--json", "goal", "add", "AI news", "--hn", "ai", "--every", "daily")
        self.assertEqual(code, 0)
        gid = json.loads(out)["goal_id"]
        code, out, _ = self.run_cli("--json", "tick", fetcher=FakeFetcher(hn_payload(("1", "A"))))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["reports"][0]["goal_id"], gid)
        code, out, _ = self.run_cli("report", gid)
        self.assertIn("Did:", out)
        self.assertIn("Needs you:", out)

    def test_bad_input_exit_code(self):
        code, _, err = self.run_cli("report", "goal_missing")
        self.assertEqual(code, 2)
        self.assertIn("no such goal", err)

    def test_status_and_capabilities(self):
        code, out, _ = self.run_cli("--json", "status")
        s = json.loads(out)
        self.assertEqual(s["schema_version"], MIGRATIONS[-1][0])
        self.assertTrue(s["audit_chain_ok"])
        code, out, _ = self.run_cli("--json", "capabilities")
        caps = json.loads(out)
        self.assertTrue(any(c["status"] == "PLANNED" for c in caps))

    def test_force_runs_a_goal_not_yet_due(self):
        _, out, _ = self.run_cli("--json", "goal", "add", "t", "--hn", "ai")
        gid = json.loads(out)["goal_id"]
        self.run_cli("tick", fetcher=FakeFetcher(hn_payload(("1", "A"))))
        _, out, _ = self.run_cli("tick")
        self.assertIn("nothing due", out)
        _, out, _ = self.run_cli("tick", "--goal", gid, "--force", fetcher=FakeFetcher(hn_payload(("1", "A"), ("2", "B"))))
        self.assertIn("1 new", out)


if __name__ == "__main__":
    unittest.main()
