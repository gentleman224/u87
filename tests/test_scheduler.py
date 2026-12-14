"""Exercise the local API and both worker directions without calling paid CLIs."""
import argparse
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tribody.server import TriBodyApp, make_handler
from tribody.worker import work

DOMAIN = "multi_file_engineering"
RECEIPT = "sha256:" + "a" * 64


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = TriBodyApp(self.root / "data")
        self.addCleanup(self.app.close)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.store = self.app.store

    def api(self, path, data=None, status=200, headers=None):
        payload = None if data is None else json.dumps(data).encode()
        req = Request(f"http://127.0.0.1:{self.port}/api/" + path, data=payload,
                      headers={"Content-Type": "application/json", **(headers or {})})
        try:
            response = urlopen(req, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            result = json.load(response)
            self.assertEqual(response.status, status, result)
            return result

    def enqueue(self, domain=DOMAIN, key="job"):
        data = dict(domain=domain, title="Test job", request_id=key)
        result = self.api("scheduler/dispatch", data)
        self.assertTrue(result["dry_run"])
        data.update(confirm=True, route_id=result["route"]["route_id"])
        return self.api("scheduler/dispatch", data)["task"]

    def test_strategy_revision_and_persistence(self):
        policy = self.api("strategy")
        policy["thresholds"]["executor_recovery_threshold_pct"] = 37
        policy["division_matrix"][DOMAIN] = dict(primary="hub", reviewer="executor")
        saved = self.api("strategy", policy)
        self.assertEqual(self.api("state")["strategy"], saved["strategy"])
        self.assertEqual(self.api("config")["routing"]["executor_recovery_threshold_pct"], 37)
        self.api("strategy", policy, 409)
        self.assertEqual(self.enqueue()["owner"], "hub")
        self.api("config", {"strategy": {}}, 400)

    def test_validation_and_migration(self):
        for section, key, value in [("thresholds", "advisor_5h_gate_limit", True),
                                    ("thresholds", "hub_thin_threshold_pct", -1),
                                    ("mutual_review", "rework_stop_limit", 0),
                                    ("division_matrix", DOMAIN, dict(primary="hub", reviewer="hub")),
                                    ("division_matrix", DOMAIN, dict(primary="other", reviewer="hub"))]:
            policy = self.api("strategy")
            policy[section][key] = value
            self.api("strategy", policy, 400)
        policy = self.api("strategy")
        policy["preset"] = "quota_conservation"
        policy["division_matrix"]["architecture_planning"]["reviewer"] = "hub"
        self.api("strategy", policy)
        self.assertEqual(self.api("strategy")["division_matrix"]["architecture_planning"]["reviewer"], "executor")

    def test_demo_and_nonlocal_writes(self):
        body = self.api("strategy")
        self.api("strategy", body, 403, {"Origin": "https://other.invalid"})
        self.api("strategy?demo=1", body, 403)
        self.app.configure(demo=True)
        self.api("strategy", body, 403)
        self.api("scheduler/dispatch", dict(domain=DOMAIN), 403)
        self.api("reviews", status=403)
        self.app.configure(demo=False)
        self.assertEqual(self.api("strategy"), body)

    def test_quota_and_stale_preview(self):
        data = dict(domain=DOMAIN, title="Test")
        plan = self.api("scheduler/route", data)
        self.assertEqual(plan["primary"], "executor")
        self.store.set_quota("hub", 75)
        self.store.set_quota("executor", 10)
        self.api("scheduler/dispatch", dict(data, confirm=True, route_id=plan["route_id"]), 409)
        fallback = self.api("scheduler/route", data)
        self.assertEqual((fallback["primary"], fallback["reviewer"]), ("hub", "executor"))
        self.store.set_quota("executor", 95, source="agy_usage")
        self.assertEqual(self.api("scheduler/route", data)["quotas"]["executor"]["state"], "unknown")
        self.store.set_quota("executor", 95, resets_at="2000-01-01T00:00:00Z")
        self.assertEqual(self.api("scheduler/route", data)["quotas"]["executor"]["state"], "unknown")
        self.assertFalse(self.store.get_tasks())

    def test_atomic_duplicate_and_exclusive_claim(self):
        with ThreadPoolExecutor(4) as pool:
            tasks = list(pool.map(lambda _: self.enqueue(), range(4)))
        self.assertEqual(len(self.store.get_tasks()), 1)
        req = dict(task_id=tasks[0]["task_id"], role="executor")
        req["ticket"] = self.api("scheduler/claim", req)["ticket"]
        run = self.api("scheduler/claim", req)["run"]
        self.api("scheduler/claim", req, 409)
        self.api("scheduler/finish", dict(req, run="bad"), 409)
        self.api("scheduler/finish", dict(req, run=run, success=False))
        self.assertEqual(self.store.get_tasks()[0]["workflow"]["state"], "failed")

    def test_review_rework_freeze_and_replay(self):
        policy = self.api("strategy")
        policy["mutual_review"]["rework_stop_limit"] = 2
        self.api("strategy", policy)
        task = self.enqueue()
        key = task["task_id"]
        self.api("tasks/update", dict(task_id=key, status="done"), 400)
        request = dict(task_id=key, author_role="executor", reviewer_role="hub", brief="results")
        self.api("reviews", request, 400)
        request.update(receipt_hash=RECEIPT)
        self.api("reviews", dict(request, reviewer_role="executor"), 400)
        for count in (1, 2):
            review = self.api("reviews", request)["review"]
            self.assertIn("review", [link["kind"] for link in self.api("orbit")["links"]])
            verdict = dict(task_id=key, review_id=review["review_id"], reviewer_role="hub",
                           verdict="changes_requested", feedback="missing test")
            self.api("reviews/verdict", dict(verdict, reviewer_role="executor"), 409)
            task = self.api("reviews/verdict", verdict)["task"]
            self.api("reviews/verdict", verdict, 409)
            self.assertEqual(task["rework_count"], count)
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(self.store.get_decisions()[0]["task_id"], key)
        self.api("reviews", request, 409)
        self.assertEqual(len(self.api("reviews?task_id=" + key)["reviews"]), 2)
        self.assertFalse(self.store.get_gates())

    def test_advisor_needs_explicit_gate_and_fresh_quota(self):
        policy = self.api("strategy")
        domain = "visual_aesthetic_design"
        policy["division_matrix"][domain]["reviewer"] = "advisor"
        self.api("strategy", policy)
        task = self.enqueue(domain)
        req = dict(task_id=task["task_id"], author_role="hub", reviewer_role="advisor",
                   brief="palette", receipt_hash=RECEIPT)
        self.api("reviews", dict(req, confirm_advisor=True), 409)
        self.store.set_quota("advisor", 80)
        self.api("reviews", req, 409)
        self.api("reviews", dict(req, confirm_advisor=True, brief="文" * 1025), 400)
        self.api("reviews", dict(req, confirm_advisor=True))
        self.assertEqual(len(self.store.get_gates()), 1)

    def worker(self, task, role, output):
        args = argparse.Namespace(task_id=task["task_id"], workspace=self.root, port=self.port,
                                  role=role, run=False, model=None)
        with patch("tribody.worker.command", return_value=["fake"]), patch(
                "tribody.worker.execute", return_value=output) as execute:
            args.ticket = work(args)["ticket"]
            execute.assert_not_called()
            args.run = True
            return work(args)

    def test_bidirectional_worker_and_snapshot(self):
        for domain, author, reviewer in ((DOMAIN, "executor", "hub"), ("architecture_planning", "hub", "executor")):
            task = self.enqueue(domain, domain)
            self.assertEqual(self.worker(task, author, "delivered")["state"], "review")
            changed = self.root / "changed.txt"
            changed.write_text("changed")
            with self.assertRaisesRegex(ValueError, "differs"):
                self.worker(task, reviewer, "{}")
            changed.unlink()
            self.assertEqual(self.worker(task, reviewer, '{"verdict":"approved","feedback":"checked"}')["state"],
                             "approved")
            self.assertEqual(self.store.get_tasks()[0]["status"], "done")
            self.assertIsNone(self.store.get_tasks()[0]["receipt_verified"])

    def test_project_scope_and_critical_audit(self):
        policy = self.api("strategy?project=docs")
        policy["division_matrix"][DOMAIN] = dict(primary="hub", reviewer="executor")
        self.api("strategy", policy)
        data = dict(project="docs", domain=DOMAIN, title="isolated", request_id="scoped")
        data.update(confirm=True, route_id=self.api("scheduler/route", data)["route_id"])
        self.assertEqual(self.api("scheduler/dispatch", data)["task"]["owner"], "hub")
        self.assertEqual(self.api("scheduler/route", dict(domain=DOMAIN))["primary"], "executor")
        policy = self.api("strategy")
        policy["mutual_review"]["cross_audit_enabled"] = False
        self.api("strategy", policy)
        self.assertIsNone(self.api("scheduler/route", data)["reviewer"])
        self.assertEqual(self.api("scheduler/route", dict(data, priority="critical"))["reviewer"], "executor")
        self.api("config", dict(routing=dict(rework_stop_limit=-1)), 400)

    def test_manual_confirmation_without_cross_audit(self):
        policy = self.api("strategy")
        policy["mutual_review"]["cross_audit_enabled"] = False
        self.api("strategy", policy)
        task = self.enqueue()
        self.assertEqual(self.worker(task, "executor", "summary")["state"], "awaiting_confirmation")
        data = dict(task_id=task["task_id"], verdict="approved", feedback="verified locally")
        self.api("reviews/verdict", data, 409)
        data["receipt_hash"] = self.store.get_tasks()[0]["workflow"]["receipt_hash"]
        self.assertEqual(self.api("reviews/verdict", data)["task"]["status"], "done")

    def test_real_subprocess_transport_without_model(self):
        import sys
        task = self.enqueue()
        for role, script, expected in [
            ("executor", "import sys; assert 'Test job' in sys.stdin.read(); print('delivered')", "review"),
            ("hub", """import sys
assert 'delivered' in sys.argv[-1]
print('{"verdict":"approved","feedback":"independent review"}')
""", "approved")
        ]:
            args = argparse.Namespace(task_id=task["task_id"], workspace=self.root, port=self.port,
                                      role=role, run=False, model=None)
            argv = [sys.executable, "-c", script] + (["--prompt=PROMPT"] if role == "hub" else [])
            with patch("tribody.worker.command", return_value=argv):
                args.ticket = work(args)["ticket"]
                args.run = True
                self.assertEqual(work(args)["state"], expected)

    def test_malformed_review_releases_claim(self):
        task = self.enqueue()
        self.worker(task, "executor", "ready")
        with self.assertRaises(ValueError):
            self.worker(task, "hub", "not a verdict")
        self.assertEqual(self.worker(task, "hub", '{"verdict":"changes_requested","feedback":"test it"}')["state"],
                         "rework")
        self.assertEqual(self.worker(task, "executor", "added tests")["state"], "review")

    def test_disabled_advisor_and_budget(self):
        policy = self.api("strategy")
        policy["division_matrix"]["architecture_planning"]["reviewer"] = "advisor"
        policy["thresholds"]["advisor_5h_gate_limit"] = 0
        self.api("strategy", policy)
        self.store.set_quota("advisor", 100)
        task = self.enqueue("architecture_planning")
        self.api("reviews", dict(task_id=task["task_id"], author_role="hub", reviewer_role="advisor",
                                 confirm_advisor=True, brief="check", receipt_hash=RECEIPT), 409)
        self.assertFalse(self.store.get_gates())

    def chain_args(self, task, steps=4):
        return argparse.Namespace(task_id=task["task_id"], workspace=self.root, port=self.port,
                                  role=task["owner"], run=False, model=None, peer_model="gemini-4-neon",
                                  steps=steps, check_tests=False)

    def test_bounded_chain_rework_and_ticket(self):
        args = self.chain_args(self.enqueue())
        outputs = ["first attempt", '{"verdict":"changes_requested","feedback":"fix sorting"}',
                   "sorted", '{"verdict":"approved","feedback":"stable order"}']
        with patch("tribody.worker.command", return_value=["fake"]), patch(
                "tribody.worker.execute", side_effect=outputs) as execute:
            args.ticket = work(args)["ticket"]
            args.run = True
            args.steps = 5
            with self.assertRaisesRegex(ValueError, "ticket"):
                work(args)
            execute.assert_not_called()
            args.steps = 4
            result = work(args)
            self.assertEqual([r["state"] for r in result["stages"]], ["review", "rework", "review", "approved"])
            self.assertEqual(execute.call_args_list[2].args[2]["feedback"], "fix sorting")
            self.assertEqual(execute.call_args_list[3].args[2]["brief"], "sorted")

    def test_chain_stops_at_quota_boundary(self):
        args = self.chain_args(self.enqueue())
        self.store.set_quota("hub", 0)
        with patch("tribody.worker.command", return_value=["fake"]), patch(
                "tribody.worker.execute", return_value="delivery") as execute:
            args.ticket = work(args)["ticket"]
            args.run = True
            result = work(args)
            self.assertEqual(result["paused"], "quota_low")
            self.assertEqual(result["state"], "review")
            execute.assert_called_once()

    def test_chain_stops_at_arbitration(self):
        args = self.chain_args(self.enqueue())
        with patch("tribody.worker.command", return_value=["fake"]), patch(
                "tribody.worker.execute", side_effect=["delivery",
                    '{"verdict":"escalate_advisor","feedback":"human review needed"}']):
            args.ticket = work(args)["ticket"]
            args.run = True
            self.assertEqual(work(args)["state"], "arbitration")
            self.assertFalse(self.store.get_gates())

    def test_local_test_gate_failure_then_recovery(self):
        tests = self.root / "tests"
        tests.mkdir()
        suite = tests / "test_result.py"
        suite.write_text("import unittest\nclass Example(unittest.TestCase):\n"
                         "    def test_value(self):\n        self.fail('local failure')\n")
        args = self.chain_args(self.enqueue(), steps=2)
        args.check_tests = True
        with patch("tribody.worker.command", return_value=["fake"]), patch(
                "tribody.worker.execute", side_effect=["delivery", "fixed",
                    '{"verdict":"approved","feedback":"test and diff checked"}']) as execute:
            args.ticket = work(args)["ticket"]
            args.run = True
            self.assertEqual(work(args)["state"], "rework")
            execute.assert_called_once()
            suite.write_text(suite.read_text().replace("self.fail('local failure')", "self.assertTrue(True)"))
            args.run = False
            args.ticket = work(args)["ticket"]
            args.run = True
            self.assertEqual(work(args)["state"], "approved")
        task = self.store.get_tasks()[0]
        self.assertTrue(task["receipt_verified"])
        self.assertEqual([r["checks"]["passed"] for r in task["workflow"]["reviews"]], [False, True])

    def test_busy_role_and_workspace_conflicts(self):
        first = self.enqueue()
        second = self.enqueue("architecture_planning", "other")
        claim = dict(task_id=first["task_id"], role="executor", workspace_id="a"*64)
        claim["ticket"] = self.api("scheduler/claim", claim)["ticket"]
        run = self.api("scheduler/claim", claim)["run"]
        self.store.set_quota("hub", 80)
        route = self.api("scheduler/route", dict(domain=DOMAIN))
        self.assertEqual(route["primary"], "hub")
        self.assertEqual(route["quotas"]["executor"]["activity"], "running")
        self.api("scheduler/claim", dict(task_id=second["task_id"], role="hub", workspace_id="a"*64), 409)
        self.api("scheduler/finish", dict(task_id=first["task_id"], run=run, success=False))
        self.api("scheduler/claim", dict(claim, workspace_id="b"*64), 409)

    def test_telemetry_busy_reroutes_without_charging_codex(self):
        def busy(info):
            info["role_activity"] = {"hub": "running"}
        self.store.set_quota("executor", 64)
        quotas, info = self.store.quota_snapshot(self.store.get_config())
        info["enabled"] = True
        with patch.object(self.store, "quota_snapshot", return_value=(quotas, info)), patch.object(
                self.app.monitor, "sessions", side_effect=busy):
            plan = self.api("scheduler/route", dict(domain="architecture_planning"))
            self.assertEqual((plan["primary"], plan["reviewer"]), ("executor", "hub"))
            self.assertEqual(plan["quotas"]["executor"]["source"], "manual")

    def test_native_adapter_and_stale_path(self):
        from tribody.agy_adapter import find_agy
        from tribody.worker import command
        binary = self.root / "agy" / "bin" / "agy.exe"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"MZ")
        self.assertEqual(find_agy(env={"PATH": "", "LOCALAPPDATA": str(self.root)}, is_windows=True,
                                  allow_wrappers=False), binary)
        with patch("tribody.worker.find_agy", return_value=binary):
            argv = command("hub", True, "Gemini 4 Neon")
            self.assertIn("--model=gemini-4-neon", argv)
            self.assertIn("--sandbox", argv)
            self.assertIn("--mode=plan", argv)
            self.assertNotIn("--mode=auto", command("hub", False, "Gemini 4 Neon"))
            with self.assertRaises(ValueError):
                command("hub", True, "Claude Opus")
