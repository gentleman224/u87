"""Local, zero-dependency, cross-project MCP stdio server for 3BP multi-agent orchestration.

Reuses existing 3BP strategy, routing, scheduler, worker, store, telemetry, and verification
modules without duplicating core state-machine logic. Communicates strictly via
newline-delimited JSON-RPC 2.0 on stdin/stdout (diagnostics on stderr only).
"""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping

from .antigravity import AntigravityMonitor
from .config import (
    EXECUTOR_PROFILES,
    ROLE_IDS,
    load_config,
    resolve_data_dir,
    update_config,
)
from .probe import probe_environment
from .routing import evaluate_gate_budget, evaluate_routing, reserve_advisor_gate
from .scheduler import Scheduler
from .store import TriBodyStore, utc_now
from .strategy import (
    DEFAULTS,
    GATE_LIMIT,
    THRESHOLDS,
    Conflict,
    availability,
    digest,
    effective,
    route as strategy_route,
    save_strategy,
    validate as validate_strategy,
)
from .verify import DEFAULT_ALLOWED_PREFIXES, create_receipt, snapshot_hash, verify_receipt
from .worker import command as worker_command

SERVER_NAME = "3bp"
SERVER_TITLE = "3bp mcp"
SERVER_VERSION = "1.0.0"

SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

DEFAULT_MAX_CALL_DEPTH = 2
HARD_MAX_CALL_DEPTH = 4
DEFAULT_DEDUP_WINDOW_SECONDS = 300
MAX_BRIEF_BYTES = 3072

# First 512 chars are intentionally self-contained per Codex MCP Server instructions guidance.
SERVER_INSTRUCTIONS = (
    "3BP coordinates Gemini (hub), Codex (executor), and Claude (advisor) across projects. "
    "Call these tools from natural language for quota/availability checks, task decomposition, "
    "strategy presets, intelligent routing, bidirectional dispatch, cross-model review, and task control. "
    "Either Gemini or Codex can coordinate. Default: Gemini+Codex lead main work & mutual review; "
    "Claude is reserved for aesthetic/critical gates (<=3KB briefs). Dispatch requires preview first, "
    "then confirm=true with route_id and idempotency_key.\n\n"
    "Operational rules:\n"
    "- For visual work with advisor review, create a task with auto_decompose=true. Ask Claude to set "
    "direction on the Design child before production. Gemini/Codex build and verify. Use the parent for "
    "Claude's final visual acceptance only. Confirm both calls separately. Never substitute a test pass for visual approval.\n"
    "- Pass `workspace` (absolute path to the active project) whenever working outside the default CWD.\n"
    "- Never bypass preview: call `3bp_dispatch_task` with `confirm=false` first, verify the route, "
    "then call again with `confirm=true`, `route_id`, and a unique `idempotency_key`.\n"
    "- Respect recursion guards (`TRIBODY_MCP_CALL_DEPTH`, `lineage`): never dispatch cyclic A->B->A loops.\n"
    "- Codex quota is strictly isolated and never inferred from Antigravity's shared Claude/GPT pool.\n"
    "- For verified completion, run `3bp_verify_receipt` to capture/check a deterministic SHA-256 snapshot."
)

# Named presets aligned with web/strategy.js and tribody/strategy.py (all pass strategy.validate).
STRATEGY_PRESETS: dict[str, dict[str, Any]] = {
    "gemini_codex_default": {
        "title_zh": "双主力默认 · Gemini + Codex 互审",
        "title_en": "Gemini + Codex Dual-Main (Default)",
        "desc_zh": "Gemini 与 Codex 分担规划、视觉、工程与测试并互审；Claude 仅在显式审美/关键决策/返工仲裁关口介入。",
        "desc_en": "Gemini and Codex lead main work with mutual review; Claude reserved for explicit aesthetic/critical/arbitration gates.",
        "policy": {
            "schema_version": 1,
            "preset": "gemini_codex_default",
            "division_matrix": {d: {"primary": p, "reviewer": r} for d, (p, r) in DEFAULTS.items()},
            "mutual_review": {
                "require_receipt_hash": True,
                "cross_audit_enabled": True,
                "rework_stop_limit": 3,
                "advisor_brief_max_kb": 3,
            },
            "thresholds": {
                "hub_thin_threshold_pct": 30,
                "executor_recovery_threshold_pct": 20,
                "advisor_breaker_threshold_pct": 30,
                "advisor_5h_gate_limit": 3,
            },
        },
    },
    "balanced_three_body": {
        "title_zh": "均衡分工 · 经典三轨",
        "title_en": "Balanced Three-Body",
        "desc_zh": "Gemini 统筹与验收，Codex 主力工程交付，Claude 把关审美与架构分叉。",
        "desc_en": "Gemini coordinates & verifies, Codex executes engineering, Claude guards visual & plan gates.",
        "policy": {
            "schema_version": 1,
            "preset": "balanced_three_body",
            "division_matrix": {
                "architecture_planning": {"primary": "hub", "reviewer": "advisor"},
                "visual_aesthetic_design": {"primary": "advisor", "reviewer": "hub"},
                "multi_file_engineering": {"primary": "executor", "reviewer": "hub"},
                "test_and_verification": {"primary": "executor", "reviewer": "hub"},
                "rework_arbitration": {"primary": "advisor", "reviewer": "hub"},
            },
            "mutual_review": {
                "require_receipt_hash": True,
                "cross_audit_enabled": True,
                "rework_stop_limit": 3,
                "advisor_brief_max_kb": 3,
            },
            "thresholds": {
                "hub_thin_threshold_pct": 30,
                "executor_recovery_threshold_pct": 20,
                "advisor_breaker_threshold_pct": 30,
                "advisor_5h_gate_limit": 3,
            },
        },
    },
    "engineering_sprint": {
        "title_zh": "工程冲刺 · 高并发执行",
        "title_en": "Engineering Sprint",
        "desc_zh": "Codex 承担密集多文件重构与测试矩阵，Gemini 自动化复验，仅在返工超限时请示 Claude。",
        "desc_en": "Codex owns heavy multi-file builds & test loops; Gemini verifies receipts; Claude arbitrates rework only.",
        "policy": {
            "schema_version": 1,
            "preset": "engineering_sprint",
            "division_matrix": {
                "architecture_planning": {"primary": "hub", "reviewer": "executor"},
                "visual_aesthetic_design": {"primary": "hub", "reviewer": "advisor"},
                "multi_file_engineering": {"primary": "executor", "reviewer": "hub"},
                "test_and_verification": {"primary": "executor", "reviewer": "hub"},
                "rework_arbitration": {"primary": "advisor", "reviewer": "executor"},
            },
            "mutual_review": {
                "require_receipt_hash": True,
                "cross_audit_enabled": True,
                "rework_stop_limit": 3,
                "advisor_brief_max_kb": 3,
            },
            "thresholds": {
                "hub_thin_threshold_pct": 30,
                "executor_recovery_threshold_pct": 15,
                "advisor_breaker_threshold_pct": 35,
                "advisor_5h_gate_limit": 2,
            },
        },
    },
    "creative_aesthetic_lead": {
        "title_zh": "审美优先 · 创意共创",
        "title_en": "Aesthetic & Creative Lead",
        "desc_zh": "高创意密度项目：Claude 主导视觉与体验方向，Gemini 联合评审与工程落地。",
        "desc_en": "Design-forward workflow: Claude leads visual & UX direction with Gemini co-review and implementation.",
        "policy": {
            "schema_version": 1,
            "preset": "creative_aesthetic_lead",
            "division_matrix": {
                "architecture_planning": {"primary": "advisor", "reviewer": "hub"},
                "visual_aesthetic_design": {"primary": "advisor", "reviewer": "hub"},
                "multi_file_engineering": {"primary": "hub", "reviewer": "executor"},
                "test_and_verification": {"primary": "executor", "reviewer": "hub"},
                "rework_arbitration": {"primary": "advisor", "reviewer": "hub"},
            },
            "mutual_review": {
                "require_receipt_hash": True,
                "cross_audit_enabled": True,
                "rework_stop_limit": 3,
                "advisor_brief_max_kb": 3,
            },
            "thresholds": {
                "hub_thin_threshold_pct": 25,
                "executor_recovery_threshold_pct": 20,
                "advisor_breaker_threshold_pct": 20,
                "advisor_5h_gate_limit": 5,
            },
        },
    },
    "quota_conservation": {
        "title_zh": "省额护航 · 稳态节能",
        "title_en": "Quota Conservation",
        "desc_zh": "Claude 定视觉方向并验收成品，Gemini 和 Codex 负责制作与测试。每次顾问调用需确认。",
        "desc_en": "Claude sets visual direction and reviews the final result. Gemini and Codex build and test. Confirm each advisor call.",
        "policy": {
            "schema_version": 1,
            "preset": "quota_conservation",
            "division_matrix": {
                "architecture_planning": {"primary": "hub", "reviewer": "executor"},
                "visual_aesthetic_design": {"primary": "hub", "reviewer": "advisor"},
                "multi_file_engineering": {"primary": "executor", "reviewer": "hub"},
                "test_and_verification": {"primary": "executor", "reviewer": "hub"},
                "rework_arbitration": {"primary": "hub", "reviewer": "executor"},
            },
            "mutual_review": {
                "require_receipt_hash": True,
                "cross_audit_enabled": True,
                "rework_stop_limit": 2,
                "advisor_brief_max_kb": 2,
            },
            "thresholds": {
                "hub_thin_threshold_pct": 40,
                "executor_recovery_threshold_pct": 30,
                "advisor_breaker_threshold_pct": 40,
                "advisor_5h_gate_limit": 2,
            },
        },
    },
}

_DOMAIN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "rework_arbitration",
        re.compile(r"\b(arbitrat\w*|dispute|deadlock|rework\s+limit|escalat\w*)\b|仲裁|分歧|返工熔断", re.I),
    ),
    (
        "visual_aesthetic_design",
        re.compile(
            r"\b(ui|ux|visual|aesthetic|design\s+system|layout|css|theme|palette|typography|animation|landing\s+page)\b"
            r"|视觉|审美|配色|排版|界面设计|动效|美学",
            re.I,
        ),
    ),
    (
        "test_and_verification",
        re.compile(
            r"\b(test\w*|verify|verification|audit|qa|unittest|pytest|e2e|smoke\s+check|receipt|regression)\b"
            r"|测试|验收|核验|校验|审计|回归",
            re.I,
        ),
    ),
    (
        "architecture_planning",
        re.compile(
            r"\b(architect\w*|plan\w*|roadmap|rfc|spec\b|design\s+doc|decompos\w*|breakdown|schema\s+design)\b"
            r"|架构|规划|方案|拆解|设计文档",
            re.I,
        ),
    ),
]


class GuardViolation(ValueError):
    """Raised when a multi-agent safety guardrail blocks an action."""

    def __init__(self, code: str, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.detail = detail or {}


def infer_domain(text: str) -> str:
    """Deterministically infer one of the 5 strategy domains from natural-language text."""
    sample = (text or "").strip()
    if not sample:
        return "multi_file_engineering"
    for domain, pattern in _DOMAIN_PATTERNS:
        if pattern.search(sample):
            return domain
    return "multi_file_engineering"


def normalize_role(value: Any, *, default: str = "hub", allow_unknown: bool = False) -> str:
    if value is None or value == "":
        return default
    raw = str(value).strip().lower()
    aliases = {
        "hub": "hub",
        "gemini": "hub",
        "antigravity": "hub",
        "agy": "hub",
        "executor": "executor",
        "codex": "executor",
        "openai": "executor",
        "advisor": "advisor",
        "claude": "advisor",
        "opus": "advisor",
    }
    if raw in aliases:
        return aliases[raw]
    if allow_unknown and raw == "unknown":
        return "unknown"
    raise ValueError(f"invalid role '{value}'; expected one of hub/gemini, executor/codex, advisor/claude")


def resolve_workspace(workspace: str | Path | None, default_workspace: Path) -> tuple[Path, str]:
    """Validate and normalize a workspace directory and compute its isolation hash."""
    if workspace is None or str(workspace).strip() == "":
        path = default_workspace.resolve()
    else:
        raw = str(workspace)
        if "\x00" in raw:
            raise ValueError("invalid workspace path")
        path = Path(raw).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        raise ValueError(f"workspace directory does not exist: {path}")
    workspace_id = hashlib.sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
    return path, workspace_id


def _parse_nonneg_int(raw: Any, default: int) -> int:
    try:
        if isinstance(raw, bool):
            return default
        val = int(raw)
        return max(0, val)
    except (TypeError, ValueError):
        return default


def parse_lineage(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    if isinstance(raw, str):
        parts = re.split(r"[,>]+", raw.replace("->", ","))
        return [p.strip() for p in parts if p.strip()]
    return []


def _lineage_roles(lineage: list[str]) -> list[str]:
    roles: list[str] = []
    for hop in lineage:
        role_part = hop.split(":", 1)[0].strip().lower()
        if role_part in ROLE_IDS:
            roles.append(role_part)
    return roles


def _lineage_tasks(lineage: list[str]) -> set[str]:
    tasks: set[str] = set()
    for hop in lineage:
        parts = hop.split(":")
        for part in parts[1:]:
            if part.startswith("T-"):
                tasks.add(part)
    return tasks


def evaluate_recursion_guard(
    *,
    env: Mapping[str, str],
    caller_role: str,
    target_role: str,
    task_id: str | None = None,
    arg_depth: int | None = None,
    arg_lineage: Any = None,
    arg_parent_run_id: str | None = None,
    max_depth: int | None = None,
) -> dict[str, Any]:
    """Enforce anti-recursion depth limits and cycle detection across agent hops.

    Child processes cannot lower their effective depth or strip ancestor lineage supplied
    via `TRIBODY_MCP_*` environment variables.
    """
    env_depth = _parse_nonneg_int(env.get("TRIBODY_MCP_CALL_DEPTH"), 0)
    req_depth = _parse_nonneg_int(arg_depth, 0) if arg_depth is not None else 0
    effective_depth = max(env_depth, req_depth)

    env_max = _parse_nonneg_int(env.get("TRIBODY_MCP_MAX_DEPTH"), DEFAULT_MAX_CALL_DEPTH)
    effective_max = min(HARD_MAX_CALL_DEPTH, env_max if max_depth is None else min(env_max, max(1, int(max_depth))))

    lineage = parse_lineage(env.get("TRIBODY_MCP_LINEAGE"))
    for hop in parse_lineage(arg_lineage):
        if hop not in lineage:
            lineage.append(hop)

    parent_run_id = (env.get("TRIBODY_MCP_PARENT_RUN_ID") or arg_parent_run_id or "").strip() or None
    roles_seen = _lineage_roles(lineage)
    tasks_seen = _lineage_tasks(lineage)

    if effective_depth >= effective_max:
        raise GuardViolation(
            "recursion_depth_exceeded",
            f"Blocked nested dispatch: call depth {effective_depth} reached max_depth {effective_max}.",
            {"call_depth": effective_depth, "max_depth": effective_max, "lineage": lineage},
        )

    if effective_depth > 0 and caller_role == target_role:
        raise GuardViolation(
            "self_recursion_blocked",
            f"Blocked nested self-dispatch for role '{target_role}' at depth {effective_depth}.",
            {"call_depth": effective_depth, "caller_role": caller_role, "target_role": target_role, "lineage": lineage},
        )

    if target_role in roles_seen and (effective_depth > 0 or len(roles_seen) >= 2):
        raise GuardViolation(
            "recursion_cycle_detected",
            f"Blocked cyclic dispatch back to '{target_role}' already present in lineage {lineage}.",
            {"call_depth": effective_depth, "target_role": target_role, "lineage": lineage},
        )

    if task_id and task_id in tasks_seen:
        raise GuardViolation(
            "task_recursion_detected",
            f"Blocked recursive dispatch for task '{task_id}' already active in lineage {lineage}.",
            {"call_depth": effective_depth, "task_id": task_id, "lineage": lineage},
        )

    next_hop = f"{caller_role}->{target_role}"
    next_lineage = list(lineage)
    if not next_lineage:
        next_lineage.append(f"{caller_role}:{task_id or 'root'}")
    next_lineage.append(f"{target_role}:{task_id or 'pending'}")

    return {
        "call_depth": effective_depth,
        "next_depth": effective_depth + 1,
        "max_depth": effective_max,
        "caller_role": caller_role,
        "target_role": target_role,
        "parent_run_id": parent_run_id,
        "lineage": lineage,
        "next_lineage": next_lineage,
        "hop": next_hop,
    }


def build_child_guard_env(
    base_env: Mapping[str, str],
    *,
    guard_state: dict[str, Any],
    run_id: str,
    target_role: str,
    task_id: str,
) -> dict[str, str]:
    """Build subprocess environment carrying immutable recursion-guard lineage into child workers."""
    child = dict(base_env)
    child["PYTHONUTF8"] = "1"
    child["TRIBODY_MCP_CALL_DEPTH"] = str(int(guard_state["next_depth"]))
    child["TRIBODY_MCP_MAX_DEPTH"] = str(int(guard_state["max_depth"]))
    child["TRIBODY_MCP_CALLER_ROLE"] = target_role
    child["TRIBODY_MCP_PARENT_RUN_ID"] = run_id
    lineage = list(guard_state.get("lineage") or [])
    if not lineage:
        lineage.append(f"{guard_state['caller_role']}:{task_id}")
    lineage.append(f"{target_role}:{task_id}:{run_id}")
    child["TRIBODY_MCP_LINEAGE"] = ",".join(lineage)
    return child


def _default_worker_runner(
    argv: list[str],
    workspace: Path,
    job: dict[str, Any],
    child_env: dict[str, str],
) -> str:
    """Safe zero-shell local CLI worker runner matching `tribody.worker.execute` + guard env."""
    from .worker import execute
    return execute(argv, workspace, job, env=child_env)


def _safe_check(cmd):
    return isinstance(cmd, str) and bool(re.fullmatch(
        r"(?:(?:python3?|py -3) (?:-m unittest(?: discover)?(?: -s tests)?(?: -v)?|scripts/verify(?:_[a-zA-Z0-9_]+)?\.py)|pytest(?: -q)?)", cmd))


def _binding(args, workspace_id, coordinator):
    return dict(workspace_id=workspace_id, coordinator=coordinator,
                execute=args.get("execute_worker") is True, model=args.get("cli_model"),
                intent=str(args.get("intent") or "").strip(),
                non_goals=_clean_str_list(args.get("non_goals"), field_name="non_goals"),
                acceptance=_clean_str_list(args.get("acceptance_criteria"), field_name="acceptance_criteria"))


def _parse_iso_ts(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def _clean_str_list(value: Any, *, field_name: str, max_items: int = 20, max_len: int = 512) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list of strings")
    cleaned: list[str] = []
    for item in value[:max_items]:
        if not isinstance(item, str) or "\x00" in item:
            raise ValueError(f"{field_name} entries must be valid strings")
        text = item.strip()
        if text:
            if len(text.encode("utf-8")) > max_len:
                raise ValueError(f"{field_name} entry exceeds {max_len} bytes")
            cleaned.append(text)
    return cleaned


class TriBodyMCPServer:
    """Core MCP JSON-RPC 2.0 protocol & tool dispatcher for 3BP."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        default_workspace: Path | None = None,
        env: Mapping[str, str] | None = None,
        worker_runner: Callable[[list[str], Path, dict[str, Any], dict[str, str]], str] | None = None,
        command_builder: Callable[[str, bool, str | None], list[str]] | None = None,
        dedup_window_seconds: int = DEFAULT_DEDUP_WINDOW_SECONDS,
    ) -> None:
        self.data_dir = resolve_data_dir(data_dir)
        self.default_workspace = (default_workspace or Path.cwd()).resolve()
        self.env: dict[str, str] = dict(os.environ if env is None else env)
        self.store = TriBodyStore(self.data_dir)
        self.monitor = AntigravityMonitor(self.data_dir)
        self.scheduler = Scheduler(self.store, self.monitor)
        self.worker_runner = worker_runner or _default_worker_runner
        self.command_builder = command_builder or worker_command
        self.dedup_window_seconds = max(0, int(dedup_window_seconds))
        self.protocol_version = DEFAULT_PROTOCOL_VERSION
        self.initialized = False
        self.client_info: dict[str, Any] = {}

    @property
    def default_caller_role(self) -> str:
        raw = self.env.get("TRIBODY_MCP_CALLER_ROLE", "")
        if not raw:
            return "hub"
        try:
            return normalize_role(raw, default="hub")
        except ValueError:
            return "hub"

    def _guard_summary(self) -> dict[str, Any]:
        env_depth = _parse_nonneg_int(self.env.get("TRIBODY_MCP_CALL_DEPTH"), 0)
        env_max = min(HARD_MAX_CALL_DEPTH, _parse_nonneg_int(self.env.get("TRIBODY_MCP_MAX_DEPTH"), DEFAULT_MAX_CALL_DEPTH))
        return {
            "caller_role": self.default_caller_role,
            "call_depth": env_depth,
            "max_depth": env_max,
            "lineage": parse_lineage(self.env.get("TRIBODY_MCP_LINEAGE")),
            "parent_run_id": (self.env.get("TRIBODY_MCP_PARENT_RUN_ID") or "").strip() or None,
            "dedup_window_seconds": self.dedup_window_seconds,
        }

    # ------------------------------------------------------------------
    # Tool & Resource Definitions
    # ------------------------------------------------------------------

    def tool_definitions(self) -> list[dict[str, Any]]:
        domains = list(DEFAULTS.keys())
        presets = list(STRATEGY_PRESETS.keys())
        roles = ["hub", "executor", "advisor", "gemini", "codex", "claude"]
        return [
            {
                "name": "3bp_get_status",
                "title": "Get 3BP Quotas, Activity & Availability",
                "description": (
                    "Query live/cached quotas, busy/idle activity states, role availability (ready/low/blocked/unknown), "
                    "dynamic routing recommendation, advisor 5h gate budget, active sessions, and recursion-guard state. "
                    "Codex quota is strictly isolated and never inferred from Antigravity's shared Claude/GPT pool."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "project": {"type": "string", "description": "Optional project name to check strategy/must-consult rules."},
                        "priority": {"type": "string", "enum": ["normal", "critical"], "default": "normal"},
                        "include_probe": {"type": "boolean", "default": False, "description": "Include read-only local CLI availability probe."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "3bp_create_task",
                "title": "Create or Decompose a Natural-Language Task",
                "description": (
                    "Create a structured single-axis task or decompose a natural-language goal into structured subtasks "
                    "with explicit intent, non-goals, acceptance criteria, workspace isolation binding, and recommended routing."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["goal"],
                    "properties": {
                        "goal": {"type": "string", "description": "Natural-language task goal or title."},
                        "intent": {"type": "string", "description": "Explicit goal intent and scope boundary."},
                        "non_goals": {"type": "array", "items": {"type": "string"}, "description": "Explicit out-of-scope boundaries."},
                        "acceptance_criteria": {"type": "array", "items": {"type": "string"}, "description": "Concrete verification/acceptance checks."},
                        "domain": {"type": "string", "enum": domains, "description": "Optional work domain; auto-inferred from goal if omitted."},
                        "project": {"type": "string", "default": "default"},
                        "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"], "default": "normal"},
                        "size": {"type": "string", "enum": ["small", "medium", "large"], "default": "medium"},
                        "workspace": {"type": "string", "description": "Target project workspace path (defaults to server CWD)."},
                        "coordinator_role": {"type": "string", "enum": roles, "description": "Calling coordinator role (hub/gemini or executor/codex)."},
                        "idempotency_key": {"type": "string", "description": "Optional deduplication key so retries return the existing task."},
                        "auto_decompose": {"type": "boolean", "default": False, "description": "Auto-generate structured planning/build/verify subtasks."},
                        "subtasks": {
                            "type": "array",
                            "description": "Explicit subtasks to create under the parent goal.",
                            "items": {
                                "type": "object",
                                "required": ["title"],
                                "properties": {
                                    "title": {"type": "string"},
                                    "domain": {"type": "string", "enum": domains},
                                    "intent": {"type": "string"},
                                    "non_goals": {"type": "array", "items": {"type": "string"}},
                                    "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                                    "size": {"type": "string", "enum": ["small", "medium", "large"]},
                                },
                            },
                        },
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
            {
                "name": "3bp_get_strategy",
                "title": "Inspect Active Division Strategy & Presets",
                "description": (
                    "Inspect the active versioned role/domain division strategy, revision digest, mutual-review rules, "
                    "quota thresholds, executor profile, and available built-in presets."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "project": {"type": "string", "default": "default", "description": "Project name to inspect project-specific matrix overrides."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "3bp_update_strategy",
                "title": "Switch Preset or Customize Division Strategy",
                "description": (
                    "Switch to a named division preset (gemini_codex_default, balanced_three_body, engineering_sprint, "
                    "creative_aesthetic_lead, quota_conservation) and/or customize domain assignments, mutual-review limits, "
                    "quota thresholds, or executor profile. Enforces schema validation and independent reviewer rules."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "project": {"type": "string", "default": "default"},
                        "preset": {"type": "string", "enum": presets, "description": "Optional preset to apply as base."},
                        "division_matrix": {
                            "type": "object",
                            "description": "Partial or full domain -> {primary, reviewer} overrides.",
                        },
                        "mutual_review": {
                            "type": "object",
                            "properties": {
                                "require_receipt_hash": {"type": "boolean"},
                                "cross_audit_enabled": {"type": "boolean"},
                                "rework_stop_limit": {"type": "integer", "minimum": 1, "maximum": 5},
                                "advisor_brief_max_kb": {"type": "integer", "minimum": 1, "maximum": 3},
                            },
                            "additionalProperties": False,
                        },
                        "thresholds": {
                            "type": "object",
                            "properties": {
                                "hub_thin_threshold_pct": {"type": "number", "minimum": 0, "maximum": 100},
                                "executor_recovery_threshold_pct": {"type": "number", "minimum": 0, "maximum": 100},
                                "advisor_breaker_threshold_pct": {"type": "number", "minimum": 0, "maximum": 100},
                                "advisor_5h_gate_limit": {"type": "integer", "minimum": 0, "maximum": 8},
                            },
                            "additionalProperties": False,
                        },
                        "executor_profile": {"type": "string", "enum": list(EXECUTOR_PROFILES.keys())},
                        "revision": {"type": "string", "description": "Optional strategy revision hash for optimistic concurrency."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
            {
                "name": "3bp_route_task",
                "title": "Recommend Intelligent Multi-Agent Route",
                "description": (
                    "Compute a read-only routing recommendation using the active strategy, live quotas, busy/idle states, "
                    "and priority. Supports bidirectional coordination (Gemini or Codex as caller) and returns a bound route_id "
                    "ready for 3bp_dispatch_task."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["title"],
                    "properties": {
                        "title": {"type": "string", "description": "Task title or natural-language goal."},
                        "domain": {"type": "string", "enum": domains, "description": "Work domain; inferred from title if omitted."},
                        "project": {"type": "string", "default": "default"},
                        "size": {"type": "string", "enum": ["small", "medium", "large"], "default": "medium"},
                        "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"], "default": "normal"},
                        "coordinator_role": {"type": "string", "enum": roles, "description": "Role currently coordinating the user request."},
                        "workspace": {"type": "string", "description": "Optional target project workspace path."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "3bp_dispatch_task",
                "title": "Preview or Confirm Bidirectional Task Dispatch",
                "description": (
                    "Bidirectionally dispatch a task via the 3BP scheduler. Defaults to confirm=false (safe dry-run preview "
                    "returning route_id and worker command preview with ZERO side effects). Passing confirm=true requires "
                    "matching route_id and unique idempotency_key, and enforces anti-recursion, anti-duplicate, workspace "
                    "isolation, and quota/advisor-gate safeguards."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["title"],
                    "properties": {
                        "title": {"type": "string"},
                        "domain": {"type": "string", "enum": domains},
                        "project": {"type": "string", "default": "default"},
                        "size": {"type": "string", "enum": ["small", "medium", "large"], "default": "medium"},
                        "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"], "default": "normal"},
                        "workspace": {"type": "string", "description": "Target project workspace path (isolated by workspace_id hash)."},
                        "coordinator_role": {"type": "string", "enum": roles, "description": "Coordinator role initiating the dispatch."},
                        "confirm": {"type": "boolean", "default": False, "description": "Must be true to enqueue/execute; false returns preview only."},
                        "route_id": {"type": "string", "description": "Required when confirm=true; must match preview route_id."},
                        "idempotency_key": {"type": "string", "description": "Required when confirm=true; prevents duplicate task spawns on retries."},
                        "execute_worker": {"type": "boolean", "default": False, "description": "If true with confirm=true, claim and execute the local worker with recursion-guard env vars."},
                        "cli_model": {"type": "string", "description": "Optional explicit CLI model ID (required when executing Gemini hub worker)."},
                        "intent": {"type": "string"},
                        "non_goals": {"type": "array", "items": {"type": "string"}},
                        "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                        "call_depth": {"type": "integer", "minimum": 0, "description": "Optional caller-reported recursion depth (never lowers env depth)."},
                        "lineage": {"type": "array", "items": {"type": "string"}, "description": "Optional hop lineage for anti-recursion cycle checks."},
                        "parent_run_id": {"type": "string"},
                        "allow_duplicate": {"type": "boolean", "default": False, "description": "Override active-window duplicate check for intentionally repeated tasks."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
            {
                "name": "3bp_request_review",
                "title": "Request Cross-Model Handoff & Mutual Review",
                "description": (
                    "Submit a task for independent cross-model review (author_role != reviewer_role). Enforces brief size "
                    "limits (<=3KB for advisor), SHA-256 receipt snapshot hashing (auto-computed if compute_snapshot=true), "
                    "anti-recursion lineage checks, and explicit confirm_advisor + 5h gate budget checks for Claude advisor."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["task_id", "author_role", "reviewer_role", "brief"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "author_role": {"type": "string", "enum": roles},
                        "reviewer_role": {"type": "string", "enum": roles},
                        "brief": {"type": "string", "description": "Concise review brief (<=3KB)."},
                        "receipt_hash": {"type": "string", "description": "Deterministic sha256:<64-hex> workspace snapshot hash."},
                        "workspace": {"type": "string", "description": "Workspace path for snapshot calculation/isolation."},
                        "compute_snapshot": {"type": "boolean", "default": False, "description": "Compute receipt_hash from workspace if omitted."},
                        "confirm_advisor": {"type": "boolean", "default": False, "description": "Explicit confirmation required before reserving a Claude advisor gate."},
                        "call_depth": {"type": "integer", "minimum": 0},
                        "lineage": {"type": "array", "items": {"type": "string"}},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
            {
                "name": "3bp_submit_review_verdict",
                "title": "Submit Cross-Model Review Verdict",
                "description": (
                    "Record an independent reviewer verdict (approved, changes_requested, or escalate_advisor). "
                    "Automatically enforces the rework_stop_limit circuit breaker, transitions to arbitration on limit hit, "
                    "and optionally checks workspace snapshot integrity against the submitted receipt_hash."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["task_id", "verdict", "feedback"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "review_id": {"type": "string", "description": "Pending review_id (auto-selects latest pending review if omitted)."},
                        "reviewer_role": {"type": "string", "enum": roles},
                        "verdict": {"type": "string", "enum": ["approved", "changes_requested", "escalate_advisor"]},
                        "feedback": {"type": "string", "description": "Concrete review evidence and feedback (<=3072 bytes)."},
                        "receipt_hash": {"type": "string", "description": "Required when confirming a non-cross-audited task."},
                        "workspace": {"type": "string", "description": "Optional workspace path to verify snapshot hash matches submitted receipt_hash."},
                        "receipt_path": {"type": "string", "description": "Optional receipt JSON path to verify deterministically via verify_receipt."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
            {
                "name": "3bp_verify_receipt",
                "title": "Create or Verify Deterministic Workspace Receipt",
                "description": (
                    "Compute a deterministic SHA-256 workspace snapshot hash, generate a receipt JSON artifact, or run "
                    "allowlisted verification commands and verify workspace immutability (hash_matches_before & clean_tree_after)."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {"type": "string", "enum": ["snapshot", "create", "verify"]},
                        "workspace": {"type": "string", "description": "Workspace directory (for snapshot/create)."},
                        "task_id": {"type": "string", "description": "Task ID associated with the receipt."},
                        "commands": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Allowlisted verification commands (e.g. 'python3 -m unittest ...').",
                        },
                        "summary": {"type": "string", "default": ""},
                        "receipt_path": {"type": "string", "description": "Receipt JSON path (required for action=verify; optional output for create)."},
                        "attach_to_task": {"type": "boolean", "default": False, "description": "Update task receipt_verified flag with deterministic PASS/FAIL result."},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "3bp_list_tasks",
                "title": "List 3BP Tasks, Runs & Pending Decisions",
                "description": (
                    "List tracked tasks with optional filters by status, owner, project, or workflow state, "
                    "returning compact progress, rework counts, receipt verification status, and pending decisions."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string"},
                        "owner": {"type": "string", "enum": roles},
                        "project": {"type": "string"},
                        "workflow_state": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "3bp_get_task",
                "title": "Inspect Task Progress, Reviews & Receipts",
                "description": (
                    "Inspect full telemetry for a single task_id: workflow state machine, review history, linked sessions, "
                    "dispatches, pending/resolved decisions, and any receipt artifacts in data/runs/."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["task_id"],
                    "properties": {
                        "task_id": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            },
            {
                "name": "3bp_control_task",
                "title": "Pause, Resume, Cancel, or Request Bounded Rework",
                "description": (
                    "Control task lifecycle safely: pause, resume, cancel (requires confirm=true for active running tasks), "
                    "or trigger bounded rework strictly enforcing the strategy's rework_stop_limit circuit breaker."
                ),
                "inputSchema": {
                    "type": "object",
                    "required": ["task_id", "action"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "action": {"type": "string", "enum": ["pause", "resume", "cancel", "rework"]},
                        "reason": {"type": "string", "description": "Reason or rework feedback (required for rework)."},
                        "confirm": {"type": "boolean", "default": False, "description": "Required when canceling an active running/auditing task."},
                        "coordinator_role": {"type": "string", "enum": roles},
                    },
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
            },
        ]

    def resource_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "uri": "mcp://3bp/state",
                "name": "3BP State Overview",
                "description": "Compact snapshot of 3BP quotas, availability, routing recommendation, active tasks, decisions, and safety guards.",
                "mimeType": "application/json",
            },
            {
                "uri": "mcp://3bp/strategy",
                "name": "3BP Division Strategy",
                "description": "Active role/domain division strategy, revision hash, thresholds, and named presets.",
                "mimeType": "application/json",
            },
            {
                "uri": "mcp://3bp/quotas",
                "name": "3BP Quotas & Activity",
                "description": "Live/cached quotas, busy/idle activity states, advisor 5h gate budget, and Codex isolation metadata.",
                "mimeType": "application/json",
            },
            {
                "uri": "mcp://3bp/tasks",
                "name": "3BP Task Queue",
                "description": "Current task list with workflow states, rework counts, and receipt verification summaries.",
                "mimeType": "application/json",
            },
        ]

    # ------------------------------------------------------------------
    # Tool Handlers
    # ------------------------------------------------------------------

    def _find_task(self, task_id: str) -> dict[str, Any]:
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("task_id is required")
        tid = task_id.strip()
        for task in self.store.get_tasks():
            if task.get("task_id") == tid:
                return task
        raise ValueError(f"unknown task_id: {tid}")

    def _tool_get_status(self, args: dict[str, Any]) -> dict[str, Any]:
        config = self.store.get_config()
        project = args.get("project")
        priority = args.get("priority", "normal")
        if priority not in ("normal", "critical"):
            raise ValueError("priority must be 'normal' or 'critical'")

        quotas, agy = self.store.quota_snapshot(config)
        auto_sessions = self.monitor.sessions(agy) if agy.get("enabled") else []
        avail = availability(self.store, config, self.monitor)
        gates = self.store.get_gates(limit=200)
        routing_info = evaluate_routing(quotas, gates, config, priority=priority, project=project)
        gate_budget = evaluate_gate_budget(quotas, gates, config)
        tasks = self.store.get_tasks()
        decisions = [d for d in self.store.get_decisions() if d.get("status") == "pending"]
        sessions = self.store.get_sessions() + auto_sessions

        payload: dict[str, Any] = {
            "ok": True,
            "server_time": utc_now(),
            "data_dir": str(self.data_dir),
            "default_workspace": str(self.default_workspace),
            "roles": {
                r: {
                    "name": config["roles"][r].get("name"),
                    "provider": config["roles"][r].get("provider"),
                    "model": config["roles"][r].get("model"),
                }
                for r in ROLE_IDS
            },
            "quotas": quotas,
            "availability": avail,
            "antigravity": agy,
            "codex_quota_isolation": {
                "isolated": True,
                "executor_source": quotas["executor"].get("source"),
                "inferred_from_antigravity_pool": False,
            },
            "routing": routing_info,
            "advisor_gate_budget": gate_budget,
            "active_sessions": [s for s in sessions if s.get("status") == "running"],
            "task_counts": {
                "total": len(tasks),
                "active": sum(1 for t in tasks if t.get("status") not in ("done", "canceled")),
                "review": sum(1 for t in tasks if t.get("status") == "review"),
                "blocked": sum(1 for t in tasks if t.get("status") == "blocked"),
                "done": sum(1 for t in tasks if t.get("status") == "done"),
            },
            "pending_decisions": len(decisions),
            "guards": self._guard_summary(),
        }
        if args.get("include_probe") is True:
            payload["probe"] = probe_environment()
        return payload

    def _tool_create_task(self, args: dict[str, Any]) -> dict[str, Any]:
        goal = str(args.get("goal") or "").strip()
        if not goal or "\x00" in goal:
            raise ValueError("goal is required")
        if len(goal.encode("utf-8")) > 4096:
            raise ValueError("goal exceeds 4096 bytes")

        project = str(args.get("project") or "default").strip() or "default"
        priority = str(args.get("priority") or "normal")
        size = str(args.get("size") or "medium")
        domain = args.get("domain") or infer_domain(goal)
        if domain not in DEFAULTS:
            raise ValueError(f"invalid domain: {domain}")
        if priority not in ("low", "normal", "high", "critical"):
            raise ValueError(f"invalid priority: {priority}")
        if size not in ("small", "medium", "large"):
            raise ValueError(f"invalid size: {size}")

        coordinator = normalize_role(args.get("coordinator_role"), default=self.default_caller_role)
        workspace_path, workspace_id = resolve_workspace(args.get("workspace"), self.default_workspace)
        intent = str(args.get("intent") or goal).strip()
        non_goals = _clean_str_list(args.get("non_goals"), field_name="non_goals")
        acceptance = _clean_str_list(args.get("acceptance_criteria"), field_name="acceptance_criteria")
        idem_key = str(args.get("idempotency_key") or "").strip() or None

        with self.store.writer():
            if idem_key:
                for existing in self.store.get_tasks():
                    meta = existing.get("workflow") or {}
                    if idem_key in (meta.get("idempotency_key"), meta.get("request_id")):
                        if (meta.get("workspace_id") != workspace_id or existing["title"] != goal
                                or existing["project"] != project or meta.get("request_id")):
                            raise Conflict("request_id_reused")
                        return {
                            "ok": True,
                            "duplicate": True,
                            "task": existing,
                            "subtasks": [
                                t for t in self.store.get_tasks()
                                if (t.get("workflow") or {}).get("parent_task_id") == existing["task_id"]
                            ],
                        }

            plan = strategy_route(
                self.store,
                {"domain": domain, "title": goal, "project": project, "size": size, "priority": priority},
                self.monitor,
            )
            policy = effective(self.store.get_config(), project)
            workflow = dict(
                plan,
                state="queued",
                coordinator_role=coordinator,
                workspace_id=workspace_id,
                workspace_name=workspace_path.name,
                idempotency_key=idem_key,
                intent=intent,
                non_goals=non_goals,
                acceptance_criteria=acceptance,
                rules=policy["mutual_review"],
                reviews=[],
            )
            notes_parts = [f"Intent: {intent}"]
            if non_goals:
                notes_parts.append("Non-goals: " + "; ".join(non_goals))
            if acceptance:
                notes_parts.append("Acceptance: " + "; ".join(acceptance))

            prepared = []
            created_subtasks: list[dict[str, Any]] = []
            raw_subtasks = args.get("subtasks")
            if raw_subtasks is None and args.get("auto_decompose") is True:
                if domain == "visual_aesthetic_design":
                    if plan["reviewer"] == "advisor":
                        workflow["visual_stage"] = "final_acceptance"
                        workflow["acceptance_criteria"] = [
                            *acceptance, "Claude compares final renders with the approved visual direction after testing."
                        ]
                    raw_subtasks = [
                        {
                            "title": f"[Design] {goal}",
                            "domain": "visual_aesthetic_design",
                            "intent": (f"Summarize constraints for Claude to define visual direction and acceptance criteria: {intent}"
                                       if plan["reviewer"] == "advisor" else f"Define visual direction & layout spec for: {intent}"),
                            "non_goals": non_goals or ["Avoid unrelated backend rewrites"],
                            "acceptance_criteria": ["Visual hierarchy & design contract confirmed"],
                            "size": "small",
                        },
                        {
                            "title": f"[Build] {goal}",
                            "domain": "multi_file_engineering",
                            "intent": f"Implement scoped code changes for: {intent}",
                            "non_goals": non_goals,
                            "acceptance_criteria": acceptance or ["Scoped changes implemented cleanly"],
                            "size": size,
                        },
                        {
                            "title": f"[Verify] {goal}",
                            "domain": "test_and_verification",
                            "intent": f"Verify tests and deterministic receipt for: {intent}",
                            "non_goals": ["No new feature scope during verification"],
                            "acceptance_criteria": acceptance or ["Unit tests pass and SHA-256 receipt verified"],
                            "size": "small",
                        },
                    ]
                else:
                    raw_subtasks = [
                        {
                            "title": f"[Plan] {goal}",
                            "domain": "architecture_planning",
                            "intent": f"Lock architecture, boundaries, and interfaces for: {intent}",
                            "non_goals": non_goals,
                            "acceptance_criteria": ["Interfaces, file ownership, and non-goals locked"],
                            "size": "small",
                        },
                        {
                            "title": f"[Build] {goal}",
                            "domain": "multi_file_engineering",
                            "intent": f"Implement core changes for: {intent}",
                            "non_goals": non_goals,
                            "acceptance_criteria": acceptance or ["Implementation matches spec with clean diff"],
                            "size": size,
                        },
                        {
                            "title": f"[Verify] {goal}",
                            "domain": "test_and_verification",
                            "intent": f"Run deterministic checks and independent review for: {intent}",
                            "non_goals": ["No unrequested refactoring"],
                            "acceptance_criteria": acceptance or ["All automated checks pass with verified receipt"],
                            "size": "small",
                        },
                    ]

            if raw_subtasks is not None:
                if not isinstance(raw_subtasks, list) or len(raw_subtasks) > 12:
                    raise ValueError("subtasks must be a list of at most 12 items")
                for idx, item in enumerate(raw_subtasks, 1):
                    if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                        raise ValueError(f"subtask #{idx} requires a non-empty title")
                    st_title = str(item["title"]).strip()
                    st_domain = item.get("domain") or infer_domain(st_title)
                    if st_domain not in DEFAULTS:
                        raise ValueError(f"invalid subtask domain: {st_domain}")
                    st_size = item.get("size") or "small"
                    st_intent = str(item.get("intent") or st_title).strip()
                    st_ng = _clean_str_list(item.get("non_goals"), field_name="subtask.non_goals") or non_goals
                    st_ac = _clean_str_list(item.get("acceptance_criteria"), field_name="subtask.acceptance_criteria") or acceptance
                    st_plan = strategy_route(
                        self.store,
                        {"domain": st_domain, "title": st_title, "project": project, "size": st_size, "priority": priority},
                        self.monitor,
                    )
                    st_flow = dict(
                        st_plan,
                        state="queued",
                        subtask_index=idx,
                        coordinator_role=coordinator,
                        workspace_id=workspace_id,
                        workspace_name=workspace_path.name,
                        intent=st_intent,
                        non_goals=st_ng,
                        acceptance_criteria=st_ac,
                        rules=policy["mutual_review"],
                        reviews=[],
                    )
                    prepared.append((st_title, st_plan, st_intent, st_flow))

            parent = self.store.create_task(
                title=goal,
                owner=plan["primary"],
                project=project,
                notes="\n".join(notes_parts),
                track=plan["track"],
                status="queued",
                stage="plan" if (args.get("subtasks") or args.get("auto_decompose")) else "intake",
                progress=0,
                workflow=workflow,
            )

            for st_title, st_plan, st_intent, st_flow in prepared:
                st_flow["parent_task_id"] = parent["task_id"]
                sub_task = self.store.create_task(
                    title=st_title,
                    owner=st_plan["primary"],
                    project=project,
                    notes=f"Parent: {parent['task_id']} | Intent: {st_intent}",
                    track=st_plan["track"],
                    status="queued",
                    stage="intake",
                    progress=0,
                    workflow=st_flow,
                )
                created_subtasks.append(sub_task)

        return {
            "ok": True,
            "duplicate": False,
            "coordinator_role": coordinator,
            "workspace": str(workspace_path),
            "workspace_id": workspace_id,
            "task": parent,
            "route": plan,
            "subtasks": created_subtasks,
        }

    def _tool_get_strategy(self, args: dict[str, Any]) -> dict[str, Any]:
        project = str(args.get("project") or "default").strip() or "default"
        config = self.store.get_config()
        policy = effective(config, project)
        return {
            "ok": True,
            "project": project,
            "strategy": policy,
            "revision": digest(policy),
            "executor_profile": config.get("routing", {}).get("executor_profile", "astra63"),
            "available_executor_profiles": list(EXECUTOR_PROFILES.keys()),
            "roles": {r: config["roles"][r]["model"] for r in ROLE_IDS},
            "presets": {
                key: {
                    "title_zh": val["title_zh"],
                    "title_en": val["title_en"],
                    "desc_zh": val["desc_zh"],
                    "desc_en": val["desc_en"],
                    "division_matrix": val["policy"]["division_matrix"],
                    "thresholds": val["policy"]["thresholds"],
                }
                for key, val in STRATEGY_PRESETS.items()
            },
        }

    def _tool_update_strategy(self, args: dict[str, Any]) -> dict[str, Any]:
        project = str(args.get("project") or "default").strip() or "default"
        config = load_config(self.data_dir, strict=True)
        current = effective(config, project)
        candidate = copy.deepcopy(current)

        preset_name = args.get("preset")
        if preset_name is not None:
            if preset_name not in STRATEGY_PRESETS:
                raise ValueError(f"unknown preset '{preset_name}'; expected one of {list(STRATEGY_PRESETS)}")
            preset_policy = copy.deepcopy(STRATEGY_PRESETS[preset_name]["policy"])
            if project == "default":
                candidate = preset_policy
            else:
                # Project-scoped overrides only modify division_matrix (limits/review rules are global).
                candidate["division_matrix"] = preset_policy["division_matrix"]

        matrix_patch = args.get("division_matrix")
        if matrix_patch is not None:
            if not isinstance(matrix_patch, dict):
                raise ValueError("division_matrix must be an object")
            for domain, row in matrix_patch.items():
                if domain not in DEFAULTS:
                    raise ValueError(f"unknown domain: {domain}")
                if not isinstance(row, dict):
                    raise ValueError(f"division_matrix.{domain} must be an object")
                primary = normalize_role(row.get("primary"), default=candidate["division_matrix"][domain]["primary"])
                reviewer = normalize_role(row.get("reviewer"), default=candidate["division_matrix"][domain]["reviewer"])
                candidate["division_matrix"][domain] = {"primary": primary, "reviewer": reviewer}
            if preset_name is None:
                candidate["preset"] = "custom"

        mr_patch = args.get("mutual_review")
        if mr_patch is not None:
            if not isinstance(mr_patch, dict):
                raise ValueError("mutual_review must be an object")
            candidate["mutual_review"].update(mr_patch)

        th_patch = args.get("thresholds")
        if th_patch is not None:
            if not isinstance(th_patch, dict):
                raise ValueError("thresholds must be an object")
            candidate["thresholds"].update(th_patch)

        exec_profile = args.get("executor_profile")
        if exec_profile is not None:
            if not isinstance(exec_profile, str) or exec_profile not in EXECUTOR_PROFILES:
                raise ValueError(f"unknown executor_profile: {exec_profile}")

        payload: dict[str, Any] = dict(candidate, project=project)
        if args.get("revision") is not None:
            payload["revision"] = args["revision"]

        validate_strategy(candidate)
        saved = save_strategy(self.store, payload)

        if exec_profile is not None:
            update_config(
                self.data_dir,
                {
                    "routing": {"executor_profile": exec_profile},
                    "roles": {"executor": {"model": EXECUTOR_PROFILES[exec_profile]["model"]}},
                },
                strict=True,
            )
            saved["executor_profile"] = exec_profile

        return saved

    def _tool_route_task(self, args: dict[str, Any]) -> dict[str, Any]:
        title = str(args.get("title") or "").strip()
        if not title or "\x00" in title:
            raise ValueError("title is required")
        domain = args.get("domain") or infer_domain(title)
        project = str(args.get("project") or "default").strip() or "default"
        size = str(args.get("size") or "medium")
        priority = str(args.get("priority") or "normal")
        coordinator = normalize_role(args.get("coordinator_role"), default=self.default_caller_role)
        workspace_path, workspace_id = resolve_workspace(args.get("workspace"), self.default_workspace)

        plan = strategy_route(
            self.store,
            {"domain": domain, "title": title, "project": project, "size": size, "priority": priority},
            self.monitor,
        )
        plan["route_id"] = digest([plan["route_id"], _binding(args, workspace_id, coordinator)])
        should_delegate = plan["primary"] != coordinator
        return {
            **plan,
            "inferred_domain": args.get("domain") is None,
            "coordinator_role": coordinator,
            "handoff_direction": f"{coordinator}->{plan['primary']}",
            "should_delegate": should_delegate,
            "caller_can_execute_directly": (not should_delegate) and (not plan["blocked"]),
            "workspace": str(workspace_path),
            "workspace_id": workspace_id,
        }

    def _check_active_duplicate(
        self,
        *,
        title: str,
        project: str,
        domain: str,
        workspace_id: str,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        if self.dedup_window_seconds <= 0:
            return None
        tasks = self.store.get_tasks()
        # First check whether this idempotency_key already exists on any task so
        # idempotent retries are never masked by an earlier matching active task.
        if any((t.get("workflow") or {}).get("request_id") == idempotency_key for t in tasks):
            return None
        norm_title = re.sub(r"\s+", " ", title.strip().lower())
        now = dt.datetime.now(dt.timezone.utc)
        for task in tasks:
            flow = task.get("workflow") or {}
            if task.get("status") in ("done", "canceled") or flow.get("state") in ("approved", "canceled", "failed"):
                continue
            if (
                re.sub(r"\s+", " ", str(task.get("title", "")).strip().lower()) == norm_title
                and str(task.get("project", "default")) == project
                and flow.get("domain") == domain
                and flow.get("workspace_id") in (None, workspace_id)
            ):
                created = _parse_iso_ts(task.get("created_at"))
                if created is None or (now - created).total_seconds() <= self.dedup_window_seconds:
                    return task
        return None

    def _tool_dispatch_task(self, args: dict[str, Any]) -> dict[str, Any]:
        title = str(args.get("title") or "").strip()
        if not title or "\x00" in title:
            raise ValueError("title is required")
        domain = args.get("domain") or infer_domain(title)
        project = str(args.get("project") or "default").strip() or "default"
        size = str(args.get("size") or "medium")
        priority = str(args.get("priority") or "normal")
        confirm = args.get("confirm") is True
        execute_worker = args.get("execute_worker") is True
        coordinator = normalize_role(args.get("coordinator_role"), default=self.default_caller_role)
        workspace_path, workspace_id = resolve_workspace(args.get("workspace"), self.default_workspace)
        cli_model = args.get("cli_model")

        dispatch_body: dict[str, Any] = {
            "title": title,
            "domain": domain,
            "project": project,
            "size": size,
            "priority": priority,
            "confirm": False,
        }
        preview = self.scheduler.post("/api/scheduler/dispatch", dispatch_body)
        plan = preview["route"]
        target_role = plan["primary"]
        binding = _binding(args, workspace_id, coordinator)
        base_route_id = plan["route_id"]
        plan["route_id"] = digest([base_route_id, binding])
        request_signature = digest([dispatch_body, binding])

        # Evaluate anti-recursion guard (reports safety status on preview; blocks on confirm=True).
        guard_error: dict[str, Any] | None = None
        guard_state: dict[str, Any] | None = None
        try:
            if execute_worker and (target_role == coordinator or (
                    target_role == self.default_caller_role and self.env.get("TRIBODY_MCP_PARENT_RUN_ID"))):
                raise GuardViolation("self_recursion_blocked", "Worker cannot dispatch to itself.")
            guard_state = evaluate_recursion_guard(
                env=self.env,
                caller_role=coordinator,
                target_role=target_role,
                arg_depth=args.get("call_depth"),
                arg_lineage=args.get("lineage"),
                arg_parent_run_id=args.get("parent_run_id"),
            )
        except GuardViolation as exc:
            guard_error = {"code": exc.code, "message": str(exc), "detail": exc.detail}

        worker_preview: dict[str, Any] | None = None
        if execute_worker:
            if target_role in ("hub", "executor"):
                try:
                    argv = self.command_builder(target_role, False, cli_model)
                    worker_preview = {"ready": True, "role": target_role, "argv": argv, "workspace": str(workspace_path)}
                except ValueError as exc:
                    worker_preview = {"ready": False, "role": target_role, "error": str(exc), "workspace": str(workspace_path)}
            else:
                worker_preview = {
                    "ready": False,
                    "role": target_role,
                    "error": "Advisor (Claude) is never auto-executed by worker; requires manual confirmation/gate.",
                }

        if not confirm:
            return {
                "ok": True,
                "dry_run": True,
                "confirmation_required": True,
                "route": plan,
                "coordinator_role": coordinator,
                "handoff_direction": f"{coordinator}->{target_role}",
                "workspace": str(workspace_path),
                "workspace_id": workspace_id,
                "worker_preview": worker_preview,
                "safety_check": {
                    "allowed": guard_error is None and not plan["blocked"],
                    "guard_error": guard_error,
                    "blocked_by_route": plan["blocked"],
                },
                "next_step": {
                    "tool": "3bp_dispatch_task",
                    "required_args": {
                        "title": title,
                        "domain": domain,
                        "project": project,
                        "size": size,
                        "priority": priority,
                        "confirm": True,
                        "route_id": plan["route_id"],
                        "idempotency_key": "<unique-request-id>",
                        "workspace": str(workspace_path),
                    },
                },
            }

        # Confirmation gate checks
        if guard_error is not None:
            raise GuardViolation(guard_error["code"], guard_error["message"], guard_error["detail"])

        route_id = args.get("route_id")
        if not isinstance(route_id, str) or not route_id.strip():
            raise Conflict("preview_required: confirm=true requires route_id from preview")

        idem_key = str(args.get("idempotency_key") or args.get("request_id") or "").strip()
        if not idem_key:
            raise ValueError("confirm=true requires a non-empty idempotency_key")

        with self.store.writer():
            for old in self.store.get_tasks():
                old_flow = old.get("workflow") or {}
                if idem_key in (old_flow.get("request_id"), old_flow.get("idempotency_key")):
                    if old_flow.get("mcp_signature") != request_signature or old_flow.get("mcp_route") != route_id:
                        raise Conflict("request_id_reused")
                    return dict(ok=True, dry_run=False, duplicate=True, task=old,
                                coordinator_role=coordinator, workspace_id=workspace_id,
                                workspace=str(workspace_path), handoff_direction=f"{coordinator}->{old['owner']}")
            if args.get("allow_duplicate") is not True:
                dup = self._check_active_duplicate(
                    title=title,
                    project=project,
                    domain=domain,
                    workspace_id=workspace_id,
                    idempotency_key=idem_key,
                )
                if dup is not None:
                    raise GuardViolation(
                        "duplicate_active_dispatch",
                        f"Active task {dup['task_id']} already matches this title/domain/workspace within {self.dedup_window_seconds}s.",
                        {"existing_task_id": dup["task_id"], "status": dup.get("status")},
                    )

            if route_id != plan["route_id"]:
                raise Conflict("preview_required")
            if execute_worker and not worker_preview["ready"]:
                raise Conflict("worker_unavailable")
            dispatched = self.scheduler.post(
                "/api/scheduler/dispatch",
                {
                    "title": title,
                    "domain": domain,
                    "project": project,
                    "size": size,
                    "priority": priority,
                    "confirm": True,
                    "route_id": base_route_id,
                    "request_id": idem_key,
                },
            )
            task = dispatched["task"]
            is_duplicate = bool(dispatched.get("duplicate"))
            if not is_duplicate:
                flow = copy.deepcopy(task["workflow"])
                flow.update(
                    coordinator_role=coordinator,
                    workspace_id=workspace_id,
                    workspace_name=workspace_path.name,
                    idempotency_key=idem_key,
                    mcp_signature=request_signature, mcp_route=route_id,
                    guard_lineage=guard_state["next_lineage"] if guard_state else [],
                    guard_depth=guard_state["next_depth"] if guard_state else 1,
                )
                if args.get("intent"):
                    flow["intent"] = str(args["intent"]).strip()
                if args.get("non_goals") is not None:
                    flow["non_goals"] = _clean_str_list(args.get("non_goals"), field_name="non_goals")
                if args.get("acceptance_criteria") is not None:
                    flow["acceptance_criteria"] = _clean_str_list(
                        args.get("acceptance_criteria"), field_name="acceptance_criteria"
                    )
                task = self.store.update_task(task["task_id"], workflow=flow)
                if coordinator != ("executor" if task["owner"] == "hub" else "hub"):
                    self.store.record_dispatch(
                        coordinator,
                        task["owner"],
                        f"[MCP {coordinator}->{task['owner']}] {title[:72]}",
                        kind="dispatch",
                        status="queued",
                        task_id=task["task_id"],
                    )

        response: dict[str, Any] = {
            "ok": True,
            "dry_run": False,
            "duplicate": is_duplicate,
            "coordinator_role": coordinator,
            "handoff_direction": f"{coordinator}->{task['owner']}",
            "workspace": str(workspace_path),
            "workspace_id": workspace_id,
            "guard": guard_state,
            "task": task,
        }

        if execute_worker and not is_duplicate:
            if task["owner"] not in ("hub", "executor"):
                raise GuardViolation(
                    "advisor_auto_execution_blocked",
                    "Claude (advisor) is never auto-executed via MCP worker dispatch.",
                )
            claim_req = {
                "task_id": task["task_id"],
                "role": task["owner"],
                "cli_model": cli_model or "cli-default",
                "workspace_id": workspace_id,
            }
            claim_preview = self.scheduler.post("/api/scheduler/claim", claim_req)
            argv = self.command_builder(task["owner"], claim_preview["job"]["reviewing"], cli_model)
            claimed = self.scheduler.post("/api/scheduler/claim", {**claim_req, "ticket": claim_preview["ticket"]})
            run_id = claimed["run"]
            child_env = build_child_guard_env(
                self.env,
                guard_state=guard_state,
                run_id=run_id,
                target_role=task["owner"],
                task_id=task["task_id"],
            )
            try:
                output = self.worker_runner(argv, workspace_path, claimed["job"], child_env)
                brief = output.encode("utf-8")[:MAX_BRIEF_BYTES].decode("utf-8", errors="ignore").replace("\x00", "").strip()
                if not brief:
                    raise ValueError("worker returned empty summary")
                receipt_hash, _ = snapshot_hash(workspace_path)
                finished = self.scheduler.post(
                    "/api/scheduler/finish",
                    {
                        "task_id": task["task_id"],
                        "run": run_id,
                        "success": True,
                        "brief": brief,
                        "receipt_hash": receipt_hash,
                    },
                )
            except Exception:
                self.scheduler.post(
                    "/api/scheduler/finish",
                    {"task_id": task["task_id"], "run": run_id, "success": False},
                )
                raise
            response["worker_execution"] = {
                "executed": True,
                "run_id": run_id,
                "role": task["owner"],
                "receipt_hash": receipt_hash,
                "child_guard_depth": int(child_env["TRIBODY_MCP_CALL_DEPTH"]),
                "child_lineage": child_env["TRIBODY_MCP_LINEAGE"],
                "state": finished["task"]["workflow"]["state"],
            }
            response["task"] = finished["task"]

        return response

    def _tool_request_review(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = str(args.get("task_id") or "").strip()
        task = self._find_task(task_id)
        author_role = normalize_role(args.get("author_role"))
        reviewer_role = normalize_role(args.get("reviewer_role"))
        brief = str(args.get("brief") or "").strip()
        if not brief or "\x00" in brief:
            raise ValueError("brief is required")

        # Anti-recursion check on cross-model review handoff
        guard_state = evaluate_recursion_guard(
            env=self.env,
            caller_role=author_role,
            target_role=reviewer_role,
            task_id=task_id,
            arg_depth=args.get("call_depth"),
            arg_lineage=args.get("lineage"),
        )

        # Enforce explicit brief byte cap before calling scheduler
        config = self.store.get_config()
        rules = (task.get("workflow") or {}).get("rules") or effective(config, task.get("project", "default"))["mutual_review"]
        max_bytes = rules["advisor_brief_max_kb"] * 1024 if reviewer_role == "advisor" else MAX_BRIEF_BYTES
        if len(brief.encode("utf-8")) > max_bytes:
            raise GuardViolation(
                "brief_too_large",
                f"Review brief ({len(brief.encode('utf-8'))} bytes) exceeds limit of {max_bytes} bytes for {reviewer_role}.",
                {"max_bytes": max_bytes, "reviewer_role": reviewer_role},
            )

        receipt_hash = args.get("receipt_hash")
        workspace_info: dict[str, Any] = {}
        if args.get("workspace") is not None or args.get("compute_snapshot") is True or (task.get("workflow") or {}).get("workspace_id"):
            ws_path, ws_id = resolve_workspace(args.get("workspace"), self.default_workspace)
            flow_ws = (task.get("workflow") or {}).get("workspace_id")
            if flow_ws and flow_ws != ws_id:
                raise GuardViolation(
                    "workspace_isolation_mismatch",
                    "Provided workspace does not match the task's bound workspace_id.",
                    {"expected_workspace_id": flow_ws, "observed_workspace_id": ws_id},
                )
            workspace_info = {"workspace": str(ws_path), "workspace_id": ws_id}
            if receipt_hash or args.get("compute_snapshot") is True:
                computed_hash, file_count = snapshot_hash(ws_path)
                if receipt_hash and receipt_hash != computed_hash:
                    raise GuardViolation("snapshot_hash_mismatch", "Submitted hash does not match the workspace")
                receipt_hash = computed_hash
                workspace_info["snapshot_file_count"] = file_count

        body: dict[str, Any] = {
            "task_id": task_id,
            "author_role": author_role,
            "reviewer_role": reviewer_role,
            "brief": brief,
            "review_type": "receipt_verify",
        }
        if receipt_hash is not None:
            body["receipt_hash"] = receipt_hash
        if args.get("confirm_advisor") is True:
            body["confirm_advisor"] = True

        result = self.scheduler.post("/api/reviews", body)
        return {**result, "guard": guard_state, **workspace_info}

    def _validate_receipt_binding(
        self,
        raw_receipt: dict,
        task: dict[str, Any],
        *,
        verification: dict[str, Any] | None = None,
        expected_hash_override: str | None = None,
        workspace_override: str | None = None,
    ) -> None:
        """Ensure a receipt strictly belongs to the target task, workspace, and snapshot."""
        if not isinstance(raw_receipt, dict):
            raise ValueError("invalid receipt JSON structure")

        receipt_task_id = str(raw_receipt.get("task_id") or "").strip()
        if receipt_task_id != task["task_id"]:
            raise GuardViolation(
                "receipt_task_mismatch",
                f"Receipt task_id '{receipt_task_id}' does not match target task '{task['task_id']}'.",
                {"expected_task_id": task["task_id"], "receipt_task_id": receipt_task_id},
            )

        flow = task.get("workflow") or {}
        raw_ws = raw_receipt.get("workspace")
        expected_ws_id = flow.get("workspace_id")
        if workspace_override is not None and str(workspace_override).strip():
            _, override_ws_id = resolve_workspace(workspace_override, self.default_workspace)
            if expected_ws_id and override_ws_id != expected_ws_id:
                raise GuardViolation(
                    "workspace_isolation_mismatch",
                    "Workspace differs from task workspace_id.",
                    {"expected_workspace_id": expected_ws_id, "observed_workspace_id": override_ws_id},
                )
            expected_ws_id = expected_ws_id or override_ws_id

        if expected_ws_id:
            if not isinstance(raw_ws, str) or not raw_ws.strip():
                raise GuardViolation(
                    "receipt_workspace_mismatch",
                    "Receipt is missing workspace metadata required to verify workspace isolation.",
                )
            _, receipt_ws_id = resolve_workspace(raw_ws, self.default_workspace)
            if receipt_ws_id != expected_ws_id:
                raise GuardViolation(
                    "receipt_workspace_mismatch",
                    "Receipt workspace does not match the task's bound workspace_id.",
                    {"expected_workspace_id": expected_ws_id, "receipt_workspace_id": receipt_ws_id},
                )

        if raw_receipt.get("workspace_id") not in (None, expected_ws_id) and expected_ws_id:
            raise GuardViolation("receipt_workspace_mismatch", "Receipt workspace_id differs")
        target_hash = flow.get("receipt_hash") or (
            str(expected_hash_override).strip() if isinstance(expected_hash_override, str) and expected_hash_override.strip() else None
        )
        if target_hash:
            raw_hash = raw_receipt.get("snapshot_hash")
            if raw_hash != target_hash:
                raise GuardViolation(
                    "receipt_hash_mismatch",
                    "Receipt snapshot hash does not match the task's submitted receipt_hash.",
                    {"task_receipt_hash": target_hash, "receipt_expected_hash": raw_hash},
                )
            if verification is not None:
                expected = verification.get("expected_hash")
                observed = verification.get("observed_hash")
                if expected != target_hash or observed != target_hash:
                    raise GuardViolation(
                        "receipt_hash_mismatch",
                        "Receipt snapshot hash does not match the task's submitted receipt_hash.",
                        {
                            "task_receipt_hash": target_hash,
                            "receipt_expected_hash": expected,
                            "receipt_observed_hash": observed,
                        },
                    )

    def _tool_submit_review_verdict(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = str(args.get("task_id") or "").strip()
        task = self._find_task(task_id)
        flow = task.get("workflow")
        if not flow:
            raise Conflict("unmanaged_task")

        verdict = str(args.get("verdict") or "")
        feedback = str(args.get("feedback") or "").strip()
        if not feedback or "\x00" in feedback:
            raise ValueError("feedback is required")

        if args.get("receipt_hash") and flow.get("receipt_hash") != args["receipt_hash"]:
            raise GuardViolation("receipt_hash_mismatch", "Verdict hash differs from the reviewed snapshot")
        verification_evidence: dict[str, Any] | None = None
        if args.get("receipt_path"):
            rpath = Path(str(args["receipt_path"])).expanduser().resolve()
            if not rpath.is_file():
                raise ValueError(f"receipt file not found: {rpath}")
            raw_receipt = json.loads(rpath.read_text(encoding="utf-8"))
            self._validate_receipt_binding(
                raw_receipt,
                task,
                expected_hash_override=args.get("receipt_hash"),
                workspace_override=args.get("workspace"),
            )
            verification_evidence = self._run_receipt(rpath, raw_receipt)
            self._validate_receipt_binding(
                raw_receipt,
                task,
                verification=verification_evidence,
                expected_hash_override=args.get("receipt_hash"),
                workspace_override=args.get("workspace"),
            )
            if verdict == "approved" and verification_evidence.get("verdict") != "PASS":
                raise GuardViolation(
                    "receipt_verification_failed",
                    "Cannot approve task when deterministic receipt verification returned FAIL.",
                    {"verification": verification_evidence},
                )
        elif flow.get("receipt_hash") or flow.get("workspace_id"):
            ws_path, ws_id = resolve_workspace(args.get("workspace"), self.default_workspace)
            if flow.get("workspace_id") and flow["workspace_id"] != ws_id:
                raise GuardViolation("workspace_isolation_mismatch", "Workspace differs from task workspace_id.")
            observed_hash, _ = snapshot_hash(ws_path)
            if flow.get("receipt_hash") and observed_hash != flow["receipt_hash"]:
                raise GuardViolation(
                    "snapshot_hash_mismatch",
                    "Workspace snapshot changed since review submission.",
                    {"expected_hash": flow.get("receipt_hash"), "observed_hash": observed_hash},
                )

        body: dict[str, Any] = {
            "task_id": task_id,
            "verdict": verdict,
            "feedback": feedback,
        }
        if flow.get("state") == "awaiting_confirmation" and not flow.get("reviewer"):
            body["receipt_hash"] = args.get("receipt_hash") or flow.get("receipt_hash")
        else:
            reviews = flow.get("reviews") or []
            if not reviews:
                raise Conflict("no_pending_review")
            latest = reviews[-1]
            body["review_id"] = args.get("review_id") or latest["review_id"]
            body["reviewer_role"] = normalize_role(args.get("reviewer_role"), default=latest["reviewer_role"])

        with self.store.writer():
            if self._find_task(task_id).get("workflow") != flow:
                raise Conflict("task_changed")
            result = self.scheduler.post("/api/reviews/verdict", body)
            if verification_evidence is not None:
                updated_task = self.store.update_task(
                    task_id,
                    workflow=result["task"]["workflow"],
                    receipt_verified=(verification_evidence.get("verdict") == "PASS"),
                )
                result["task"] = updated_task
                result["verification"] = verification_evidence
        return result

    def _run_receipt(self, path, receipt):
        if not isinstance(receipt, dict) or not isinstance(receipt.get("commands"), list):
            raise ValueError("invalid receipt")
        if not receipt["commands"]:
            raise GuardViolation("empty_verification", "A snapshot alone is not test evidence")
        if len(receipt["commands"]) > 10 or not all(_safe_check(cmd) for cmd in receipt["commands"]):
            raise GuardViolation("command_not_allowlisted", "Unsupported verification command")
        return verify_receipt(path, receipt_data=receipt)

    def _tool_verify_receipt(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action") or "")
        if action == "snapshot":
            ws_path, ws_id = resolve_workspace(args.get("workspace"), self.default_workspace)
            snap, count = snapshot_hash(ws_path)
            return {
                "ok": True,
                "action": "snapshot",
                "workspace": str(ws_path),
                "workspace_id": ws_id,
                "snapshot_hash": snap,
                "file_count": count,
            }

        if action == "create":
            ws_path, ws_id = resolve_workspace(args.get("workspace"), self.default_workspace)
            task_id = str(args.get("task_id") or "").strip()
            if not task_id:
                raise ValueError("task_id is required for action=create")
            commands = _clean_str_list(args.get("commands"), field_name="commands", max_items=10)
            for cmd in commands:
                if not _safe_check(cmd):
                    raise GuardViolation(
                        "command_not_allowlisted",
                        f"Verification command not in allowlist: {cmd}",
                        {"allowed_prefixes": list(DEFAULT_ALLOWED_PREFIXES)},
                    )
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", task_id):
                raise ValueError("invalid task_id")
            if args.get("receipt_path"):
                out_path = Path(str(args["receipt_path"])).expanduser().resolve()
                if out_path.parent != (self.data_dir / "runs").resolve() or out_path.suffix != ".json" or out_path.exists():
                    raise ValueError("receipt must be a new JSON file under data/runs")
            else:
                runs_dir = self.data_dir / "runs"
                runs_dir.mkdir(parents=True, exist_ok=True)
                out_path = runs_dir / f"{task_id}-{uuid.uuid4().hex[:8]}-receipt.json"
            receipt = create_receipt(
                workspace=ws_path,
                task_id=task_id,
                commands=commands,
                summary=str(args.get("summary") or "").strip(),
                output_path=out_path,
            )
            return {
                "ok": True,
                "action": "create",
                "workspace_id": ws_id,
                "receipt_path": str(out_path),
                "receipt": receipt,
            }

        if action == "verify":
            raw_path = args.get("receipt_path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise ValueError("receipt_path is required for action=verify")
            rpath = Path(raw_path).expanduser().resolve()
            if not rpath.is_file():
                raise ValueError(f"receipt file not found: {rpath}")
            attach = args.get("attach_to_task") is True
            target_task: dict[str, Any] | None = None
            raw_receipt = json.loads(rpath.read_text(encoding="utf-8"))
            if attach or args.get("task_id"):
                if not isinstance(raw_receipt, dict):
                    raise ValueError("invalid receipt JSON structure")
                tid = str(args.get("task_id") or raw_receipt.get("task_id") or "").strip()
                if not tid:
                    raise ValueError("task_id is required to attach receipt verification")
                target_task = self._find_task(tid)
                self._validate_receipt_binding(
                    raw_receipt,
                    target_task,
                    workspace_override=args.get("workspace"),
                )
            result = self._run_receipt(rpath, raw_receipt)
            if attach and target_task is not None:
                self._validate_receipt_binding(
                    raw_receipt,
                    target_task,
                    verification=result,
                    workspace_override=args.get("workspace"),
                )
                updates: dict[str, Any] = {"receipt_verified": result["verdict"] == "PASS"}
                with self.store.writer():
                    if self._find_task(tid).get("workflow") != target_task.get("workflow"):
                        raise Conflict("task_changed")
                    if "workflow" in target_task:
                        updates["workflow"] = target_task["workflow"]
                    self.store.update_task(tid, **updates)
            return {"ok": result["verdict"] == "PASS", "action": "verify", "receipt_path": str(rpath), **result}

        raise ValueError("action must be one of snapshot, create, verify")

    def _tool_list_tasks(self, args: dict[str, Any]) -> dict[str, Any]:
        tasks = self.store.get_tasks()
        status_f = args.get("status")
        owner_f = normalize_role(args.get("owner")) if args.get("owner") else None
        project_f = args.get("project")
        wf_state_f = args.get("workflow_state")
        raw_limit = args.get("limit")
        if raw_limit is None:
            limit = 25
        elif isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
            raise ValueError("limit must be an integer between 1 and 100")
        else:
            limit = max(1, min(100, raw_limit))

        filtered: list[dict[str, Any]] = []
        for t in tasks:
            flow = t.get("workflow") or {}
            if status_f and t.get("status") != status_f:
                continue
            if owner_f and t.get("owner") != owner_f:
                continue
            if project_f and t.get("project") != project_f:
                continue
            if wf_state_f and flow.get("state") != wf_state_f:
                continue
            filtered.append({
                "task_id": t.get("task_id"),
                "title": t.get("title"),
                "project": t.get("project"),
                "owner": t.get("owner"),
                "track": t.get("track"),
                "status": t.get("status"),
                "stage": t.get("stage"),
                "progress": t.get("progress"),
                "rework_count": t.get("rework_count", 0),
                "receipt_verified": t.get("receipt_verified"),
                "workflow_state": flow.get("state"),
                "domain": flow.get("domain"),
                "reviewer": flow.get("reviewer"),
                "coordinator_role": flow.get("coordinator_role"),
                "parent_task_id": flow.get("parent_task_id"),
                "receipt_hash": flow.get("receipt_hash"),
                "updated_at": t.get("updated_at"),
            })

        pending_decisions = [d for d in self.store.get_decisions() if d.get("status") == "pending"]
        return {
            "ok": True,
            "total": len(filtered),
            "tasks": filtered[:limit],
            "pending_decisions": pending_decisions[:10],
        }

    def _tool_get_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task = self._find_task(str(args.get("task_id") or ""))
        tid = task["task_id"]
        dispatches = [d for d in self.store.get_dispatches(limit=100) if d.get("task_id") == tid]
        sessions = [s for s in self.store.get_sessions() if s.get("task_id") == tid]
        decisions = [d for d in self.store.get_decisions() if d.get("task_id") == tid]
        subtasks = [
            {
                "task_id": t["task_id"],
                "title": t["title"],
                "owner": t["owner"],
                "status": t["status"],
                "workflow_state": (t.get("workflow") or {}).get("state"),
            }
            for t in self.store.get_tasks()
            if (t.get("workflow") or {}).get("parent_task_id") == tid
        ]
        receipts: list[str] = []
        runs_dir = self.data_dir / "runs"
        if runs_dir.is_dir():
            for path in sorted(runs_dir.glob("*-receipt.json")):
                if tid in path.name:
                    receipts.append(str(path))
        return {
            "ok": True,
            "task": task,
            "subtasks": subtasks,
            "reviews": (task.get("workflow") or {}).get("reviews", []),
            "sessions": sessions,
            "dispatches": dispatches,
            "decisions": decisions,
            "receipt_files": receipts,
        }

    def _tool_control_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task_id = str(args.get("task_id") or "").strip()
        action = str(args.get("action") or "")
        reason = str(args.get("reason") or "").strip()
        coordinator = normalize_role(args.get("coordinator_role"), default=self.default_caller_role)
        confirm = args.get("confirm") is True

        if action not in ("pause", "resume", "cancel", "rework"):
            raise ValueError("action must be one of pause, resume, cancel, rework")

        with self.store.writer():
            task = self._find_task(task_id)
            config = self.store.get_config()
            rules = effective(config, task.get("project", "default"))["mutual_review"]
            flow = copy.deepcopy(task.get("workflow") or {
                "state": "queued",
                "rules": rules,
                "reviews": [],
                "models": {r: config["roles"][r]["model"] for r in ROLE_IDS},
            })
            cur_state = flow.get("state", "queued")

            if cur_state == "arbitration" and action not in ("cancel", "rework"):
                raise Conflict("task is already in arbitration")
            if cur_state in ("running", "auditing") and action != "cancel":
                raise Conflict("worker_active")
            if cur_state == "paused" and action in ("pause", "rework"):
                raise Conflict("task_paused")
            if action == "pause":
                if cur_state in ("approved", "canceled"):
                    raise Conflict(f"cannot pause task in terminal state '{cur_state}'")
                flow["paused_from_state"] = cur_state
                flow["pause_reason"] = reason or "Paused via MCP"
                flow["state"] = "paused"
                saved = self.store.update_task(
                    task_id,
                    workflow=flow,
                    status="blocked",
                    notes=(task.get("notes", "") + f"\nPaused: {flow['pause_reason']}").strip(),
                )
                if flow.get("run"):
                    self.store.upsert_session(flow["run"], flow.get("runner", task["owner"]), task["title"][:48], status="idle", task_id=task_id)
                return {"ok": True, "action": "pause", "task": saved}

            if action == "resume":
                if cur_state != "paused":
                    raise Conflict(f"cannot resume task in state '{cur_state}' (must be paused)")
                target_state = flow.pop("paused_from_state", "queued")
                if target_state in ("running", "auditing"):
                    target_state = "queued"
                flow["state"] = target_state
                status = "review" if target_state in ("review", "awaiting_confirmation") else (
                    "in_progress" if target_state == "rework" else "queued"
                )
                saved = self.store.update_task(task_id, workflow=flow, status=status)
                return {"ok": True, "action": "resume", "task": saved}

            if action == "cancel":
                if cur_state in ("approved", "canceled"):
                    raise Conflict(f"task already in terminal state '{cur_state}'")
                if cur_state in ("running", "auditing") and not confirm:
                    return {
                        "ok": True,
                        "dry_run": True,
                        "confirmation_required": True,
                        "action": "cancel",
                        "task_id": task_id,
                        "current_state": cur_state,
                        "message": "Task is currently active. Re-call with confirm=true to cancel.",
                    }
                flow["state"] = "canceled"
                flow["cancel_reason"] = reason or "Canceled via MCP"
                saved = self.store.update_task(task_id, workflow=flow, status="canceled")
                if flow.get("run"):
                    self.store.upsert_session(flow["run"], flow.get("runner", task["owner"]), task["title"][:48], status="done", task_id=task_id)
                self.store.record_dispatch(
                    coordinator,
                    task["owner"],
                    f"Canceled: {flow['cancel_reason'][:80]}",
                    kind="dispatch",
                    status="canceled",
                    task_id=task_id,
                )
                return {"ok": True, "action": "cancel", "task": saved}

            # action == "rework" (strictly bounded by rework_stop_limit!)
            if not reason:
                raise ValueError("reason/feedback is required for action=rework")
            if len(reason.encode("utf-8")) > MAX_BRIEF_BYTES:
                raise ValueError(f"reason exceeds {MAX_BRIEF_BYTES} bytes")
            if cur_state in ("approved", "canceled"):
                raise Conflict(f"cannot rework task in terminal state '{cur_state}'")
            if cur_state == "arbitration":
                raise Conflict("task is already in arbitration awaiting decision; resolve arbitration before rework")

            limit = int((flow.get("rules") or rules).get("rework_stop_limit", 3))
            next_count = int(task.get("rework_count", 0)) + 1
            flow["feedback"] = reason
            if next_count >= limit:
                flow["state"] = "arbitration"
                saved = self.store.update_task(
                    task_id,
                    workflow=flow,
                    status="blocked",
                    rework_count=next_count,
                )
                decision = self.store.create_decision(
                    question=f"{task_id} · Rework limit ({limit}) reached. Escalate to advisor or resolve manually?",
                    options=["manual", "advisor"],
                    task_id=task_id,
                    recommended="advisor",
                )
                self.store.record_dispatch(
                    coordinator,
                    task["owner"],
                    f"Rework breaker tripped ({next_count}/{limit})",
                    kind="review",
                    status="arbitration",
                    task_id=task_id,
                )
                return {
                    "ok": False,
                    "circuit_breaker_tripped": True,
                    "code": "rework_stop_limit_reached",
                    "rework_count": next_count,
                    "rework_stop_limit": limit,
                    "decision": decision,
                    "task": saved,
                }

            flow["state"] = "rework"
            saved = self.store.update_task(
                task_id,
                workflow=flow,
                status="in_progress",
                rework_count=next_count,
            )
            self.store.record_dispatch(
                coordinator,
                task["owner"],
                f"Rework #{next_count}: {reason[:72]}",
                kind="rework",
                status="active",
                task_id=task_id,
            )
            return {
                "ok": True,
                "action": "rework",
                "rework_count": next_count,
                "rework_stop_limit": limit,
                "task": saved,
            }

    def _read_resource(self, uri: str) -> dict[str, Any]:
        if uri == "mcp://3bp/state":
            return self._tool_get_status({})
        if uri == "mcp://3bp/strategy":
            return self._tool_get_strategy({})
        if uri == "mcp://3bp/quotas":
            status = self._tool_get_status({})
            return {
                "server_time": status["server_time"],
                "quotas": status["quotas"],
                "availability": status["availability"],
                "antigravity": status["antigravity"],
                "codex_quota_isolation": status["codex_quota_isolation"],
                "advisor_gate_budget": status["advisor_gate_budget"],
            }
        if uri == "mcp://3bp/tasks":
            return self._tool_list_tasks({"limit": 50})
        raise KeyError(f"unknown resource uri: {uri}")

    # ------------------------------------------------------------------
    # JSON-RPC 2.0 Dispatch
    # ------------------------------------------------------------------

    def _handlers(self) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
        return {
            "3bp_get_status": self._tool_get_status,
            "3bp_create_task": self._tool_create_task,
            "3bp_get_strategy": self._tool_get_strategy,
            "3bp_update_strategy": self._tool_update_strategy,
            "3bp_route_task": self._tool_route_task,
            "3bp_dispatch_task": self._tool_dispatch_task,
            "3bp_request_review": self._tool_request_review,
            "3bp_submit_review_verdict": self._tool_submit_review_verdict,
            "3bp_verify_receipt": self._tool_verify_receipt,
            "3bp_list_tasks": self._tool_list_tasks,
            "3bp_get_task": self._tool_get_task,
            "3bp_control_task": self._tool_control_task,
        }

    def _ok(self, msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _err(self, msg_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
        err: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": msg_id, "error": err}

    def _wrap_tool_result(self, payload: dict[str, Any], *, is_error: bool) -> dict[str, Any]:
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        res: dict[str, Any] = {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        }
        if self.protocol_version >= "2025-06-18":
            res["structuredContent"] = payload
        return res

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 request/notification. Returns None for notifications."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return self._err(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object")

        has_id = "id" in message
        msg_id = message.get("id")
        method = message.get("method")
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(method, str) or not method:
            return self._err(msg_id if has_id else None, -32600, "Invalid Request: missing method")
        if not isinstance(params, dict):
            return self._err(msg_id if has_id else None, -32602, "Invalid params: expected object")

        # Notifications carry no id and expect no response.
        if not has_id:
            if method == "notifications/initialized":
                self.initialized = True
            return None

        if method == "initialize":
            req_ver = params.get("protocolVersion")
            if isinstance(req_ver, str) and req_ver in SUPPORTED_PROTOCOL_VERSIONS:
                self.protocol_version = req_ver
            else:
                self.protocol_version = DEFAULT_PROTOCOL_VERSION
            if isinstance(params.get("clientInfo"), dict):
                self.client_info = params["clientInfo"]
            return self._ok(
                msg_id,
                {
                    "protocolVersion": self.protocol_version,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {
                        "name": SERVER_NAME,
                        "title": SERVER_TITLE,
                        "version": SERVER_VERSION,
                    },
                    "instructions": SERVER_INSTRUCTIONS,
                },
            )

        if method == "ping":
            return self._ok(msg_id, {})

        if method == "tools/list":
            return self._ok(msg_id, {"tools": self.tool_definitions()})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments")
            if arguments is None:
                arguments = {}
            if not isinstance(tool_name, str) or not tool_name:
                return self._err(msg_id, -32602, "Invalid params: tool name is required")
            if not isinstance(arguments, dict):
                return self._err(msg_id, -32602, "Invalid params: arguments must be an object")
            handler = self._handlers().get(tool_name)
            if handler is None:
                return self._err(msg_id, -32602, f"Unknown tool: {tool_name}")
            try:
                result = handler(arguments)
                is_err = result.get("ok") is False and bool(result.get("circuit_breaker_tripped") or result.get("error"))
                return self._ok(msg_id, self._wrap_tool_result(result, is_error=is_err))
            except GuardViolation as exc:
                payload = {"ok": False, "error": str(exc), "code": exc.code, "guard_blocked": True, **exc.detail}
                return self._ok(msg_id, self._wrap_tool_result(payload, is_error=True))
            except Conflict as exc:
                payload = {"ok": False, "error": str(exc), "code": "conflict"}
                return self._ok(msg_id, self._wrap_tool_result(payload, is_error=True))
            except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
                payload = {"ok": False, "error": str(exc), "code": "invalid_request"}
                return self._ok(msg_id, self._wrap_tool_result(payload, is_error=True))

        if method == "resources/list":
            return self._ok(msg_id, {"resources": self.resource_definitions()})

        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or not uri.strip():
                return self._err(msg_id, -32602, "Invalid params: uri is required")
            try:
                content = self._read_resource(uri.strip())
            except KeyError as exc:
                return self._err(msg_id, -32002, str(exc), {"uri": uri})
            return self._ok(
                msg_id,
                {
                    "contents": [
                        {
                            "uri": uri.strip(),
                            "mimeType": "application/json",
                            "text": json.dumps(content, ensure_ascii=False, indent=2),
                        }
                    ]
                },
            )

        return self._err(msg_id, -32601, f"Method not found: {method}")

    def serve_streams(self, stdin: io.TextIOBase, stdout: io.TextIOBase, stderr: io.TextIOBase | None = None) -> int:
        """Serve newline-delimited JSON-RPC 2.0 frames over stdio with strict stdout purity."""
        err_stream = stderr if stderr is not None else sys.stderr
        for raw_line in stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError as exc:
                response = self._err(None, -32700, f"Parse error: {exc}")
            else:
                # Redirect sys.stdout -> stderr during handler execution to guarantee zero stdout contamination.
                try:
                    with contextlib.redirect_stdout(err_stream):
                        response = self.handle_message(message)
                except Exception as exc:
                    err_stream.write(f"[3bp-mcp] unhandled error: {type(exc).__name__}: {exc}\n")
                    err_stream.flush()
                    if isinstance(message, dict) and "id" not in message:
                        response = None
                    else:
                        msg_id = message.get("id") if isinstance(message, dict) else None
                        response = self._err(msg_id, -32603, f"Internal error: {exc}")
            if response is not None:
                encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
                stdout.write(encoded + "\n")
                stdout.flush()
        return 0


def run_mcp_server(
    *,
    data_dir: Path | None = None,
    workspace: Path | None = None,
) -> int:
    """Entry point for `python -m tribody mcp`."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    server = TriBodyMCPServer(data_dir=data_dir, default_workspace=workspace)
    return server.serve_streams(sys.stdin, sys.stdout, sys.stderr)
