"""Local server integration using synthetic responses, no provider account."""

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tribody.antigravity import CACHE
from tribody.config import _atomic_write_json, update_config
from tribody.routing import reserve_advisor_gate
from tribody.server import TriBodyApp, make_handler
from tribody.store import utc_now

ON = {"collectors": {"antigravity": {"enabled": True}}}
OFF = {"collectors": {"antigravity": {"enabled": False}}}
IDLE = {"sessions": [], "status": "ok", "unattributed": 0}


def usage():
    def quota(pct, pool):
        return {"remaining_pct": pct, "source": "agy_usage", "window_label": "5h",
                "pool": pool, "synced_at": utc_now(), "resets_at": None}

    return {"status": "ok", "quotas": {"gemini": quota(42, "gemini"), "claude": quota(0, "claude_gpt")}}


class AutoSyncTests(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.home = Path(storage.name)
        self.app = TriBodyApp(self.home)
        self.addCleanup(self.app.close)
        for name, value in (("fetch_agy_usage", usage()), ("collect_activity", IDLE)):
            stub = patch("tribody.antigravity." + name, return_value=value)
            setattr(self, name, stub.start())
            self.addCleanup(stub.stop)
        self.cache = self.home / CACHE

    def test_disabled_demo_and_unmapped_do_not_probe(self):
        self.app.configure()
        self.assertFalse(self.app.snapshot()["antigravity"]["enabled"])
        self.app.configure(patch=ON, demo=True)
        self.assertTrue(self.app.snapshot()["is_demo"])
        self.assertNotIn("antigravity", self.app.snapshot())
        self.app.snapshot(force_demo=False)
        self.app.configure(patch={"roles": {"hub": {"provider": "Other"}, "advisor": {"provider": "Claude Code"}}},
                           demo=False)
        self.assertEqual(self.app.snapshot()["antigravity"]["quota_status"], "unmapped")
        self.fetch_agy_usage.assert_not_called()
        self.collect_activity.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_slow_cli_cannot_block_views_or_write_after_opt_out(self):
        started, finish, returned = threading.Event(), threading.Event(), threading.Event()

        def slow():
            started.set()
            finish.wait(4)
            returned.set()
            return usage()

        self.fetch_agy_usage.side_effect = slow
        self.app.configure(patch=ON)
        self.assertTrue(started.wait(2))
        try:
            for _ in range(5):
                self.assertEqual(self.app.snapshot()["antigravity"]["quota_status"], "pending")
            self.fetch_agy_usage.assert_called_once()
            self.app.configure(patch=OFF)
        finally:
            finish.set()
        self.assertTrue(returned.wait(2))
        self.assertFalse(self.cache.exists())

    def test_overlay_drives_routing_and_gate_and_preserves_manual_ledger(self):
        self.app.store.set_quota("hub", 88)
        self.app.store.set_quota("advisor", 75)
        update_config(self.home, ON)
        _atomic_write_json(self.cache, usage())
        self.app.store.set_quota("executor", 60)
        snap = self.app.snapshot()
        self.assertEqual([n["remaining_pct"] for n in snap["orbit"]["nodes"]], [42, 60, 0])
        self.assertEqual(snap["routing"]["gate_budget"]["mode"], "circuit_breaker")
        self.assertEqual(reserve_advisor_gate(self.app.store, "event", "major_plan_fork")["code"],
                         "advisor_circuit_breaker")
        update_config(self.home, OFF)
        self.assertEqual([n["remaining_pct"] for n in self.app.snapshot()["orbit"]["nodes"]], [88, 60, 75])

    def test_unavailable_expired_partial_and_stale_are_never_manual_or_full(self):
        self.app.store.set_quota("advisor", 100)
        update_config(self.home, ON)
        for field in ("synced_at", "resets_at"):
            values = usage()
            values["quotas"]["claude"][field] = "2000-01-01T00:00:00Z"
            _atomic_write_json(self.cache, values)
            snap = self.app.snapshot()
            self.assertEqual(snap["antigravity"]["quota_status"], "partial")
            self.assertIsNone(snap["quotas"]["advisor"]["remaining_pct"])
            self.assertEqual(snap["routing"]["gate_budget"]["mode"], "unknown_quota")
        _atomic_write_json(self.cache, {"status": "cli_error", "quotas": {}})
        self.assertIsNone(self.app.store.get_quotas()["advisor"]["remaining_pct"])

    def test_running_to_idle_transient_provider_mapping_without_fake_dispatch(self):
        config = {"roles": {"hub": {"provider": "Claude Opus"}, "advisor": {"provider": "Gemini"}}}
        update_config(self.home, {**ON, **config})
        _atomic_write_json(self.cache, usage())
        running = dict(IDLE, sessions=[dict(role="claude", session_id="COL-AG-CLAUDE-01",
                                           label="Antigravity", status="running")])
        self.collect_activity.side_effect = [running, IDLE, dict(IDLE, status="partial", unattributed=1)]
        for expected in ("running", "idle", "unknown"):
            self.app.monitor._next_scan = 0
            snap = self.app.snapshot()
            hub = snap["orbit"]["nodes"][0]
            self.assertEqual(hub["activity"], expected)
            self.assertEqual(hub["pool"], "claude_gpt")
            self.assertEqual(hub["active"], expected == "running")
            self.assertEqual(snap["orbit"]["links"], [])
            self.assertFalse(self.app.store.sessions_path.exists())

    def test_open_task_or_old_manual_session_cannot_keep_tracked_planet_busy(self):
        self.app.store.create_task("Open task", owner="advisor")
        self.app.store.upsert_session("old", "advisor", "Manual session")
        update_config(self.home, ON)
        snap = self.app.snapshot()
        self.assertEqual(len(snap["tasks"]), 1)
        self.assertEqual(len(snap["sessions"]), 1)
        self.assertFalse(snap["orbit"]["nodes"][2]["active"])
        self.assertEqual(snap["orbit"]["nodes"][2]["activity"], "idle")
        update_config(self.home, OFF)
        self.assertTrue(self.app.snapshot()["orbit"]["nodes"][2]["active"])

    def test_local_live_switch_guard_and_persistence(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def post(path, body, **headers):
            req = urllib.request.Request(base + path, json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", **headers})
            try:
                with opener.open(req, timeout=4) as response:
                    return response.status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code

        url = "/api/antigravity"
        local = {"X-TriBody-Local": "1"}
        for headers in ({}, {**local, "Origin": "https://example.invalid"}, {**local, "Host": "example.invalid"}):
            self.assertEqual(post(url, {"enabled": True}, **headers), 403)
        self.assertEqual(post(url, {"enabled": "false"}, **local), 400)
        self.assertEqual(post("/api/config", ON), 200)
        self.assertFalse(self.app.snapshot()["antigravity"]["enabled"])
        self.fetch_agy_usage.assert_not_called()
        self.assertEqual(post(url, {"enabled": True}, **local), 200)
        self.assertEqual(post("/api/config", {"roles": {"hub": {"name": "New Hub"}}}), 200)
        deadline = time.monotonic() + 3
        while not self.cache.is_file() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.app.snapshot()["antigravity"]["quota_status"], "ok")
        self.fetch_agy_usage.assert_called_once()
        self.app.close()
        restarted = TriBodyApp(self.home)
        self.addCleanup(restarted.close)
        self.assertTrue(restarted.snapshot()["antigravity"]["enabled"])
        self.app.configure(demo=True)
        self.assertEqual(post(url, {"enabled": True}, **local), 403)

    def test_standalone_codex_never_inherits_antigravity_claude_gpt_pool(self):
        for codex_provider in ("Codex", "Codex CLI", "OpenAI", "GPT-6.3 Astra", "GPT-6 Sol"):
            with self.subTest(provider=codex_provider):
                update_config(self.home, {**ON, "roles": {"executor": {"provider": codex_provider}}})
                self.app.store.set_quota("executor", 77.5)
                _atomic_write_json(self.cache, usage())
                snap = self.app.snapshot()
                self.assertNotIn("executor", snap["antigravity"]["roles"])
                self.assertEqual(snap["quotas"]["executor"]["remaining_pct"], 77.5)
                self.assertEqual(snap["quotas"]["executor"]["source"], "manual")
                self.assertEqual(snap["quotas"]["hub"]["remaining_pct"], 42)
                self.assertEqual(snap["quotas"]["advisor"]["remaining_pct"], 0)
                self.assertEqual(snap["quotas"]["advisor"]["pool"], "claude_gpt")

    def test_quota_expiration_staleness_and_clock_skew_boundaries(self):
        import datetime as dt
        from tribody.antigravity import MAX_AGE_SECONDS, is_quota_reading_fresh, usage_snapshot

        now = dt.datetime(2026, 12, 14, 12, 0, 0, tzinfo=dt.timezone.utc)
        base_row = {
            "remaining_pct": 55.0,
            "window_label": "5h",
            "source": "agy_usage",
            "pool": "gemini",
            "synced_at": "2026-12-14T12:00:00Z",
            "resets_at": "2026-12-14T17:00:00Z",
        }
        # Boundary: exactly 150s old -> fresh; 151s old -> stale.
        at_150 = dict(base_row, synced_at=(now - dt.timedelta(seconds=MAX_AGE_SECONDS)).isoformat().replace("+00:00", "Z"))
        at_151 = dict(base_row, synced_at=(now - dt.timedelta(seconds=MAX_AGE_SECONDS + 1)).isoformat().replace("+00:00", "Z"))
        self.assertTrue(is_quota_reading_fresh(at_150, now=now))
        self.assertFalse(is_quota_reading_fresh(at_151, now=now))

        # Clock skew: 5s in future -> tolerated; 6s in future -> rejected.
        skew_5 = dict(base_row, synced_at=(now + dt.timedelta(seconds=5)).isoformat().replace("+00:00", "Z"))
        skew_6 = dict(base_row, synced_at=(now + dt.timedelta(seconds=6)).isoformat().replace("+00:00", "Z"))
        self.assertTrue(is_quota_reading_fresh(skew_5, now=now))
        self.assertFalse(is_quota_reading_fresh(skew_6, now=now))

        # Elapsed or malformed resets_at, NaN/bool remaining_pct -> rejected.
        self.assertFalse(is_quota_reading_fresh(dict(base_row, resets_at="2026-12-14T12:00:00Z"), now=now))
        self.assertFalse(is_quota_reading_fresh(dict(base_row, resets_at="not-a-date"), now=now))
        self.assertFalse(is_quota_reading_fresh(dict(base_row, remaining_pct=float("nan")), now=now))
        self.assertFalse(is_quota_reading_fresh(dict(base_row, remaining_pct=True), now=now))

        # All mapped pools stale -> quota_status drops to unavailable, never leaks manual values.
        cfg = update_config(self.home, ON)
        _atomic_write_json(self.cache, {"status": "ok", "quotas": {"gemini": at_151, "claude": dict(at_151, pool="claude_gpt")}})
        manual = self.app.store._manual_quotas()
        manual["hub"]["remaining_pct"] = 99.0
        quotas, info = usage_snapshot(self.home, cfg, manual, now=now)
        self.assertEqual(info["quota_status"], "unavailable")
        self.assertIsNone(quotas["hub"]["remaining_pct"])
        self.assertIsNone(quotas["advisor"]["remaining_pct"])

    def test_role_activity_propagation_and_sanitization(self):
        update_config(self.home, ON)
        _atomic_write_json(self.cache, usage())

        # Gemini running while Claude is idle (status ok, unattributed 0).
        gemini_busy = {
            "status": "ok",
            "unattributed": 0,
            "sessions": [
                {"role": "gemini", "session_id": "COL-AG-GEMINI-01", "label": "Antigravity · Gemini #1", "status": "running"},
                {"role": "codex", "session_id": "BAD-CODEX", "label": "Should be ignored", "status": "running"},
                {"role": "claude", "session_id": "IDLE-CLAUDE", "label": "Idle should not emit", "status": "idle"},
            ],
        }
        self.collect_activity.side_effect = [
            gemini_busy,
            {"status": "ok", "unattributed": 0, "sessions": []},
            {"status": "partial", "unattributed": 2, "sessions": []},
            {"status": "unexpected", "unattributed": -5, "sessions": "corrupt"},
        ]

        expected_sequence = [
            ({"hub": "running", "advisor": "idle"}, "ok", 0),
            ({"hub": "idle", "advisor": "idle"}, "ok", 0),
            ({"hub": "unknown", "advisor": "unknown"}, "partial", 2),
            ({"hub": "unknown", "advisor": "unknown"}, "unavailable", 0),
        ]
        for expected_roles, expected_status, expected_unattr in expected_sequence:
            self.app.monitor._next_scan = 0
            snap = self.app.snapshot()
            agy = snap["antigravity"]
            self.assertEqual(agy["role_activity"], expected_roles)
            self.assertEqual(agy["activity_status"], expected_status)
            self.assertEqual(agy["unattributed"], expected_unattr)
            self.assertNotIn("executor", agy["role_activity"])
