"""Unit and simulated stdio JSON-RPC 2.0 E2E tests for 3BP MCP Server & Installer.

All tests use temporary data/workspace directories and mocked worker runners — ZERO real
LLM CLI invocations or network calls.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from tribody.__main__ import main as cli_main
from tribody.config import update_config
from tribody.mcp_install import (
    doctor_mcp_install,
    install_mcp_config,
    merge_antigravity_json,
    merge_codex_toml,
)
from tribody.mcp_server import (
    SERVER_INSTRUCTIONS,
    TriBodyMCPServer,
    evaluate_recursion_guard,
    infer_domain,
)
from tribody.verify import snapshot_hash


def _call_tool(server: TriBodyMCPServer, name: str, arguments: dict | None = None, msg_id: int = 10) -> tuple[dict, bool]:
    resp = server.handle_message({
        "jsonrpc": "2.0",
        "id": msg_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })
    assert resp is not None and "result" in resp, f"Expected tool result, got: {resp}"
    res = resp["result"]
    payload = json.loads(res["content"][0]["text"])
    return payload, bool(res.get("isError"))


class TestMCPProtocolAndStdio(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tribody-mcp-proto-")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.workspace = self.root / "proj"
        self.workspace.mkdir(parents=True)
        (self.workspace / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.server = TriBodyMCPServer(data_dir=self.data_dir, default_workspace=self.workspace, env={})

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_initialize_instructions_and_lifecycle(self) -> None:
        # Codex MCP guidance: first 512 chars must be self-contained.
        head = SERVER_INSTRUCTIONS[:512]
        self.assertIn("Gemini", head)
        self.assertIn("Codex", head)
        self.assertIn("Claude", head)
        self.assertIn("confirm=true", head)

        init_resp = self.server.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
        })
        assert init_resp is not None
        result = init_resp["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["serverInfo"]["name"], "3bp")
        self.assertIn("tools", result["capabilities"])
        self.assertIn("resources", result["capabilities"])
        self.assertEqual(result["instructions"], SERVER_INSTRUCTIONS)

        # Notification must return None (no stdout frame)
        notif = self.server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertIsNone(notif)
        self.assertTrue(self.server.initialized)

        ping = self.server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_tools_list_resources_and_errors(self) -> None:
        tools_resp = self.server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        assert tools_resp is not None
        tools = tools_resp["result"]["tools"]
        names = {t["name"] for t in tools}
        expected = {
            "3bp_get_status",
            "3bp_create_task",
            "3bp_get_strategy",
            "3bp_update_strategy",
            "3bp_route_task",
            "3bp_dispatch_task",
            "3bp_request_review",
            "3bp_submit_review_verdict",
            "3bp_verify_receipt",
            "3bp_list_tasks",
            "3bp_get_task",
            "3bp_control_task",
        }
        self.assertEqual(names, expected)
        for tool in tools:
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")

        res_list = self.server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
        assert res_list is not None
        uris = {r["uri"] for r in res_list["result"]["resources"]}
        self.assertEqual(uris, {"mcp://3bp/state", "mcp://3bp/strategy", "mcp://3bp/quotas", "mcp://3bp/tasks"})

        for uri in uris:
            read_resp = self.server.handle_message({"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": uri}})
            assert read_resp is not None and "result" in read_resp
            item = read_resp["result"]["contents"][0]
            self.assertEqual(item["uri"], uri)
            self.assertEqual(item["mimeType"], "application/json")
            parsed = json.loads(item["text"])
            self.assertIsInstance(parsed, dict)

        # Protocol error codes
        self.assertEqual(self.server.handle_message({"jsonrpc": "2.0", "id": 6, "method": "unknown/method"})["error"]["code"], -32601)
        self.assertEqual(
            self.server.handle_message({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "no_such_tool"}})["error"]["code"],
            -32602,
        )
        self.assertEqual(
            self.server.handle_message({"jsonrpc": "2.0", "id": 8, "method": "resources/read", "params": {"uri": "mcp://3bp/nope"}})["error"]["code"],
            -32002,
        )

    def test_stdio_stream_purity_and_parse_error(self) -> None:
        # Even if a handler prints to sys.stdout, serve_streams redirects it to stderr.
        orig_get_status = self.server._tool_get_status

        def noisy_ping(args: dict) -> dict:
            print("ACCIDENTAL_STDOUT_NOISE")
            return orig_get_status(args)

        self.server._tool_get_status = noisy_ping  # type: ignore[method-assign]

        frames = [
            "not-valid-json",
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "3bp_get_status", "arguments": {}}}),
        ]
        stdin = io.StringIO("\n".join(frames) + "\n")
        stdout = io.StringIO()
        stderr = io.StringIO()
        rc = self.server.serve_streams(stdin, stdout, stderr)
        self.assertEqual(rc, 0)
        self.assertIn("ACCIDENTAL_STDOUT_NOISE", stderr.getvalue())

        out_lines = [line for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(out_lines), 3)  # parse error + initialize + tools/call (no response for notification)
        parsed = [json.loads(line) for line in out_lines]
        self.assertEqual(parsed[0]["error"]["code"], -32700)
        self.assertEqual(parsed[1]["result"]["protocolVersion"], "2024-11-05")
        # 2024-11-05 omits structuredContent for backwards compatibility
        self.assertNotIn("structuredContent", parsed[2]["result"])
        self.assertFalse(parsed[2]["result"]["isError"])

    def test_subprocess_stdio_e2e_smoke(self) -> None:
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["TRIBODY_HOME"] = str(self.data_dir)
        env["TRIBODY_MCP_CALLER_ROLE"] = "codex"
        proc = subprocess.Popen(
            [sys.executable, "-m", "tribody", "mcp", "--workspace", str(self.workspace)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "codex", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "mcp://3bp/state"}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "3bp_route_task", "arguments": {"title": "Refactor auth middleware"}}},
        ]
        assert proc.stdin is not None
        out, err = proc.communicate("\n".join(json.dumps(r) for r in requests) + "\n", timeout=15)
        self.assertEqual(proc.returncode, 0, f"stderr: {err}")
        lines = [ln for ln in out.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 4)
        frames = [json.loads(ln) for ln in lines]
        self.assertEqual(frames[0]["id"], 1)
        self.assertEqual(len(frames[1]["result"]["tools"]), 12)
        self.assertEqual(frames[2]["id"], 3)
        route_payload = frames[3]["result"]["structuredContent"]
        self.assertTrue(route_payload["ok"])
        self.assertEqual(route_payload["coordinator_role"], "executor")
        self.assertEqual(route_payload["domain"], "multi_file_engineering")

    def test_stdio_resilience_null_limit_type_error_and_internal_exception(self) -> None:
        # 1. 3bp_list_tasks with limit=None succeeds cleanly; invalid limit types return invalid_request.
        ok_list, is_err = _call_tool(self.server, "3bp_list_tasks", {"limit": None})
        self.assertFalse(is_err)
        self.assertTrue(ok_list["ok"])

        for bad_limit in ("not-an-int", True, 1.5):
            bad_res, bad_err = _call_tool(self.server, "3bp_list_tasks", {"limit": bad_limit})
            self.assertTrue(bad_err)
            self.assertEqual(bad_res["code"], "invalid_request")

        # 2. TypeError raised inside a tool handler is caught by tools/call (isError=True, code="invalid_request").
        orig_get_status = self.server._tool_get_status
        try:
            def raise_type_error(args: dict) -> dict:
                raise TypeError("simulated bad argument type")

            self.server._tool_get_status = raise_type_error  # type: ignore[method-assign]
            type_res, type_err = _call_tool(self.server, "3bp_get_status", {})
            self.assertTrue(type_err)
            self.assertEqual(type_res["code"], "invalid_request")
            self.assertIn("simulated bad argument type", type_res["error"])

            # 3. Unexpected RuntimeError in serve_streams returns JSON-RPC -32603, logs to stderr,
            #    and keeps the server alive for subsequent frames (e.g. ping).
            def raise_runtime_error(args: dict) -> dict:
                raise RuntimeError("unexpected internal crash")

            self.server._tool_get_status = raise_runtime_error  # type: ignore[method-assign]
            frames = [
                json.dumps({"jsonrpc": "2.0", "id": 101, "method": "tools/call", "params": {"name": "3bp_get_status", "arguments": {}}}),
                json.dumps({"jsonrpc": "2.0", "id": 102, "method": "ping"}),
            ]
            stdin = io.StringIO("\n".join(frames) + "\n")
            stdout = io.StringIO()
            stderr = io.StringIO()
            rc = self.server.serve_streams(stdin, stdout, stderr)
            self.assertEqual(rc, 0)
            self.assertIn("unexpected internal crash", stderr.getvalue())
            out_frames = [json.loads(ln) for ln in stdout.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(out_frames), 2)
            self.assertEqual(out_frames[0]["id"], 101)
            self.assertEqual(out_frames[0]["error"]["code"], -32603)
            self.assertEqual(out_frames[1], {"jsonrpc": "2.0", "id": 102, "result": {}})
        finally:
            self.server._tool_get_status = orig_get_status  # type: ignore[method-assign]

        # 4. Live subprocess stdio probe: limit=null followed by ping must not crash server.
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["TRIBODY_HOME"] = str(self.data_dir)
        proc = subprocess.Popen(
            [sys.executable, "-m", "tribody", "mcp", "--workspace", str(self.workspace)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "3bp_list_tasks", "arguments": {"limit": None}}},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        ]
        out, err = proc.communicate("\n".join(json.dumps(r) for r in reqs) + "\n", timeout=15)
        self.assertEqual(proc.returncode, 0, f"stderr: {err}")
        parsed = [json.loads(ln) for ln in out.splitlines() if ln.strip()]
        self.assertEqual(len(parsed), 2)
        self.assertFalse(parsed[0]["result"]["isError"])
        self.assertEqual(parsed[1], {"jsonrpc": "2.0", "id": 2, "result": {}})


class TestMCPToolsAndSafetyGuards(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tribody-mcp-tools-")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.workspace = self.root / "app"
        self.workspace.mkdir(parents=True)
        (self.workspace / "main.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        tests_dir = self.workspace / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_main.py").write_text(
            "import unittest\nfrom main import add\n"
            "class T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n",
            encoding="utf-8",
        )
        self.captured_runs: list[dict] = []

        def fake_runner(argv: list[str], workspace: Path, job: dict, child_env: dict[str, str]) -> str:
            self.captured_runs.append({"argv": argv, "workspace": str(workspace), "job": job, "env": dict(child_env)})
            return "Implemented requested change cleanly and checked tests."

        def fake_cmd(role: str, reviewing: bool, model: str | None) -> list[str]:
            return [f"mock-{role}", "--review" if reviewing else "--exec", model or "default"]

        self.server = TriBodyMCPServer(
            data_dir=self.data_dir,
            default_workspace=self.workspace,
            env={"TRIBODY_MCP_CALLER_ROLE": "hub"},
            worker_runner=fake_runner,
            command_builder=fake_cmd,
        )
        # Seed fresh quotas for deterministic routing tests
        self.server.store.set_quota("hub", 82.0, source="manual")
        self.server.store.set_quota("executor", 78.0, source="manual")
        self.server.store.set_quota("advisor", 75.0, source="manual")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_status_preserves_codex_quota_isolation(self) -> None:
        # Even if antigravity cache has a claude_gpt pool reading, Codex executor never inherits it.
        update_config(self.data_dir, {"collectors": {"antigravity": {"enabled": True}}}, strict=True)
        future_reset = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=4)).isoformat()
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        (self.data_dir / "antigravity-usage.json").write_text(
            json.dumps({
                "status": "ok",
                "quotas": {
                    "gemini": {"remaining_pct": 66.0, "window_label": "5h", "resets_at": future_reset, "synced_at": now_iso, "source": "agy_usage", "pool": "gemini"},
                    "claude": {"remaining_pct": 44.0, "window_label": "5h", "resets_at": future_reset, "synced_at": now_iso, "source": "agy_usage", "pool": "claude_gpt"},
                },
            }),
            encoding="utf-8",
        )
        payload, is_err = _call_tool(self.server, "3bp_get_status")
        self.assertFalse(is_err)
        self.assertEqual(payload["quotas"]["hub"]["source"], "agy_usage")
        self.assertEqual(payload["quotas"]["hub"]["remaining_pct"], 66.0)
        self.assertEqual(payload["quotas"]["advisor"]["source"], "agy_usage")
        self.assertEqual(payload["quotas"]["advisor"]["remaining_pct"], 44.0)
        # Executor (Codex) stays strictly isolated on its own manual/codex_cli source, NOT agy_usage
        self.assertNotEqual(payload["quotas"]["executor"]["source"], "agy_usage")
        self.assertEqual(payload["quotas"]["executor"]["remaining_pct"], 78.0)
        self.assertTrue(payload["codex_quota_isolation"]["isolated"])
        self.assertFalse(payload["codex_quota_isolation"]["inferred_from_antigravity_pool"])

    def test_invalid_child_leaves_no_partial_tasks(self):
        _, err = _call_tool(self.server, "3bp_create_task", dict(
            goal="Plan API", subtasks=[{"title": "valid"}, {"title": ""}]))
        self.assertTrue(err)
        self.assertFalse(self.server.store.get_tasks())

    def test_confirmation_binds_workspace_and_worker(self):
        args = dict(title="Plan API", domain="architecture_planning", coordinator_role="codex",
                    workspace=str(self.workspace), idempotency_key="preview-scope")
        tool = "3bp_dispatch_task"
        preview, err = _call_tool(self.server, tool, args)
        self.assertFalse(err)
        args.update(confirm=True, route_id=preview["route"]["route_id"])
        for change in (dict(workspace=str(self.root)), dict(execute_worker=True), dict(intent="different")):
            _, err = _call_tool(self.server, tool, dict(args, **change))
            self.assertTrue(err)
        self.assertFalse(self.server.store.get_tasks())
        self.assertFalse(self.captured_runs)

    def test_top_level_worker_cannot_relaunch_itself(self):
        result, err = _call_tool(self.server, "3bp_dispatch_task", dict(
            title="Plan API", domain="architecture_planning", coordinator_role="hub", execute_worker=True))
        self.assertFalse(err)
        self.assertFalse(result["safety_check"]["allowed"])

    def test_nl_task_creation_decomposition_and_idempotency(self) -> None:
        self.assertEqual(infer_domain("Design a dark observatory color palette"), "visual_aesthetic_design")
        self.assertEqual(infer_domain("Plan architecture RFC for event bus"), "architecture_planning")
        self.assertEqual(infer_domain("Add regression tests and verify receipts"), "test_and_verification")
        self.assertEqual(infer_domain("Refactor scheduler worker pipeline"), "multi_file_engineering")

        res1, is_err = _call_tool(self.server, "3bp_create_task", {
            "goal": "Refactor payment retry logic cleanly",
            "intent": "Add exponential backoff without breaking API signatures",
            "non_goals": ["No database schema migration"],
            "acceptance_criteria": ["unittest suite passes"],
            "workspace": str(self.workspace),
            "idempotency_key": "create-pay-001",
            "auto_decompose": True,
        })
        self.assertFalse(is_err)
        self.assertFalse(res1["duplicate"])
        self.assertEqual(len(res1["subtasks"]), 3)
        parent_id = res1["task"]["task_id"]
        self.assertTrue(all(st["workflow"]["parent_task_id"] == parent_id for st in res1["subtasks"]))

        # Retry with same idempotency_key returns existing task without creating duplicates
        res2, is_err2 = _call_tool(self.server, "3bp_create_task", {
            "goal": "Refactor payment retry logic cleanly",
            "workspace": str(self.workspace),
            "idempotency_key": "create-pay-001",
        })
        self.assertFalse(is_err2)
        self.assertTrue(res2["duplicate"])
        self.assertEqual(res2["task"]["task_id"], parent_id)

    def test_strategy_inspect_switch_override_and_conflict(self) -> None:
        cur, is_err = _call_tool(self.server, "3bp_get_strategy")
        self.assertFalse(is_err)
        self.assertIn("engineering_sprint", cur["presets"])
        rev = cur["revision"]

        upd, is_err = _call_tool(self.server, "3bp_update_strategy", {
            "preset": "engineering_sprint",
            "revision": rev,
            "executor_profile": "sol",
        })
        self.assertFalse(is_err)
        self.assertEqual(upd["strategy"]["preset"], "engineering_sprint")
        self.assertEqual(upd["executor_profile"], "sol")

        # Stale revision triggers conflict
        stale, is_err = _call_tool(self.server, "3bp_update_strategy", {
            "preset": "quota_conservation",
            "revision": rev,
        })
        self.assertTrue(is_err)
        self.assertEqual(stale["code"], "conflict")

        # Self-review rejected when cross_audit_enabled is True
        bad, is_err = _call_tool(self.server, "3bp_update_strategy", {
            "division_matrix": {"multi_file_engineering": {"primary": "executor", "reviewer": "executor"}},
        })
        self.assertTrue(is_err)
        self.assertIn("independent reviewer", bad["error"])

    def test_bidirectional_dispatch_confirmation_gate_worker_and_dedup(self) -> None:
        # Codex acting as coordinator routing an architecture task to Gemini (hub)
        preview, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Plan API contract for billing v2",
            "domain": "architecture_planning",
            "coordinator_role": "codex",
            "workspace": str(self.workspace),
            "execute_worker": True,
            "cli_model": "gemini-4-neon",
        })
        self.assertFalse(is_err)
        self.assertTrue(preview["dry_run"])
        self.assertTrue(preview["confirmation_required"])
        self.assertEqual(preview["handoff_direction"], "executor->hub")
        self.assertTrue(preview["worker_preview"]["ready"])
        self.assertEqual(len(self.server.store.get_tasks()), 0)  # Zero side effects!
        self.assertEqual(len(self.captured_runs), 0)

        # confirm=True without route_id rejected
        no_route, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Plan API contract for billing v2",
            "domain": "architecture_planning",
            "coordinator_role": "codex",
            "confirm": True,
            "idempotency_key": "disp-001",
        })
        self.assertTrue(is_err)

        # Confirmed dispatch + mocked worker execution injects recursion guard env vars
        route_id = preview["route"]["route_id"]
        confirmed, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Plan API contract for billing v2",
            "domain": "architecture_planning",
            "coordinator_role": "codex",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": route_id,
            "idempotency_key": "disp-001",
            "execute_worker": True,
            "cli_model": "gemini-4-neon",
        })
        self.assertFalse(is_err)
        self.assertFalse(confirmed["dry_run"])
        self.assertEqual(len(self.captured_runs), 1)
        child_env = self.captured_runs[0]["env"]
        self.assertEqual(child_env["TRIBODY_MCP_CALL_DEPTH"], "1")
        self.assertEqual(child_env["TRIBODY_MCP_CALLER_ROLE"], "hub")
        self.assertIn("executor:", child_env["TRIBODY_MCP_LINEAGE"])
        self.assertIn("hub:", child_env["TRIBODY_MCP_LINEAGE"])
        self.assertEqual(confirmed["task"]["workflow"]["state"], "review")

        # Same idempotency_key returns duplicate=True without spawning a second worker!
        retry, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Plan API contract for billing v2",
            "domain": "architecture_planning",
            "coordinator_role": "codex",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": route_id,
            "idempotency_key": "disp-001",
            "execute_worker": True,
            "cli_model": "gemini-4-neon",
        })
        self.assertFalse(is_err)
        self.assertTrue(retry["duplicate"])
        self.assertEqual(len(self.captured_runs), 1)

        # Different idempotency_key for the exact same active task within dedup window is blocked!
        dup_active, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Plan API contract for billing v2",
            "domain": "architecture_planning",
            "coordinator_role": "codex",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": route_id,
            "idempotency_key": "disp-002",
        })
        self.assertTrue(is_err)
        self.assertEqual(dup_active["code"], "duplicate_active_dispatch")

    def test_anti_recursion_depth_cycle_and_self_block(self) -> None:
        # 1. Depth limit reached via env (even if caller tries to pass call_depth=0!)
        deep_server = TriBodyMCPServer(
            data_dir=self.data_dir,
            default_workspace=self.workspace,
            env={"TRIBODY_MCP_CALL_DEPTH": "2", "TRIBODY_MCP_MAX_DEPTH": "2", "TRIBODY_MCP_CALLER_ROLE": "hub"},
        )
        preview, _ = _call_tool(deep_server, "3bp_dispatch_task", {
            "title": "Nested build task",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
        })
        self.assertFalse(preview["safety_check"]["allowed"])
        self.assertEqual(preview["safety_check"]["guard_error"]["code"], "recursion_depth_exceeded")

        blocked, is_err = _call_tool(deep_server, "3bp_dispatch_task", {
            "title": "Nested build task",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": preview["route"]["route_id"],
            "idempotency_key": "deep-001",
            "call_depth": 0,  # Attempted downgrade must fail!
        })
        self.assertTrue(is_err)
        self.assertEqual(blocked["code"], "recursion_depth_exceeded")

        # 2. Cyclic A->B->A dispatch blocked (hub -> executor -> hub)
        cycle_server = TriBodyMCPServer(
            data_dir=self.data_dir,
            default_workspace=self.workspace,
            env={
                "TRIBODY_MCP_CALL_DEPTH": "1",
                "TRIBODY_MCP_MAX_DEPTH": "3",
                "TRIBODY_MCP_CALLER_ROLE": "executor",
                "TRIBODY_MCP_LINEAGE": "hub:T-ROOT,executor:T-ROOT:RUN-1",
            },
        )
        c_prev, _ = _call_tool(cycle_server, "3bp_dispatch_task", {
            "title": "Plan bounce back to hub",
            "domain": "architecture_planning",
            "workspace": str(self.workspace),
        })
        c_res, is_err = _call_tool(cycle_server, "3bp_dispatch_task", {
            "title": "Plan bounce back to hub",
            "domain": "architecture_planning",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": c_prev["route"]["route_id"],
            "idempotency_key": "cycle-001",
        })
        self.assertTrue(is_err)
        self.assertEqual(c_res["code"], "recursion_cycle_detected")

        # 3. Direct helper check for nested self-recursion
        with self.assertRaises(ValueError) as ctx:
            evaluate_recursion_guard(
                env={"TRIBODY_MCP_CALL_DEPTH": "1", "TRIBODY_MCP_MAX_DEPTH": "3"},
                caller_role="executor",
                target_role="executor",
            )
        self.assertIn("self-dispatch", str(ctx.exception))

    def test_cross_model_review_advisor_gate_rework_breaker_and_receipts(self) -> None:
        # Create and dispatch an engineering task (owner=executor, reviewer=hub)
        prev, _ = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Add helper unit test",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
        })
        disp, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Add helper unit test",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": prev["route"]["route_id"],
            "idempotency_key": "rev-001",
        })
        self.assertFalse(is_err)
        task_id = disp["task"]["task_id"]

        # Create & verify real deterministic receipt
        created_rcpt, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "create",
            "workspace": str(self.workspace),
            "task_id": task_id,
            "commands": ["python3 -m unittest discover -s tests"],
            "summary": "Verified main.py",
        })
        self.assertFalse(is_err)
        receipt_path = created_rcpt["receipt_path"]
        verified_rcpt, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "verify",
            "receipt_path": receipt_path,
            "attach_to_task": True,
        })
        self.assertFalse(is_err)
        self.assertEqual(verified_rcpt["verdict"], "PASS")

        # Non-allowlisted verification command must be blocked
        bad_cmd, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "create",
            "workspace": str(self.workspace),
            "task_id": task_id,
            "commands": ["rm -rf /"],
        })
        self.assertTrue(is_err)
        self.assertEqual(bad_cmd["code"], "command_not_allowlisted")

        # Request review with auto snapshot hash
        rev_req, is_err = _call_tool(self.server, "3bp_request_review", {
            "task_id": task_id,
            "author_role": "executor",
            "reviewer_role": "hub",
            "brief": "Added unit test and verified clean snapshot.",
            "workspace": str(self.workspace),
            "compute_snapshot": True,
        })
        self.assertFalse(is_err)
        self.assertEqual(rev_req["task"]["workflow"]["state"], "review")

        # Submit changes_requested repeatedly until rework_stop_limit (default 3) trips arbitration!
        for round_idx in range(1, 4):
            if round_idx > 1:
                rev_req, is_err = _call_tool(self.server, "3bp_request_review", {
                    "task_id": task_id,
                    "author_role": "executor",
                    "reviewer_role": "hub",
                    "brief": f"Rework submission #{round_idx}",
                    "workspace": str(self.workspace),
                    "compute_snapshot": True,
                })
                self.assertFalse(is_err)
            verdict, is_err = _call_tool(self.server, "3bp_submit_review_verdict", {
                "task_id": task_id,
                "verdict": "changes_requested",
                "feedback": f"Needs adjustment round {round_idx}",
                "workspace": str(self.workspace),
            })
            self.assertFalse(is_err)

        self.assertEqual(verdict["task"]["workflow"]["state"], "arbitration")
        self.assertEqual(verdict["task"]["status"], "blocked")
        self.assertEqual(verdict["task"]["rework_count"], 3)

        # Inspect task via 3bp_get_task & 3bp_list_tasks
        detail, is_err = _call_tool(self.server, "3bp_get_task", {"task_id": task_id})
        self.assertFalse(is_err)
        self.assertEqual(len(detail["reviews"]), 3)
        self.assertGreaterEqual(len(detail["decisions"]), 1)
        self.assertEqual(len(detail["receipt_files"]), 1)

        listing, is_err = _call_tool(self.server, "3bp_list_tasks", {"workflow_state": "arbitration"})
        self.assertFalse(is_err)
        self.assertEqual(listing["total"], 1)

    def test_advisor_brief_cap_and_gate_enforcement(self) -> None:
        # Switch strategy so visual_aesthetic_design uses hub primary & advisor reviewer
        _call_tool(self.server, "3bp_update_strategy", {"preset": "engineering_sprint"})
        prev, _ = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Refine card hierarchy",
            "domain": "visual_aesthetic_design",
            "workspace": str(self.workspace),
        })
        disp, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Refine card hierarchy",
            "domain": "visual_aesthetic_design",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": prev["route"]["route_id"],
            "idempotency_key": "adv-001",
        })
        self.assertFalse(is_err)
        task_id = disp["task"]["task_id"]
        snap, _ = snapshot_hash(self.workspace)

        # Oversized brief (>3KB) rejected
        oversized, is_err = _call_tool(self.server, "3bp_request_review", {
            "task_id": task_id,
            "author_role": "hub",
            "reviewer_role": "advisor",
            "brief": "x" * 3500,
            "receipt_hash": snap,
            "confirm_advisor": True,
        })
        self.assertTrue(is_err)
        self.assertEqual(oversized["code"], "brief_too_large")

        # Missing confirm_advisor rejected
        no_confirm, is_err = _call_tool(self.server, "3bp_request_review", {
            "task_id": task_id,
            "author_role": "hub",
            "reviewer_role": "advisor",
            "brief": "Concise visual brief.",
            "receipt_hash": snap,
            "confirm_advisor": False,
        })
        self.assertTrue(is_err)
        self.assertIn("advisor_unavailable", no_confirm["error"])

        # Valid confirm_advisor succeeds and consumes 1 gate slot
        ok_adv, is_err = _call_tool(self.server, "3bp_request_review", {
            "task_id": task_id,
            "author_role": "hub",
            "reviewer_role": "advisor",
            "brief": "Concise visual brief.",
            "receipt_hash": snap,
            "confirm_advisor": True,
        })
        self.assertFalse(is_err)
        self.assertEqual(ok_adv["review"]["reviewer_role"], "advisor")

    def test_lifecycle_control_pause_resume_bounded_rework_cancel(self) -> None:
        created, is_err = _call_tool(self.server, "3bp_create_task", {
            "goal": "Implement metrics exporter",
            "workspace": str(self.workspace),
        })
        self.assertFalse(is_err)
        task_id = created["task"]["task_id"]

        paused, is_err = _call_tool(self.server, "3bp_control_task", {
            "task_id": task_id,
            "action": "pause",
            "reason": "Waiting on upstream spec",
        })
        self.assertFalse(is_err)
        self.assertEqual(paused["task"]["workflow"]["state"], "paused")

        resumed, is_err = _call_tool(self.server, "3bp_control_task", {
            "task_id": task_id,
            "action": "resume",
        })
        self.assertFalse(is_err)
        self.assertEqual(resumed["task"]["workflow"]["state"], "queued")

        # Bounded rework respects rework_stop_limit (3)
        rw1, is_err = _call_tool(self.server, "3bp_control_task", {"task_id": task_id, "action": "rework", "reason": "Fix edge case 1"})
        self.assertFalse(is_err)
        self.assertEqual(rw1["rework_count"], 1)
        rw2, is_err = _call_tool(self.server, "3bp_control_task", {"task_id": task_id, "action": "rework", "reason": "Fix edge case 2"})
        self.assertFalse(is_err)
        self.assertEqual(rw2["rework_count"], 2)
        rw3, is_err = _call_tool(self.server, "3bp_control_task", {"task_id": task_id, "action": "rework", "reason": "Fix edge case 3"})
        self.assertTrue(is_err)
        self.assertTrue(rw3["circuit_breaker_tripped"])
        self.assertEqual(rw3["task"]["workflow"]["state"], "arbitration")

        _, blocked = _call_tool(self.server, "3bp_control_task", {"task_id": task_id, "action": "pause"})
        self.assertTrue(blocked)
        # Cancel requires confirm=True when running; works directly when not running
        canceled, is_err = _call_tool(self.server, "3bp_control_task", {
            "task_id": task_id,
            "action": "cancel",
            "reason": "Superseded",
        })
        self.assertFalse(is_err)
        self.assertEqual(canceled["task"]["workflow"]["state"], "canceled")
        self.assertEqual(canceled["task"]["status"], "canceled")

    def test_workspace_isolation_snapshot_tamper_and_active_cancel_gate(self) -> None:
        other_ws = self.root / "other_proj"
        other_ws.mkdir()
        (other_ws / "x.py").write_text("X = 1\n", encoding="utf-8")

        prev, _ = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Isolate workspace task",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
        })
        disp, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Isolate workspace task",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": prev["route"]["route_id"],
            "idempotency_key": "iso-001",
        })
        self.assertFalse(is_err)
        task_id = disp["task"]["task_id"]

        # Mismatched workspace rejected on review request
        mismatch, is_err = _call_tool(self.server, "3bp_request_review", {
            "task_id": task_id,
            "author_role": "executor",
            "reviewer_role": "hub",
            "brief": "Check wrong workspace",
            "workspace": str(other_ws),
            "compute_snapshot": True,
        })
        self.assertTrue(is_err)
        self.assertEqual(mismatch["code"], "workspace_isolation_mismatch")

        # Submit review on real workspace, then mutate a file before verdict -> snapshot_hash_mismatch!
        ok_rev, is_err = _call_tool(self.server, "3bp_request_review", {
            "task_id": task_id,
            "author_role": "executor",
            "reviewer_role": "hub",
            "brief": "Ready for review",
            "workspace": str(self.workspace),
            "compute_snapshot": True,
        })
        self.assertFalse(is_err)
        (self.workspace / "main.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
        tampered, is_err = _call_tool(self.server, "3bp_submit_review_verdict", {
            "task_id": task_id,
            "verdict": "approved",
            "feedback": "Looks good",
            "workspace": str(self.workspace),
        })
        self.assertTrue(is_err)
        self.assertEqual(tampered["code"], "snapshot_hash_mismatch")

        # Active running task cancel requires confirm=True
        task = self.server._find_task(task_id)
        flow = dict(task["workflow"], state="running")
        self.server.store.update_task(task_id, workflow=flow, status="in_progress")
        cancel_prev, is_err = _call_tool(self.server, "3bp_control_task", {
            "task_id": task_id,
            "action": "cancel",
        })
        self.assertFalse(is_err)
        self.assertTrue(cancel_prev["dry_run"])
        self.assertTrue(cancel_prev["confirmation_required"])
        cancel_ok, is_err = _call_tool(self.server, "3bp_control_task", {
            "task_id": task_id,
            "action": "cancel",
            "confirm": True,
            "reason": "Confirmed stop",
        })
        self.assertFalse(is_err)
        self.assertEqual(cancel_ok["task"]["workflow"]["state"], "canceled")

    def test_advisor_5h_gate_cap_blocks_exhausted_requests(self) -> None:
        result, err = _call_tool(self.server, "3bp_update_strategy", {"preset": "quota_conservation"})
        self.assertFalse(err)
        for domain, row in result["strategy"]["division_matrix"].items():
            if domain == "visual_aesthetic_design":
                self.assertEqual(row, {"primary": "hub", "reviewer": "advisor"})
            else:
                self.assertEqual(set(row.values()), {"hub", "executor"})
        self.assertEqual(result["strategy"]["thresholds"]["advisor_5h_gate_limit"], 2)
        design, err = _call_tool(self.server, "3bp_create_task", {
            "domain": "visual_aesthetic_design", "goal": "Plan visual hierarchy", "auto_decompose": True,
        })
        self.assertFalse(err)
        self.assertEqual(design["task"]["workflow"]["visual_stage"], "final_acceptance")
        self.assertEqual([t["workflow"]["reviewer"] for t in design["subtasks"]], ["advisor", "hub", "hub"])
        _call_tool(self.server, "3bp_update_strategy", {"thresholds": {"advisor_5h_gate_limit": 1}})
        snap, _ = snapshot_hash(self.workspace)

        for idx in (1, 2):
            prev, _ = _call_tool(self.server, "3bp_dispatch_task", {
                "title": f"Visual polish #{idx}",
                "domain": "visual_aesthetic_design",
                "workspace": str(self.workspace),
            })
            disp, is_err = _call_tool(self.server, "3bp_dispatch_task", {
                "title": f"Visual polish #{idx}",
                "domain": "visual_aesthetic_design",
                "workspace": str(self.workspace),
                "confirm": True,
                "route_id": prev["route"]["route_id"],
                "idempotency_key": f"cap-{idx}",
            })
            self.assertFalse(is_err)
            res, is_err = _call_tool(self.server, "3bp_request_review", {
                "task_id": disp["task"]["task_id"],
                "author_role": "hub",
                "reviewer_role": "advisor",
                "brief": f"Visual check #{idx}",
                "receipt_hash": snap,
                "confirm_advisor": True,
            })
            if idx == 1:
                self.assertFalse(is_err)
            else:
                self.assertTrue(is_err)
                self.assertIn("advisor_unavailable", res["error"])

    def test_receipt_binding_blocks_foreign_task_workspace_and_hash(self) -> None:
        other_ws = self.root / "ws2"
        other_ws.mkdir()
        (other_ws / "ok.py").write_text("OK = True\n", encoding="utf-8")

        prev, _ = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Enforce strict receipt binding",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
        })
        disp, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Enforce strict receipt binding",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": prev["route"]["route_id"],
            "idempotency_key": "rcpt-bind-001",
        })
        self.assertFalse(is_err)
        task_id = disp["task"]["task_id"]

        rev_req, is_err = _call_tool(self.server, "3bp_request_review", {
            "task_id": task_id,
            "author_role": "executor",
            "reviewer_role": "hub",
            "brief": "Ready for receipt-bound review.",
            "workspace": str(self.workspace),
            "compute_snapshot": True,
        })
        self.assertFalse(is_err)
        self.assertEqual(rev_req["task"]["workflow"]["state"], "review")

        # Case A: Passing receipt from unrelated task & workspace must be rejected on both tools.
        foreign_rcpt, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "create",
            "workspace": str(other_ws),
            "task_id": "T-OTHER",
            "commands": [],
            "summary": "Unrelated workspace receipt",
        })
        self.assertFalse(is_err)
        foreign_path = foreign_rcpt["receipt_path"]

        bad_verdict, is_err = _call_tool(self.server, "3bp_submit_review_verdict", {
            "task_id": task_id,
            "verdict": "approved",
            "feedback": "Trying foreign receipt",
            "receipt_path": foreign_path,
        })
        self.assertTrue(is_err)
        self.assertEqual(bad_verdict["code"], "receipt_task_mismatch")

        bad_attach, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "verify",
            "receipt_path": foreign_path,
            "task_id": task_id,
            "attach_to_task": True,
        })
        self.assertTrue(is_err)
        self.assertEqual(bad_attach["code"], "receipt_task_mismatch")

        # Case B: Same task_id but different workspace must be rejected on both tools.
        wrong_ws_rcpt, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "create",
            "workspace": str(other_ws),
            "task_id": task_id,
            "commands": [],
            "summary": "Wrong workspace same task_id",
        })
        self.assertFalse(is_err)
        wrong_ws_path = wrong_ws_rcpt["receipt_path"]

        bad_ws_verdict, is_err = _call_tool(self.server, "3bp_submit_review_verdict", {
            "task_id": task_id,
            "verdict": "approved",
            "feedback": "Trying wrong workspace receipt",
            "receipt_path": wrong_ws_path,
        })
        self.assertTrue(is_err)
        self.assertEqual(bad_ws_verdict["code"], "receipt_workspace_mismatch")

        bad_ws_attach, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "verify",
            "receipt_path": wrong_ws_path,
            "task_id": task_id,
            "attach_to_task": True,
        })
        self.assertTrue(is_err)
        self.assertEqual(bad_ws_attach["code"], "receipt_workspace_mismatch")

        # Case C: Same task_id & workspace, but receipt snapshot hash differs from task's submitted receipt_hash.
        orig_main = (self.workspace / "main.py").read_text(encoding="utf-8")
        try:
            (self.workspace / "main.py").write_text(orig_main + "# mutated\n", encoding="utf-8")
            stale_hash_rcpt, is_err = _call_tool(self.server, "3bp_verify_receipt", {
                "action": "create",
                "workspace": str(self.workspace),
                "task_id": task_id,
                "commands": [],
                "summary": "Mismatched snapshot hash receipt",
            })
            self.assertFalse(is_err)
            stale_hash_path = stale_hash_rcpt["receipt_path"]

            bad_hash_verdict, is_err = _call_tool(self.server, "3bp_submit_review_verdict", {
                "task_id": task_id,
                "verdict": "approved",
                "feedback": "Trying mismatched hash receipt",
                "receipt_path": stale_hash_path,
            })
            self.assertTrue(is_err)
            self.assertEqual(bad_hash_verdict["code"], "receipt_hash_mismatch")

            bad_hash_attach, is_err = _call_tool(self.server, "3bp_verify_receipt", {
                "action": "verify",
                "receipt_path": stale_hash_path,
                "task_id": task_id,
                "attach_to_task": True,
            })
            self.assertTrue(is_err)
            self.assertEqual(bad_hash_attach["code"], "receipt_hash_mismatch")
        finally:
            (self.workspace / "main.py").write_text(orig_main, encoding="utf-8")

        # Task must still be unapproved and unverified after all bypass attempts.
        mid = self.server._find_task(task_id)
        self.assertEqual(mid["workflow"]["state"], "review")
        self.assertNotEqual(mid.get("receipt_verified"), True)

        # Case D: Legitimate receipt matching task_id, workspace, and snapshot_hash succeeds.
        good_rcpt, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "create",
            "workspace": str(self.workspace),
            "task_id": task_id,
            "commands": ["python3 -m unittest discover -s tests"],
            "summary": "Valid bound receipt",
        })
        self.assertFalse(is_err)
        good_path = good_rcpt["receipt_path"]

        ok_attach, is_err = _call_tool(self.server, "3bp_verify_receipt", {
            "action": "verify",
            "receipt_path": good_path,
            "task_id": task_id,
            "attach_to_task": True,
        })
        self.assertFalse(is_err)
        self.assertEqual(ok_attach["verdict"], "PASS")

        ok_verdict, is_err = _call_tool(self.server, "3bp_submit_review_verdict", {
            "task_id": task_id,
            "verdict": "approved",
            "feedback": "Receipt bound and verified.",
            "receipt_path": good_path,
        })
        self.assertFalse(is_err)
        self.assertEqual(ok_verdict["task"]["workflow"]["state"], "approved")
        self.assertTrue(ok_verdict["task"]["receipt_verified"])

    def test_idempotent_retry_not_masked_after_allow_duplicate(self) -> None:
        prev, _ = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Run nightly indexing job",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
        })
        route_id = prev["route"]["route_id"]

        first, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Run nightly indexing job",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": route_id,
            "idempotency_key": "nightly-k1",
        })
        self.assertFalse(is_err)
        self.assertFalse(first["duplicate"])

        second, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Run nightly indexing job",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": route_id,
            "idempotency_key": "nightly-k2",
            "allow_duplicate": True,
        })
        self.assertFalse(is_err)
        self.assertFalse(second["duplicate"])
        self.assertNotEqual(first["task"]["task_id"], second["task"]["task_id"])

        # Retrying the second task with its idempotency_key (and allow_duplicate=False) must return
        # duplicate=True for task #2 instead of failing with duplicate_active_dispatch from task #1.
        retry_second, is_err = _call_tool(self.server, "3bp_dispatch_task", {
            "title": "Run nightly indexing job",
            "domain": "multi_file_engineering",
            "workspace": str(self.workspace),
            "confirm": True,
            "route_id": route_id,
            "idempotency_key": "nightly-k2",
        })
        self.assertFalse(is_err)
        self.assertTrue(retry_second["duplicate"])
        self.assertEqual(retry_second["task"]["task_id"], second["task"]["task_id"])

    def test_rework_rejected_when_already_in_arbitration(self) -> None:
        created, is_err = _call_tool(self.server, "3bp_create_task", {
            "goal": "Stabilize queue consumer",
            "workspace": str(self.workspace),
        })
        self.assertFalse(is_err)
        task_id = created["task"]["task_id"]

        for idx in (1, 2):
            rw, is_err = _call_tool(self.server, "3bp_control_task", {
                "task_id": task_id,
                "action": "rework",
                "reason": f"Fix issue #{idx}",
            })
            self.assertFalse(is_err)
            self.assertEqual(rw["rework_count"], idx)

        tripped, is_err = _call_tool(self.server, "3bp_control_task", {
            "task_id": task_id,
            "action": "rework",
            "reason": "Fix issue #3",
        })
        self.assertTrue(is_err)
        self.assertTrue(tripped["circuit_breaker_tripped"])
        self.assertEqual(tripped["task"]["workflow"]["state"], "arbitration")
        self.assertEqual(tripped["task"]["rework_count"], 3)

        before_detail, _ = _call_tool(self.server, "3bp_get_task", {"task_id": task_id})
        decision_count_before = len(before_detail["decisions"])
        self.assertEqual(decision_count_before, 1)

        # Calling rework again while in arbitration must fail with conflict and NOT mutate count/decisions.
        blocked, is_err = _call_tool(self.server, "3bp_control_task", {
            "task_id": task_id,
            "action": "rework",
            "reason": "Should be rejected while in arbitration",
        })
        self.assertTrue(is_err)
        self.assertEqual(blocked["code"], "conflict")

        after_detail, _ = _call_tool(self.server, "3bp_get_task", {"task_id": task_id})
        self.assertEqual(after_detail["task"]["rework_count"], 3)
        self.assertEqual(after_detail["task"]["workflow"]["state"], "arbitration")
        self.assertEqual(len(after_detail["decisions"]), decision_count_before)

    def test_update_strategy_invalid_executor_profile_causes_no_partial_write(self) -> None:
        before, is_err = _call_tool(self.server, "3bp_get_strategy")
        self.assertFalse(is_err)
        orig_preset = before["strategy"]["preset"]
        orig_revision = before["revision"]
        orig_profile = before["executor_profile"]

        bad, is_err = _call_tool(self.server, "3bp_update_strategy", {
            "preset": "quota_conservation",
            "executor_profile": "invalid_profile_xyz",
        })
        self.assertTrue(is_err)
        self.assertEqual(bad["code"], "invalid_request")

        after, is_err = _call_tool(self.server, "3bp_get_strategy")
        self.assertFalse(is_err)
        self.assertEqual(after["strategy"]["preset"], orig_preset)
        self.assertEqual(after["revision"], orig_revision)
        self.assertEqual(after["executor_profile"], orig_profile)


class TestMCPInstall(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tribody-mcp-inst-")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.fake_home = self.root / "home"
        self.fake_home.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_dry_run_apply_idempotent_merge_and_doctor(self) -> None:
        codex_cfg = self.fake_home / ".codex" / "config.toml"
        agy_cfg = self.fake_home / ".gemini" / "config" / "mcp_config.json"
        legacy_agy = self.fake_home / ".gemini" / "antigravity" / "mcp_config.json"
        legacy_agy.parent.mkdir(parents=True, exist_ok=True)
        legacy_agy.write_text('{"mcpServers": {}}\n', encoding="utf-8")

        # Pre-populate existing user configs to verify zero destructive overwrites
        codex_cfg.parent.mkdir(parents=True, exist_ok=True)
        codex_cfg.write_text(
            '# User comment\nmodel = "gpt-6.3"\n\n[mcp_servers.other]\ncommand = "npx"\nargs = ["-y", "other-mcp"]\n',
            encoding="utf-8",
        )
        agy_cfg.parent.mkdir(parents=True, exist_ok=True)
        agy_cfg.write_text(
            json.dumps({"mcpServers": {"keep-me": {"command": "node", "args": ["keep.js"]}}}, indent=2),
            encoding="utf-8",
        )

        # Dry-run writes nothing
        dry = install_mcp_config(
            client="all",
            apply=False,
            data_dir=self.data_dir,
            home=self.fake_home,
        )
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["mode"], "dry_run")
        self.assertFalse(dry["clients"]["codex"]["written"])
        self.assertFalse(dry["clients"]["antigravity"]["written"])
        self.assertIn("codex mcp add 3bp", dry["clients"]["codex"]["cli_command"])
        self.assertIn("agy mcp add", dry["clients"]["antigravity"]["cli_command"])
        self.assertIsNotNone(dry["clients"]["antigravity"]["note"])

        # Doctor reports unconfigured before apply
        doc_before = doctor_mcp_install(data_dir=self.data_dir, codex_config=codex_cfg, agy_config=agy_cfg, home=self.fake_home)
        self.assertFalse(doc_before["codex"]["configured"])
        self.assertFalse(doc_before["antigravity"]["configured"])
        self.assertTrue(doc_before["antigravity"]["legacy_config_exists"])

        # Apply merges idempotently
        applied = install_mcp_config(
            client="all",
            apply=True,
            data_dir=self.data_dir,
            codex_config=codex_cfg,
            agy_config=agy_cfg,
            home=self.fake_home,
        )
        self.assertTrue(applied["clients"]["codex"]["written"])
        self.assertTrue(applied["clients"]["antigravity"]["written"])

        # Verify Codex TOML parses cleanly and preserved existing keys/servers
        codex_text = codex_cfg.read_text(encoding="utf-8")
        self.assertIn("# User comment", codex_text)
        parsed_toml = tomllib.loads(codex_text)
        self.assertEqual(parsed_toml["model"], "gpt-6.3")
        self.assertEqual(parsed_toml["mcp_servers"]["other"]["command"], "npx")
        self.assertEqual(parsed_toml["mcp_servers"]["3bp"]["args"], ["-m", "tribody", "mcp"])
        self.assertEqual(parsed_toml["mcp_servers"]["3bp"]["env"]["TRIBODY_MCP_CALLER_ROLE"], "executor")

        # Verify Antigravity JSON preserved existing server and added tribody
        parsed_json = json.loads(agy_cfg.read_text(encoding="utf-8"))
        self.assertIn("keep-me", parsed_json["mcpServers"])
        self.assertEqual(parsed_json["mcpServers"]["3bp"]["args"], ["-m", "tribody", "mcp"])
        self.assertEqual(parsed_json["mcpServers"]["3bp"]["env"]["TRIBODY_MCP_CALLER_ROLE"], "hub")

        # Second apply is idempotent (changed=False)
        again = install_mcp_config(
            client="all",
            apply=True,
            data_dir=self.data_dir,
            codex_config=codex_cfg,
            agy_config=agy_cfg,
            home=self.fake_home,
        )
        self.assertFalse(again["clients"]["codex"]["changed"])
        self.assertFalse(again["clients"]["antigravity"]["changed"])

        # Doctor confirms both configured
        doc_after = doctor_mcp_install(data_dir=self.data_dir, codex_config=codex_cfg, agy_config=agy_cfg, home=self.fake_home)
        self.assertTrue(doc_after["codex"]["configured"])
        self.assertTrue(doc_after["antigravity"]["configured"])

    def test_migrate_only_matching_legacy_registration(self):
        spec = {"name": "3bp", "command": "python3", "args": ["-m", "tribody", "mcp"],
                "env": {"TRIBODY_HOME": "data", "PYTHONPATH": "repo"}}
        legacy = dict(spec, name="tribody")
        old = merge_codex_toml("", legacy)
        updated = merge_codex_toml(old, spec)
        self.assertEqual(set(tomllib.loads(updated)["mcp_servers"]), {"3bp"})
        self.assertEqual(updated, merge_codex_toml(updated, spec))
        old_json = merge_antigravity_json("", legacy)
        updated_json = merge_antigravity_json(json.dumps(old_json), spec)
        self.assertEqual(set(updated_json["mcpServers"]), {"3bp"})
        old_json["mcpServers"]["tribody"]["command"] = "unrelated"
        self.assertIn("tribody", merge_antigravity_json(json.dumps(old_json), spec)["mcpServers"])

    def test_merge_replaces_existing_tribody_section_cleanly(self) -> None:
        old_toml = (
            'model = "gpt-6.3"\n\n'
            '[mcp_servers.tribody]\ncommand = "old-py"\nargs = ["old"]\n\n'
            '[mcp_servers.tribody.env]\nFOO = "bar"\n\n'
            '[mcp_servers.second]\ncommand = "node"\n'
        )
        spec = {
            "name": "tribody",
            "command": "python3",
            "args": ["-m", "tribody", "mcp"],
            "env": {"PYTHONUTF8": "1"},
            "enabled": True,
            "startup_timeout_sec": 15,
            "tool_timeout_sec": 120,
        }
        merged = merge_codex_toml(old_toml, spec)
        parsed = tomllib.loads(merged)
        self.assertEqual(parsed["mcp_servers"]["tribody"]["command"], "python3")
        self.assertEqual(parsed["mcp_servers"]["tribody"]["env"], {"PYTHONUTF8": "1"})
        self.assertEqual(parsed["mcp_servers"]["second"]["command"], "node")

        merged_json = merge_antigravity_json(
            json.dumps({"mcpServers": {"tribody": {"command": "old"}, "other": {"command": "ok"}}}),
            {"name": "tribody", "command": "python3", "args": ["-m", "tribody", "mcp"], "env": {}},
        )
        self.assertEqual(merged_json["mcpServers"]["tribody"]["command"], "python3")
        self.assertEqual(merged_json["mcpServers"]["other"]["command"], "ok")

    def test_merge_preserves_array_of_tables_after_tribody(self) -> None:
        old_toml = (
            'model = "gpt-6.3"\n\n'
            '[mcp_servers.tribody]\ncommand = "old-py"\nargs = ["old"]\n\n'
            '[mcp_servers.tribody.env]\nOLD = "1"\n\n'
            '[[profiles]] # first profile\nname = "fast"\nmodel = "gpt-6.2"\n\n'
            '[[profiles]]\nname = "deep"\nmodel = "gpt-6.3"\n\n'
            '[features]\nshell_snapshot = true\n'
        )
        spec = {
            "name": "tribody",
            "command": "python3",
            "args": ["-m", "tribody", "mcp"],
            "env": {"PYTHONUTF8": "1", "TRIBODY_MCP_CALLER_ROLE": "executor"},
            "enabled": True,
            "startup_timeout_sec": 15,
            "tool_timeout_sec": 120,
        }
        merged = merge_codex_toml(old_toml, spec)
        parsed = tomllib.loads(merged)
        self.assertEqual(parsed["model"], "gpt-6.3")
        self.assertEqual(parsed["profiles"], [
            {"name": "fast", "model": "gpt-6.2"},
            {"name": "deep", "model": "gpt-6.3"},
        ])
        self.assertEqual(parsed["features"], {"shell_snapshot": True})
        self.assertEqual(parsed["mcp_servers"]["tribody"]["command"], "python3")
        self.assertEqual(parsed["mcp_servers"]["tribody"]["env"]["TRIBODY_MCP_CALLER_ROLE"], "executor")
        # Idempotent re-merge must produce identical text and preserve [[profiles]]
        self.assertEqual(merge_codex_toml(merged, spec), merged)

    def test_cli_mcp_install_json_subcommand(self) -> None:
        codex_cfg = self.root / "c.toml"
        agy_cfg = self.root / "a.json"
        buf = io.StringIO()
        old_stdout = sys.stdout
        try:
            sys.stdout = buf
            rc = cli_main([
                "mcp-install",
                "--client", "all",
                "--dry-run",
                "--json",
                "--data-dir", str(self.data_dir),
                "--codex-config", str(codex_cfg),
                "--agy-config", str(agy_cfg),
            ])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        out = json.loads(buf.getvalue())
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "dry_run")
        self.assertFalse(codex_cfg.exists())
        self.assertFalse(agy_cfg.exists())


if __name__ == "__main__":
    unittest.main()
