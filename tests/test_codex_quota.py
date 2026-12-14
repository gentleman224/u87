import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tribody.codex_quota import CACHE, parse_limits
from tribody.config import update_config
from tribody.server import TriBodyApp
from tribody.strategy import route


class CodexQuotaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = TriBodyApp(self.root)
        self.addCleanup(self.app.close)
        self.store = self.app.store
        self.cache = self.root / CACHE
        self.now = dt.datetime.now(dt.timezone.utc)
        reset = int(self.now.timestamp()) + 3600
        self.bucket = dict(limitId="codex", primary=dict(usedPercent=22, windowDurationMins=300, resetsAt=reset),
                           secondary=dict(usedPercent=72, windowDurationMins=10080, resetsAt=reset+86400))
        self.response = dict(rateLimitsByLimitId={"codex": self.bucket}, ordinaryUsageAllowed=True,
                             accountId="private", rateLimits={"limitId": "other"})

    def enable(self):
        update_config(self.root, {"collectors": {"codex_quota": {"enabled": True}}})

    def write(self):
        self.cache.write_text(json.dumps(parse_limits(self.response)), encoding="utf-8")

    def test_independent_limiting_window_and_metadata(self):
        self.write()
        self.assertNotIn("private", self.cache.read_text())
        self.store.set_quota("executor", 90)
        self.assertEqual(self.store.get_quotas()["executor"]["remaining_pct"], 90)
        self.enable()
        state = self.app.snapshot()
        self.assertEqual(state["quotas"]["executor"]["remaining_pct"], 28)
        node = next(n for n in state["orbit"]["nodes"] if n["id"] == "executor")
        self.assertEqual(node["window"], "7d")
        self.assertEqual([w["remaining_pct"] for w in node["windows"]], [78, 28])
        self.assertNotIn("executor", state["antigravity"]["roles"])
        self.assertEqual(node["source"], "codex_cli")
        self.assertNotIn("windows", self.app.snapshot(force_demo=True)["quotas"]["executor"])

    def test_permissions_and_rerouting(self):
        self.enable()
        self.store.set_quota("hub", 80)
        for allowed, expected in [(True, "ready"), (False, "blocked"), (None, "unknown")]:
            self.response["ordinaryUsageAllowed"] = allowed
            self.write()
            plan = route(self.store, dict(domain="multi_file_engineering"))
            self.assertEqual(plan["quotas"]["executor"]["state"], expected)
            if allowed is False:
                self.assertEqual(plan["primary"], "hub")
        self.bucket["primary"]["usedPercent"] = 100
        self.write()
        self.assertEqual(route(self.store, dict(domain="multi_file_engineering"))["primary"], "hub")

    def test_stale_expired_or_invalid(self):
        self.enable()
        self.write()
        cached = json.loads(self.cache.read_text())
        cached["synced_at"] = (self.now - dt.timedelta(seconds=181)).isoformat()
        self.cache.write_text(json.dumps(cached))
        self.assertIsNone(self.store.get_quotas()["executor"]["remaining_pct"])
        for bad in [True, 102, -1, None, "22"]:
            self.bucket["primary"]["usedPercent"] = bad
            self.assertFalse(parse_limits(self.response))
        self.bucket["primary"].update(usedPercent=1, resetsAt=1)
        self.assertFalse(parse_limits(self.response))
        self.assertFalse(parse_limits({"rateLimitsByLimitId": {"other": self.bucket}}))

    def test_no_poll_in_demo_or_by_default(self):
        with patch("tribody.codex_quota.fetch_limits") as fetch:
            self.app.configure()
            self.enable()
            self.app.configure(demo=True)
            self.assertIsNone(self.app.codex_monitor.stop)
            fetch.assert_not_called()

    def test_disabled_for_other_provider(self):
        self.enable()
        self.write()
        update_config(self.root, {"roles": {"executor": {"provider": "Other"}}})
        self.assertNotEqual(self.store.get_quotas()["executor"]["source"], "codex_cli")
