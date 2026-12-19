"""Bounded public telemetry projection for the 3D Orbital Visualizer."""

from __future__ import annotations

import datetime as dt
from typing import Any

from .config import ROLE_IDS


def _is_fresh(stamp: str | None, now: dt.datetime, window_sec: int = 300) -> bool:
    if not stamp:
        return False
    try:
        ts = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        return 0 <= (now - ts).total_seconds() < window_sec
    except (TypeError, ValueError):
        return False


def _collaborations(tasks, dispatches):
    """One current handoff per open task, reconstructed from the durable ledger."""
    out = []
    for task in tasks:
        tid = task.get("task_id")
        flow = task.get("workflow") or {}
        phase = flow.get("state")
        if not tid or task.get("status") in ("done", "canceled") or phase in ("approved", "canceled"):
            continue
        owner = task.get("owner")
        reviewer = flow.get("reviewer")
        reviews = flow.get("reviews") or []
        latest = reviews[-1] if reviews else {}
        origin = flow.get("coordinator_role")
        event = next((e for e in dispatches if e.get("task_id") == tid), {})
        if not phase:
            if not event or event.get("status") in ("approved", "done", "canceled"):
                continue
            src, dst = event.get("source"), event.get("target")
            phase = event.get("kind", "dispatch")
        elif phase in ("review", "auditing", "awaiting_confirmation"):
            src, dst = owner, reviewer
        elif phase in ("rework", "arbitration") or (phase == "running" and latest.get("verdict") == "changes_requested"):
            src, dst = latest.get("reviewer_role") or reviewer, owner
        elif phase in ("paused", "failed"):
            src, dst = (owner, reviewer) if latest and not latest.get("verdict") else (origin, owner)
        else:
            src, dst = origin or event.get("source"), owner
        if dst not in ROLE_IDS:
            dst = owner
        if dst not in ROLE_IDS:
            continue
        history = []
        if origin in ROLE_IDS and origin != owner and (src, dst) != (origin, owner):
            history.append(dict(source=origin, target=owner, round=1, kind="dispatch"))
        for index, review in enumerate(reviews, 1):
            if review.get("verdict") == "changes_requested" and review.get("reviewer_role") in ROLE_IDS:
                history.append(dict(source=owner, target=review["reviewer_role"], round=index, kind="changes_requested"))
        out.append(dict(history=history[-5:], task_id=tid, title=task.get("title", ""), phase=phase,
                        source=src if src in ROLE_IDS and src != dst else None, target=dst,
                        round=1 + int(task.get("rework_count") or 0),
                        updated_at=task.get("updated_at") or event.get("at") or ""))
    return sorted(out, key=lambda x: x["updated_at"], reverse=True)


def project_orbit(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Project cockpit state into 3D orbit nodes, session satellites, directed arcs, and logs."""
    now = dt.datetime.now(dt.timezone.utc)
    config = snapshot.get("config", {})
    roles_cfg = config.get("roles", {})
    quotas = snapshot.get("quotas", {})
    sessions = snapshot.get("sessions", [])
    tasks = snapshot.get("tasks", [])
    dispatches = snapshot.get("dispatches", [])
    is_demo = bool(snapshot.get("is_demo", False))

    by_task = {t.get("task_id"): t for t in tasks if t.get("task_id")}
    collaborations = _collaborations(tasks, dispatches)
    auto = snapshot.get("antigravity", {})
    nodes: list[dict[str, Any]] = []
    for role_id in ROLE_IDS:
        rc = roles_cfg.get(role_id, {})
        q = quotas.get(role_id, {})
        remaining = q.get("remaining_pct")
        known = isinstance(remaining, (int, float)) and not isinstance(remaining, bool)

        # A task card can stay open for days. When tracking a provider directly,
        # only its confirmed running sessions drive that planet's activity.
        tracked = role_id in auto.get("roles", {})
        sats: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for s in sessions:
            task = by_task.get(s.get("task_id"), {})
            flow = task.get("workflow") or {}
            worker = flow.get("run") and flow["run"] == s.get("session_id")
            if task.get("status") in ("done", "canceled") or (worker and flow.get("state") not in ("running", "auditing")):
                continue
            if not is_demo and s.get("source") != "antigravity" and not _is_fresh(s.get("updated_at"), now, 600 if worker else 300):
                continue
            if tracked and not worker and s.get("source") != "antigravity":
                continue
            if s.get("role") == role_id and s.get("status") == "running":
                sid = str(s.get("session_id") or "")
                if sid and sid not in seen_ids:
                    seen_ids.add(sid)
                    sats.append({
                        "id": sid,
                        "label": str(s.get("label") or sid),
                        "task_id": s.get("task_id"),
                    })
        for t in (tasks if is_demo and not tracked else []):
            if t.get("owner") == role_id and t.get("status") == "in_progress":
                tid = str(t.get("task_id") or "")
                if tid and not any(s.get("task_id") == tid for s in sats):
                    sats.append({
                        "id": tid,
                        "label": str(t.get("title") or tid),
                        "task_id": tid,
                    })

        if not known:
            pressure = "unknown"
        elif remaining <= 15:
            pressure = "critical"
        elif remaining <= 30:
            pressure = "warning"
        else:
            pressure = "normal"

        synced_at = q.get("synced_at")
        reliability = "demo" if is_demo else ("live" if _is_fresh(synced_at, now, 3600) else ("stale" if synced_at else "unconfigured"))

        telemetry = {}
        if q.get("source") in ("codex_cli", "agy_usage"):
            telemetry.update(windows=q.get("windows", []), allowed=q.get("allowed"))
        if tracked:
            state = "idle" if auto.get("activity_status") == "ok" and not auto.get("unattributed") else "unknown"
            telemetry.update(activity="running" if sats else state, pool=q.get("pool"))

        if not tracked:
            monitored = role_id == "executor" and config.get("collectors", {}).get("codex_sessions", {}).get("enabled")
            signal = snapshot.get("codex_activity", "unknown") if monitored else "unknown"
            telemetry["activity"] = "running" if sats else ("idle" if is_demo else signal)

        nodes.append({
            **telemetry,
            "id": role_id,
            "name": rc.get("name", role_id.title()),
            "provider": rc.get("provider", ""),
            "role_en": rc.get("role_en", ""),
            "role_zh": rc.get("role_zh", ""),
            "color": rc.get("color", "#3B82F6"),
            "accent": rc.get("accent", "#7C3AED"),
            "radius": float(rc.get("radius", 0.35)),
            "remaining_pct": remaining if known else None,
            "burn_rate_pct_per_h": q.get("burn_rate_pct_per_h"),
            "eta_minutes": q.get("eta_minutes"),
            "resets_at": q.get("resets_at"),
            "window": q.get("window_label", "unknown"),
            "source": q.get("source", "unconfigured"),
            "synced_at": synced_at,
            "reliability": reliability,
            "pressure": pressure,
            "concurrent": len(sats),
            "satellites": sats[:8],
            "active": len(sats) > 0,
        })

    links: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    for row in collaborations:
        for old in row["history"]:
            links.append(dict(**old, task_id=row["task_id"], active=False, previous=True, persistent=True))
        if not row["source"]:
            continue
        links.insert(0, dict(source=row["source"], target=row["target"], task_id=row["task_id"],
                          kind=row["phase"], round=row["round"], active=row["phase"] not in
                          ("paused", "failed", "arbitration", "awaiting_confirmation"), persistent=True))
    # A concurrent consultation is independent of the task's main handoff.
    open_rows = {row["task_id"]: row for row in collaborations}
    for ev in dispatches[:12]:
        src = ev.get("source")
        tgt = ev.get("target")
        if src not in ROLE_IDS or tgt not in ROLE_IDS or src == tgt:
            continue
        is_active = ev.get("status") == "active" and (is_demo or _is_fresh(ev.get("at"), now, 900))
        events.append({
            "id": ev.get("event_id"),
            "source": src,
            "target": tgt,
            "kind": ev.get("kind", "dispatch"),
            "summary": ev.get("summary", ""),
            "status": ev.get("status", "logged"),
            "task_id": ev.get("task_id"),
            "receipt_hash": ev.get("receipt_hash"),
            "at": ev.get("at"),
            "active": is_active,
        })
        row = open_rows.get(ev.get("task_id"))
        if row and is_active and ev.get("kind") == "consult":
            pair = dict(source=src, target=tgt)
            if (src, tgt) != (row["source"], row["target"]) and pair not in row.get("consults", []):
                row.setdefault("consults", []).append(pair)
                links.append(dict(**pair, task_id=row["task_id"], kind="consult", active=True))
            continue
        if not is_demo and ev.get("task_id") in by_task:
            continue  # A stale event must never resurrect a finished or reversed handoff.
        existing = next((l for l in links if l["source"] == src and l["target"] == tgt), None)
        if not existing:
            links.append({
                "source": src,
                "target": tgt,
                "kind": ev.get("kind", "dispatch"),
                "active": is_active,
            })
        elif is_active:
            existing["active"] = True

    return {
        "schema_version": 1,
        "is_demo": is_demo,
        "server_time": snapshot.get("server_time"),
        "routing": snapshot.get("routing", {}),
        "nodes": nodes,
        "links": links,
        "collaborations": collaborations,
        "events": events,
    }
