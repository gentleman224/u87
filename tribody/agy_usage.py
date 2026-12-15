"""Read only the quota windows reported by Antigravity's `agy usage --json`."""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .agy_adapter import classify_usage_pool, find_agy, wrap_command_argv
from .store import utc_now

_FRACTIONAL_SECONDS_RE = re.compile(r"\.(\d{1,9})(?=Z|[+-])")
_WINDOW_LABELS = {
    "5h": "5h",
    "5hr": "5h",
    "5-hour": "5h",
    "hours": "5h",
    "short": "5h",
    "weekly": "7d",
    "week": "7d",
    "7d": "7d",
    "7-day": "7d",
}
_SAFE_ENV_KEYS = (
    "HOME", "PATH", "Path", "LANG", "TMPDIR", "TMP", "TEMP", "USERPROFILE", "APPDATA",
    "LOCALAPPDATA", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
    "ProgramFiles", "ProgramFiles(x86)", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR",
    "XDG_DATA_HOME", "DBUS_SESSION_BUS_ADDRESS",
)


def _find_agy() -> Path | None:
    """Locate the Antigravity CLI executable safely across POSIX and Windows terminals."""
    return find_agy(cwd=Path.cwd())


def _parse_utc_timestamp(value: Any) -> dt.datetime | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.startswith("0001-01-01"):
        return None
    normalized = _FRACTIONAL_SECONDS_RE.sub(lambda m: "." + m.group(1)[:6].ljust(6, "0"), cleaned)
    try:
        stamp = dt.datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        if stamp.tzinfo is not None:
            return stamp.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        pass
    return None


def _reset_time(value: Any) -> str | None:
    stamp = _parse_utc_timestamp(value)
    if stamp is None:
        return None
    return stamp.isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_agy_usage(payload: Any, *, now: dt.datetime | None = None) -> dict[str, Any]:
    """Keep both windows and route using the tighter remaining fraction."""
    invalid = {"status": "invalid_response", "quotas": {}}
    if not isinstance(payload, dict) or payload.get("status") != "SUCCESS":
        return invalid
    command = payload.get("command")
    data = command.get("data") if isinstance(command, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return invalid

    now_utc = dt.datetime.now(dt.timezone.utc) if now is None else now.astimezone(dt.timezone.utc)
    stamp = now_utc.isoformat(timespec="seconds").replace("+00:00", "Z") if now is not None else utc_now()
    quotas: dict[str, Any] = {}
    limits: dict[str, tuple[float, bool]] = {}
    windows = {}
    had_expired = False

    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("buckets"), list):
            continue
        group_name = str(group.get("name") or group.get("id") or "")
        for bucket in group["buckets"]:
            if not isinstance(bucket, dict):
                continue
            bid = str(bucket.get("id") or "")
            model_hint = str(bucket.get("model") or bucket.get("model_id") or "")
            classified = classify_usage_pool(bid or model_hint, group_name)
            if classified is None and model_hint and bid:
                classified = classify_usage_pool(model_hint, group_name)
            if classified is None:
                continue
            model, pool = classified

            raw_tag = str(bucket.get("window") or bid.rsplit("-", 1)[-1]).strip().lower()
            label = _WINDOW_LABELS.get(raw_tag)
            frac = bucket.get("remaining_fraction")
            if not label or type(frac) not in (float, int) or not math.isfinite(frac) or not 0 <= frac <= 1:
                continue

            reset_dt = _parse_utc_timestamp(bucket.get("reset_time"))
            if reset_dt is not None and reset_dt <= now_utc:
                had_expired = True
                continue
            resets_at = reset_dt.isoformat(timespec="seconds").replace("+00:00", "Z") if reset_dt is not None else None

            # Compare before rounding and prefer 5h when both windows tie.
            limit = (float(frac), label == "7d")
            row = {
                "remaining_pct": round(float(frac) * 100.0, 1),
                "window_label": label,
                "resets_at": resets_at,
                "pool": pool,
                "source": "agy_usage",
                "synced_at": stamp,
            }

            current = windows.setdefault(model, {})
            if label not in current or frac < current[label][0]:
                current[label] = (frac, row)
            if model not in limits or limit < limits[model]:
                limits[model] = limit
                quotas[model] = dict(row)

    for model, items in windows.items():
        quotas[model]["windows"] = [items[k][1] for k in ("5h", "7d") if k in items]

    if not quotas:
        if had_expired:
            return {"status": "expired", "quotas": {}}
        return invalid
    return {"status": "ok" if len(quotas) == 2 else "partial", "quotas": quotas}


def fetch_agy_usage(timeout: float = 20.0) -> dict[str, Any]:
    """Run a bounded read-only request without exporting prompts, errors or credentials."""
    try:
        binary = _find_agy()
        if binary is None:
            return {"status": "missing_cli", "quotas": {}}
        # Let the CLI use its own signed-in profile. Do not forward API keys or session data.
        safe_keys = {k.upper() for k in _SAFE_ENV_KEYS}
        filtered_env = {key: val for key, val in os.environ.items() if key.upper() in safe_keys}
        argv = wrap_command_argv(binary, ["usage", "--json"], env=filtered_env)
        proc = subprocess.run(
            argv, shell=False, timeout=timeout,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=filtered_env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode:
            return {"status": "cli_error", "quotas": {}}
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "quotas": {}}
    except (OSError, RuntimeError, ValueError):
        return {"status": "cli_error", "quotas": {}}
    try:
        payload = json.loads(proc.stdout)
    except (ValueError, RecursionError):
        return {"status": "invalid_response", "quotas": {}}
    return parse_agy_usage(payload)
