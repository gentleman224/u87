"""Read only the signed-in Codex CLI's own limits. Never persist account metadata."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import threading
from pathlib import Path

from .antigravity import is_quota_reading_fresh
from .config import _atomic_write_json, load_config
from .store import _read_json

CACHE = "codex-quota.json"
POLL_SECONDS = 120


def native_codex():
    name = "codex.exe" if os.name == "nt" else "codex"
    for directory in os.get_exec_path():
        binary = Path(directory.strip('"')) / name
        if (binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK)
                and binary.resolve().parent != Path.cwd().resolve()):
            return str(binary)
    raise ValueError("native Codex CLI not found")


def enabled(config):
    spec = config.get("collectors", {}).get("codex_quota", {})
    provider = config.get("roles", {}).get("executor", {}).get("provider", "")
    return isinstance(spec, dict) and spec.get("enabled") is True and str(provider).lower() == "codex"


def parse_limits(response, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(response, dict):
        return {}
    buckets = response.get("rateLimitsByLimitId")
    limits = buckets.get("codex") if isinstance(buckets, dict) and buckets else response.get("rateLimits")
    if not isinstance(limits, dict) or limits.get("limitId") not in (None, "codex"):
        return {}
    windows = []
    for key in ("primary", "secondary"):
        raw = limits.get(key)
        if raw is None:
            continue
        if not isinstance(raw, dict):
            return {}
        used, minutes, reset = (raw.get(k) for k in ("usedPercent", "windowDurationMins", "resetsAt"))
        if (type(used) is not int or not 0 <= used <= 100 or type(minutes) is not int
                or minutes <= 0 or type(reset) is not int or not now.timestamp() < reset < 253402300799):
            return {}
        label = {300: "5h", 10080: "7d"}.get(minutes, f"{minutes}m")
        stamp = dt.datetime.fromtimestamp(reset, dt.timezone.utc).isoformat()
        windows.append(dict(remaining_pct=100-used, window_label=label, resets_at=stamp))
    if not windows:
        return {}
    allowed = response.get("ordinaryUsageAllowed")
    if type(allowed) is not bool:
        allowed = None
    return dict(windows=windows, allowed=allowed, synced_at=now.isoformat())


def fetch_limits():
    # Only initialize and read limits. Never open a conversation or send a prompt.
    argv = [native_codex(), "app-server", "--listen", "stdio://"]
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        timeout = threading.Timer(20, proc.kill)
        timeout.start()
        try:
            def send(message):
                proc.stdin.write(json.dumps(message) + "\n")
                proc.stdin.flush()
                if "id" not in message:
                    return
                for line in proc.stdout:
                    frame = json.loads(line)
                    if frame.get("id") == message["id"]:
                        if "error" in frame:
                            raise ValueError("Codex request failed")
                        return frame.get("result")
                raise ValueError("Codex connection closed")

            send(dict(id=1, method="initialize", params={"clientInfo": {"name": "threebp", "version": "1.0"}}))
            send(dict(method="initialized"))
            return parse_limits(send(dict(id=2, method="account/rateLimits/read", params={})))
        finally:
            timeout.cancel()
            if proc.poll() is None:
                proc.terminate()


def overlay(data_dir, config, quotas):
    if not enabled(config):
        return quotas
    cache = _read_json(data_dir / CACHE, {})
    unknown = dict(source="codex_cli", remaining_pct=None, synced_at=None, windows=[],
                   window_label="unknown", allowed=None)
    windows = cache.get("windows") if isinstance(cache, dict) else None
    if not isinstance(windows, list) or not 1 <= len(windows) <= 2:
        return dict(quotas, executor=unknown)
    clean = []
    for row in windows:
        if (not isinstance(row, dict) or not isinstance(row.get("window_label"), str)
                or not row.get("resets_at") or not is_quota_reading_fresh(
                    dict(row, synced_at=cache.get("synced_at")), max_age_seconds=POLL_SECONDS+60)):
            return dict(quotas, executor=unknown)
        clean.append({k: row[k] for k in ("remaining_pct", "resets_at", "window_label")})
    limiting = min(clean, key=lambda w: w["remaining_pct"])
    allowed = cache.get("allowed")
    return dict(quotas, executor=dict(limiting, source="codex_cli", synced_at=cache["synced_at"],
                                      windows=clean, allowed=allowed if type(allowed) is bool else None))


class CodexMonitor:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.stop = None
        self.lock = threading.Lock()

    def configure(self, config, demo):
        with self.lock:
            if demo or not enabled(config):
                if self.stop:
                    self.stop.set()
                    self.stop = None
            elif self.stop is None:
                self.stop = threading.Event()
                threading.Thread(target=self.poll, args=(self.stop,), daemon=True, name="codex-quota").start()

    def poll(self, stop):
        while not stop.is_set():
            try:
                if not enabled(load_config(self.data_dir, strict=True)):
                    return
                result = fetch_limits()
            except (OSError, ValueError, subprocess.SubprocessError):
                result = {}
            with self.lock:
                if stop.is_set():
                    return
                try:
                    _atomic_write_json(self.data_dir / CACHE, result)
                except OSError:
                    pass
            if stop.wait(POLL_SECONDS):
                return
