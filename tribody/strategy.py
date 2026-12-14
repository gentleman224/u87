"""Versioned role assignments. Global thresholds share the legacy config ledger."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import re

from .config import ROLE_IDS, _CONFIG_LOCK, load_config, save_config
from .routing import _parse_iso, _valid_pct, evaluate_gate_budget

DEFAULTS = {
    "architecture_planning": ("hub", "executor"),
    "visual_aesthetic_design": ("hub", "executor"),
    "multi_file_engineering": ("executor", "hub"),
    "test_and_verification": ("executor", "hub"),
    "rework_arbitration": ("hub", "executor"),
}
THRESHOLDS = dict(zip(ROLE_IDS, (
    "hub_thin_threshold_pct", "executor_recovery_threshold_pct", "advisor_breaker_threshold_pct",
)))
GATE_LIMIT = "advisor_5h_gate_limit"


class Conflict(ValueError):
    """An action no longer matches the observed strategy or task state."""


def digest(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


def check_keys(obj, keys):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise ValueError("expected fields: " + ", ".join(keys))


def validate(policy):
    check_keys(policy, ("schema_version", "preset", "division_matrix", "mutual_review", "thresholds"))
    if type(policy["schema_version"]) is not int or policy["schema_version"] != 1:
        raise ValueError("unsupported schema_version")
    if not isinstance(policy["preset"], str) or not re.fullmatch("[a-z0-9_-]{1,64}", policy["preset"]):
        raise ValueError("invalid preset")
    review = policy["mutual_review"]
    check_keys(review, ("require_receipt_hash", "cross_audit_enabled", "rework_stop_limit", "advisor_brief_max_kb"))
    for key in ("require_receipt_hash", "cross_audit_enabled"):
        if type(review[key]) is not bool:
            raise ValueError(key)
    limits = policy["thresholds"]
    check_keys(limits, (*THRESHOLDS.values(), GATE_LIMIT))
    for key, low, high in (("rework_stop_limit", 1, 5), ("advisor_brief_max_kb", 1, 3), (GATE_LIMIT, 0, 8)):
        value = limits[key] if key == GATE_LIMIT else review[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(key)
    for key in THRESHOLDS.values():
        if _valid_pct(limits[key]) is None:
            raise ValueError(key)
    matrix = policy["division_matrix"]
    check_keys(matrix, DEFAULTS)
    for domain, row in matrix.items():
        check_keys(row, ("primary", "reviewer"))
        if any(role not in ROLE_IDS for role in row.values()):
            raise ValueError("unknown role")
        if review["cross_audit_enabled"] and row["primary"] == row["reviewer"]:
            if policy["preset"] == "quota_conservation" and domain == "architecture_planning" and row["primary"] == "hub":
                row["reviewer"] = "executor"
            else:
                raise ValueError("independent reviewer required")
    return policy


def project_key(value):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > 256:
        raise ValueError("invalid project")
    return value.strip()


def effective(config, project="default"):
    policy = copy.deepcopy(config.get("strategy", {
        "schema_version": 1, "preset": "custom",
        "division_matrix": {d: dict(primary=p, reviewer=r) for d, (p, r) in DEFAULTS.items()},
        "mutual_review": dict(require_receipt_hash=True, cross_audit_enabled=True, advisor_brief_max_kb=3),
    }))
    override = config.get("project_matrices", {}).get(project_key(project))
    if override:
        policy.update(preset="custom", division_matrix=copy.deepcopy(override))
    rt = config["routing"]
    policy["mutual_review"]["rework_stop_limit"] = rt["rework_stop_limit"]
    policy["thresholds"] = {k: rt[k] for k in THRESHOLDS.values()}
    policy["thresholds"][GATE_LIMIT] = config["advisor_gates"]["normal_limit"]
    return validate(policy)


def save_strategy(store, body):
    with _CONFIG_LOCK:
        config = load_config(store.data_dir, strict=True)
        policy = copy.deepcopy(body)
        project = project_key(policy.pop("project", "default"))
        revision = policy.pop("revision", None)
        if revision is not None and revision != digest(effective(config, project)):
            raise Conflict("strategy_changed")
        validate(policy)
        if project != "default":
            current = effective(config, project)
            if any(current[key] != policy[key] for key in ("thresholds", "mutual_review")):
                raise ValueError("limits and review rules are global")
            config.setdefault("project_matrices", {})[project] = policy["division_matrix"]
            saved = effective(config, project)
            save_config(store.data_dir, config)
            return dict(ok=True, project=project, strategy=saved, revision=digest(saved), persisted_to="config")
        config["strategy"] = policy
        for name in config.get("project_matrices", {}):
            effective(config, name)
        for key in THRESHOLDS.values():
            config["routing"][key] = policy["thresholds"][key]
        config["routing"]["rework_stop_limit"] = policy["mutual_review"]["rework_stop_limit"]
        config["advisor_gates"]["normal_limit"] = policy["thresholds"][GATE_LIMIT]
        save_config(store.data_dir, config)
        return dict(ok=True, strategy=policy, revision=digest(policy), persisted_to="config")


def availability(store, config, monitor=None):
    quotas, info = store.quota_snapshot(config)
    if monitor is not None and info["enabled"]:
        monitor.sessions(info)
    activity = info.get("role_activity", {})
    for task in store.get_tasks():
        flow = task.get("workflow", {})
        if flow.get("state") in ("running", "auditing"):
            activity[flow["runner"]] = "running"
    now = dt.datetime.now(dt.timezone.utc)
    result = {}
    for role, key in THRESHOLDS.items():
        q = quotas[role]
        pct = _valid_pct(q.get("remaining_pct"))
        stamp = _parse_iso(q.get("synced_at"))
        reset = _parse_iso(q.get("resets_at"))
        if (not stamp or not stamp.tzinfo or
                not -5 <= (now - stamp).total_seconds() <= config["routing"]["quota_stale_after_seconds"]
                or (q.get("resets_at") and (not reset or not reset.tzinfo or reset <= now))
                or (role == "executor" and (q.get("source") == "agy_usage" or q.get("pool") == "claude_gpt"))):
            pct = None
        state = "unknown" if pct is None else "low" if pct == 0 or pct < config["routing"][key] else "ready"
        if q.get("source") == "codex_cli" and q.get("allowed") is not True:
            state = "blocked" if q.get("allowed") is False else ("low" if state == "low" else "unknown")
        result[role] = dict(state=state, source=q.get("source"), remaining_pct=pct,
                            activity=activity.get(role, "unknown"))
    budget = evaluate_gate_budget(quotas, store.get_gates(limit=200), config)
    if not budget["remaining"]:
        result["advisor"]["state"] = "blocked"
    return result


def route(store, body, monitor=None):
    domain = body.get("domain")
    size = body.get("size", "medium")
    priority = body.get("priority", "normal")
    if domain not in tuple(DEFAULTS) or priority not in ("low", "normal", "high", "critical"):
        raise ValueError("invalid domain or priority")
    if size not in ("small", "medium", "large"):
        raise ValueError("invalid size")
    config = load_config(store.data_dir, strict=True)
    policy = effective(config, body.get("project", "default"))
    quotas = availability(store, config, monitor)
    row = policy["division_matrix"][domain]
    primary, reviewer = row["primary"], row["reviewer"]
    alternate = "executor" if primary == "hub" else "hub"
    state = quotas[primary]["state"]
    busy = quotas[primary]["activity"] == "running"
    if (primary != "advisor" and quotas[alternate]["state"] == "ready"
            and quotas[alternate]["activity"] != "running"
            and (busy or state in ("low", "blocked") or (state == "unknown" and size == "large"))):
        primary = alternate
        if reviewer == primary:
            reviewer = row["primary"]
    # A critical job always gets an independent check, without overriding the advisor budget.
    if priority == "critical" and primary == reviewer:
        reviewer = "executor" if primary == "hub" else "hub"
    if priority != "critical" and not policy["mutual_review"]["cross_audit_enabled"]:
        reviewer = None
    advisor = "advisor" in (primary, reviewer)
    blocked = primary == "advisor" or quotas[primary]["state"] in ("low", "blocked")
    track = {"hub": "track1", "executor": "track2", "advisor": "track3"}[primary]
    models = {r: config["roles"][r]["model"] for r in (primary, reviewer) if r}
    plan = dict(domain=domain, size=size, priority=priority, primary=primary, reviewer=reviewer,
                track=track, models=models, revision=digest(policy), requires_advisor_gate=advisor,
                blocked=blocked, quotas=quotas)
    plan["route_id"] = digest({**plan, "quotas": {r: q["state"] for r, q in quotas.items()},
                               "title": body.get("title"), "project": body.get("project", "default")})
    zh, en = "按领域分工", "Domain assignment"
    if primary != row["primary"]:
        zh, en = "原主责额度不足或未知，已换人", "Fallback due to low or unknown quota"
    if busy:
        if primary != row["primary"]:
            zh, en = "原主责忙碌，已换人", "Fallback because the assigned role is busy"
        else:
            zh, en = "主责忙碌，排队等待", "Assigned role busy, wait before claiming"
    if blocked:
        zh, en = "等待人工决策或额度恢复", "Manual decision or quota recovery needed"
    if priority == "critical":
        zh, en = zh + "，强制独立复核", en + ", independent review required"
    if advisor:
        zh, en = zh + "，顾问须人工确认", en + ", advisor requires confirmation"
    return dict(ok=True, **plan, reason_zh=zh, reason_en=en)
