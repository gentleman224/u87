"""Opt-in Antigravity telemetry for the local cockpit and CLI routing."""

from __future__ import annotations

import datetime as dt
import math
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from . import activity as _activity_mod
from .activity import collect_activity
from .agy_adapter import classify_provider_role, model_pool_for_family
from .agy_usage import _parse_utc_timestamp, fetch_agy_usage
from .config import ROLE_IDS, _atomic_write_json, load_config
from .store import _read_json

POLL_SECONDS = 60
MAX_AGE_SECONDS = 150
MAX_FUTURE_SKEW_SECONDS = 5
CACHE = "antigravity-usage.json"

_VALID_ACTIVITY_STATUSES = frozenset({"ok", "partial", "unavailable"})


def enabled(config: dict) -> bool:
    return config.get("collectors", {}).get("antigravity", {}).get("enabled") is True


def mapped_roles(config: dict) -> dict[str, str]:
    """Follow provider labels when roles move. Never charge an unrelated provider.

    Standalone Codex / OpenAI / GPT and standalone Claude Code roles are strictly
    excluded and never inherit quota or activity from Antigravity's pools.
    """
    roles: dict[str, str] = {}
    roles_cfg = config.get("roles", {}) if isinstance(config, dict) else {}
    if not isinstance(roles_cfg, dict):
        return roles
    for role in ROLE_IDS:
        entry = roles_cfg.get(role, {})
        provider = entry.get("provider", "") if isinstance(entry, dict) else ""
        family = classify_provider_role(str(provider))
        if family in ("gemini", "claude"):
            roles[role] = family
    return roles


def is_quota_reading_fresh(
    row: Any,
    *,
    now: dt.datetime | None = None,
    max_age_seconds: int = MAX_AGE_SECONDS,
    max_future_skew_seconds: int = MAX_FUTURE_SKEW_SECONDS,
) -> bool:
    """Return True iff `row` is a valid, non-stale, non-expired quota reading."""
    if not isinstance(row, dict):
        return False
    now_utc = dt.datetime.now(dt.timezone.utc) if now is None else now.astimezone(dt.timezone.utc)
    stamp = _parse_utc_timestamp(row.get("synced_at"))
    if stamp is None:
        return False
    age = (now_utc - stamp).total_seconds()
    if not -max_future_skew_seconds <= age <= max_age_seconds:
        return False
    raw_reset = row.get("resets_at")
    if raw_reset is not None and raw_reset != "":
        reset_dt = _parse_utc_timestamp(raw_reset)
        if reset_dt is None or reset_dt <= now_utc:
            return False
    pct = row.get("remaining_pct")
    if type(pct) not in (float, int) or not math.isfinite(pct) or not 0 <= pct <= 100:
        return False
    return True


def _compute_role_activity(sample: dict[str, Any], roles: Mapping[str, str]) -> dict[str, str]:
    """Compute per-role `'running' | 'idle' | 'unknown'` states from an activity sample."""
    helper = getattr(_activity_mod, "role_activity_states", None)
    if callable(helper):
        try:
            computed = helper(sample, roles)
            if isinstance(computed, dict):
                return {role: str(computed.get(role, "unknown")) for role in roles}
        except Exception:
            pass

    status = sample.get("status")
    unattributed = sample.get("unattributed", 0)
    sessions = sample.get("sessions", [])
    active_families = {
        s.get("role")
        for s in sessions
        if isinstance(s, dict) and s.get("status") == "running" and isinstance(s.get("role"), str)
    }
    default_state = "idle" if status == "ok" and unattributed == 0 else "unknown"
    return {
        role: ("running" if family in active_families else default_state)
        for role, family in roles.items()
    }


def usage_snapshot(
    data_dir: Path,
    config: dict,
    manual: dict,
    *,
    now: dt.datetime | None = None,
) -> tuple[dict, dict]:
    """Overlay recent readings without ever writing them into the manual ledger."""
    active = enabled(config)
    roles = mapped_roles(config) if active else {}
    status = "unmapped" if active else "off"
    info: dict[str, Any] = dict(
        enabled=active,
        roles=roles,
        quota_status=status,
        activity_status=status,
        unattributed=0,
        role_activity={role: "unknown" for role in roles},
    )
    if not roles:
        return manual, info

    cache = _read_json(data_dir / CACHE, {})
    if not isinstance(cache, dict):
        cache = {}
    status = cache.get("status", "pending")
    if not isinstance(status, str) or not status:
        status = "pending"
    readings = cache.get("quotas")
    readings = readings if isinstance(readings, dict) and status in ("ok", "partial") else {}
    now_utc = dt.datetime.now(dt.timezone.utc) if now is None else now.astimezone(dt.timezone.utc)

    result = dict(manual)
    for role, model in roles.items():
        pool = model_pool_for_family(model) or "claude_gpt"
        # An unavailable or expired reading is unknown, even if the user tried example values earlier.
        result[role] = dict(
            remaining_pct=None,
            window_label="unknown",
            source="agy_usage",
            pool=pool,
            synced_at=None,
        )
        row = readings.get(model)
        if not is_quota_reading_fresh(row, now=now_utc):
            continue
        normalized_row = dict(row)
        if isinstance(row.get("windows"), list):
            normalized_row["windows"] = [w for w in row["windows"] if is_quota_reading_fresh(w, now=now_utc)]
        normalized_row["pool"] = pool
        normalized_row["source"] = "agy_usage"
        result[role] = normalized_row

    if status in ("ok", "partial"):
        count = sum(result[r]["remaining_pct"] is not None for r in roles)
        status = "ok" if count == len(roles) else "partial" if count else "unavailable"
    info["quota_status"] = status
    return result, info


class AntigravityMonitor:
    """One background quota reader per live server, independent of browser polling."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self._lock = threading.Lock()
        self._stop: threading.Event | None = None
        self._activity: dict[str, Any] = {}
        self._next_scan = 0.0

    def configure(self, config: dict, demo: bool) -> None:
        run = not demo and enabled(config) and bool(mapped_roles(config))
        with self._lock:
            if run == (self._stop is not None):
                return
            self._next_scan = 0.0
            self._activity = {}
            if run:
                self._stop = threading.Event()
                threading.Thread(target=self._poll, args=(self._stop,), name="agy-usage", daemon=True).start()
            else:
                self._stop.set()
                self._stop = None

    def _poll(self, stop: threading.Event) -> None:
        while not stop.is_set():
            start = time.monotonic()
            current = load_config(self.data_dir)
            if not enabled(current) or not mapped_roles(current):
                with self._lock:
                    if self._stop is stop:
                        self._stop = None
                return
            try:
                result = fetch_agy_usage()
            except Exception:
                # Never relay raw CLI diagnostics to browsers or the cache.
                result = {"status": "unavailable", "quotas": {}}
            with self._lock:
                if stop.is_set():
                    return
                try:
                    _atomic_write_json(self.data_dir / CACHE, result)
                except OSError:
                    pass  # A previous snapshot expires even when the disk is read-only.
            if stop.wait(max(1, POLL_SECONDS - (time.monotonic() - start))):
                return

    def sessions(self, info: dict) -> list[dict]:
        roles = info.get("roles") or {}
        if not roles:
            info["role_activity"] = {}
            return []
        with self._lock:
            if time.monotonic() >= self._next_scan:
                try:
                    raw_sample = collect_activity()
                except Exception:
                    raw_sample = {"status": "unavailable", "unattributed": 0, "sessions": []}
                self._activity = self._sanitize_activity(raw_sample)
                self._next_scan = time.monotonic() + 1.0
            sample = self._activity

        role_states = _compute_role_activity(sample, roles)
        info.update(
            activity_status=sample["status"],
            unattributed=sample["unattributed"],
            role_activity=role_states,
        )
        return [
            dict(session, role=role, source="antigravity")
            for session in sample["sessions"]
            if session.get("status") == "running"
            for role, model in roles.items()
            if session.get("role") == model
        ]

    @staticmethod
    def _sanitize_activity(raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return {"status": "unavailable", "unattributed": 0, "sessions": []}
        status = raw.get("status")
        if status not in _VALID_ACTIVITY_STATUSES:
            status = "unavailable"
        unattributed = raw.get("unattributed", 0)
        if type(unattributed) is not int or unattributed < 0:
            unattributed = 0
        raw_sessions = raw.get("sessions", [])
        sessions = [
            dict(s)
            for s in raw_sessions
            if isinstance(s, dict) and s.get("role") in ("gemini", "claude") and s.get("status") == "running"
        ] if isinstance(raw_sessions, list) else []
        return {"status": status, "unattributed": unattributed, "sessions": sessions}
