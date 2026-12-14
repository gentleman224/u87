"""Opt-in, read-only Antigravity desktop and CLI activity snapshots.

The local SQLite schema is version-dependent. Only a positive, fresh run state
and a recognized model for that turn produce a satellite. No transcript,
title, prompt, credential, or provider session identifier is exported.
"""

from __future__ import annotations

import datetime as dt
import math
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Mapping

from .agy_adapter import classify_model_family

_FRESH_SECONDS = 300
_FUTURE_SKEW_SECONDS = 5
_MAX_ACTIVE = 32
_MAX_MODEL_BYTES = 128
_SQLITE_TIMEOUT_SECONDS = 0.05
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_WIN_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/])")
_MSYS_DRIVE_PATH_RE = re.compile(r"^/([A-Za-z])/(.*)$")
_ERRORS = (OSError, sqlite3.Error, ValueError, OverflowError, TypeError)

_RUNNING_STATUSES = frozenset({"CASCADE_RUN_STATUS_RUNNING"})
_IDLE_STATUSES = frozenset({
    "CASCADE_RUN_STATUS_IDLE",
    "CASCADE_RUN_STATUS_DONE",
    "CASCADE_RUN_STATUS_COMPLETED",
    "CASCADE_RUN_STATUS_STOPPED",
    "CASCADE_RUN_STATUS_CANCELLED",
    "CASCADE_RUN_STATUS_CANCELED",
    "CASCADE_RUN_STATUS_ERROR",
    "CASCADE_RUN_STATUS_FAILED",
    "CASCADE_RUN_STATUS_WAITING_FOR_USER",
    "CASCADE_RUN_STATUS_PAUSED",
    "CASCADE_RUN_STATUS_UNSPECIFIED",
})
_TRACKED_FAMILIES = ("gemini", "claude")


def _get_env_ci(env: Mapping[str, str], key: str) -> str | None:
    if key in env:
        return env[key]
    target = key.lower()
    for k, v in env.items():
        if k.lower() == target:
            return v
    return None


def _normalize_env_path(raw: str | None, *, is_windows: bool) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
        cleaned = cleaned[1:-1].strip()
    if not cleaned or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return None
    if is_windows and os.name == "nt":
        match = _MSYS_DRIVE_PATH_RE.match(cleaned)
        if match:
            drive = match.group(1).upper()
            rest = match.group(2).replace("/", "\\")
            cleaned = f"{drive}:\\{rest}"
    if is_windows:
        if _WIN_ABS_PATH_RE.match(cleaned):
            return cleaned
        if os.name != "nt" and cleaned.startswith("/"):
            return cleaned
        return None
    return cleaned if cleaned.startswith("/") else None


def _dedupe_paths(paths: list[Path], *, is_windows: bool) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for path in paths:
        key = str(path).lower() if is_windows else str(path)
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def discover_activity_dirs(
    *,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
    is_windows: bool | None = None,
) -> list[Path]:
    """Return candidate Antigravity desktop and CLI data directories.

    Desktop directories always precede CLI directories so CLI state and metadata
    take authority whenever a conversation is mirrored by both.
    """
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    desktop_dirs: list[Path] = []
    cli_dirs: list[Path] = []

    def _add_home_candidates(base_home: Path) -> None:
        desktop_dirs.append(base_home / ".gemini" / "antigravity")
        cli_dirs.append(base_home / ".gemini" / "antigravity-cli")
        if win:
            local_app = base_home / "AppData" / "Local"
            desktop_dirs.extend([
                local_app / ".gemini" / "antigravity",
                local_app / "gemini" / "antigravity",
                local_app / "Antigravity",
            ])
            cli_dirs.extend([
                local_app / ".gemini" / "antigravity-cli",
                local_app / "gemini" / "antigravity-cli",
                local_app / "Antigravity-CLI",
            ])

    def _add_localappdata_candidates(local_app: Path) -> None:
        desktop_dirs.extend([
            local_app / ".gemini" / "antigravity",
            local_app / "gemini" / "antigravity",
            local_app / "Antigravity",
        ])
        cli_dirs.extend([
            local_app / ".gemini" / "antigravity-cli",
            local_app / "gemini" / "antigravity-cli",
            local_app / "Antigravity-CLI",
        ])

    if home is not None:
        _add_home_candidates(Path(home))
        if env is not None:
            raw_local = _normalize_env_path(_get_env_ci(env, "LOCALAPPDATA"), is_windows=win)
            if raw_local:
                _add_localappdata_candidates(Path(raw_local))
    else:
        active_env: Mapping[str, str] = os.environ if env is None else env
        home_bases: list[Path] = []
        if env is None:
            home_bases.append(Path.home())
        for var in ("HOME", "USERPROFILE"):
            norm = _normalize_env_path(_get_env_ci(active_env, var), is_windows=win)
            if norm:
                home_bases.append(Path(norm))
        for base_home in _dedupe_paths(home_bases, is_windows=win):
            _add_home_candidates(base_home)
        raw_local = _normalize_env_path(_get_env_ci(active_env, "LOCALAPPDATA"), is_windows=win)
        if raw_local:
            _add_localappdata_candidates(Path(raw_local))

    return _dedupe_paths(desktop_dirs, is_windows=win) + _dedupe_paths(cli_dirs, is_windows=win)


def _open_readonly(path: Path) -> sqlite3.Connection:
    # Live WAL files must be visible. With no WAL, immutable avoids creating
    # SQLite's own -wal/-shm files in the provider's directory.
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError("Unavailable metadata file")
    wal, shm = (Path(str(path) + suffix) for suffix in ("-wal", "-shm"))
    if wal.is_symlink() or shm.is_symlink() or (wal.exists() and not shm.is_file()):
        raise ValueError("Unavailable SQLite sidecars")
    uri = path.absolute().as_uri() + "?mode=ro" + ("" if wal.exists() else "&immutable=1")
    conn = sqlite3.connect(uri, uri=True, timeout=_SQLITE_TIMEOUT_SECONDS)
    try:
        conn.execute("PRAGMA query_only = ON")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


def _table_columns(db: sqlite3.Connection, table: str) -> set[str]:
    # Only called with hard-coded allowlisted metadata table names.
    rows = db.execute(f"PRAGMA table_info({table})").fetchall()
    return {row[1] for row in rows if len(row) > 1 and isinstance(row[1], str)}


_Read = Callable[[int, int], bytes]
_Span = tuple[int, int]


def _varint(read: _Read, pos: int, end: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 70, 7):
        if pos >= end:
            break
        chunk = read(pos, 1)
        if not chunk:
            break
        byte = chunk[0]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("Invalid protobuf integer")


def _field(read: _Read, span: _Span | int | None, number: int) -> _Span | int | None:
    """Locate a protobuf field by reading only tags and lengths. Skip bodies by offset."""
    if not isinstance(span, tuple):
        raise ValueError("Expected a nested message")
    pos, end = span
    for _ in range(64):
        if pos >= end or pos >= 8192:
            break
        tag, pos = _varint(read, pos, end)
        field, kind = divmod(tag, 8)
        if kind == 0:
            value, pos = _varint(read, pos, end)
            if field == number:
                return value
        elif kind == 2:
            size, pos = _varint(read, pos, end)
            if pos + size > end:
                raise ValueError("Truncated metadata")
            if field == number:
                return pos, pos + size
            pos += size
        elif kind in (1, 5):
            pos += 8 if kind == 1 else 4
        else:
            raise ValueError("Unsupported wire type")
    return None


def _model(read: _Read, size: int, last_input: int, generation: bool) -> str:
    root = (0, size)
    if generation:
        # Generation field 2 contains the packed indexes of steps it produced.
        # Never borrow a previous turn's model after the user switches models.
        indexes = _field(read, root, 2)
        if not isinstance(indexes, tuple) or not 0 < indexes[1] - indexes[0] <= 512:
            raise ValueError("Missing generation step indexes")
        pos, end = indexes
        while pos < end:
            step, pos = _varint(read, pos, end)
            if step <= last_input:
                raise ValueError("Previous generation")
        planner = _field(read, root, 3)
        if planner is not None:
            name = _field(read, planner, 28)
        elif size <= 8192:
            # The compact representation has no planner field.
            name = _field(read, _field(read, root, 1), 19)
        else:
            raise ValueError("Unknown generation format")
    else:
        step = _field(read, root, 3)
        if not isinstance(step, int) or step < last_input:
            raise ValueError("Previous executor")
        planner = _field(read, _field(read, root, 10), 1)
        name = _field(read, planner, 28)
    if not isinstance(name, tuple) or not 1 <= name[1] - name[0] <= _MAX_MODEL_BYTES:
        raise ValueError("Missing model")
    raw_model = read(name[0], name[1] - name[0])
    family = classify_model_family(raw_model)
    if family not in _TRACKED_FAMILIES:
        raise ValueError("Unknown model")
    return family


def _session_path(directory: Path, sid: str) -> Path:
    if not _UUID.fullmatch(sid):
        raise ValueError("Invalid conversation identifier")
    return directory / "conversations" / f"{sid}.db"


def _session_mtime(directory: Path, sid: str) -> float:
    # The CLI can report the year 0001 until a new turn finishes. Only use
    # per-session file times to check freshness, never to infer a run or model.
    path = _session_path(directory, sid)
    wal = Path(str(path) + "-wal")
    if path.parent.is_symlink() or path.is_symlink() or wal.is_symlink():
        raise ValueError("Unsupported session link")
    return max(path.stat().st_mtime, wal.stat().st_mtime if wal.is_file() else 0)


def _provider(directory: Path, sid: str, last_input: int | None) -> str:
    if last_input is None:
        normalized_input = -1
    elif type(last_input) is not int or last_input < -1:
        raise ValueError("Invalid conversation metadata")
    else:
        normalized_input = last_input
    with closing(_open_readonly(_session_path(directory, sid))) as db:
        db.execute("BEGIN")  # Keep the input index and the metadata read in one snapshot.
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('steps', 'gen_metadata', 'executor_metadata')"
        )}
        if "steps" in tables:
            step_cols = _table_columns(db, "steps")
            if "idx" in step_cols and "step_type" in step_cols:
                # Type 14 denotes user input. Do not select any step payload.
                latest = db.execute("SELECT max(idx) FROM steps WHERE step_type = 14").fetchone()[0]
                if latest is not None:
                    if type(latest) is not int:
                        raise ValueError("Invalid input step")
                    normalized_input = max(normalized_input, latest)
        for table in ("gen_metadata", "executor_metadata"):
            if table not in tables:
                continue
            meta_cols = _table_columns(db, table)
            if "data" not in meta_cols:
                raise ValueError("Unsupported metadata schema")
            order_col = "idx" if "idx" in meta_cols else "rowid"
            row = db.execute(
                f"SELECT rowid, length(data), typeof(data) FROM {table} ORDER BY {order_col} DESC LIMIT 1"
            ).fetchone()
            if not row:
                continue
            rowid, size, kind = row
            if kind != "blob" or not size:
                raise ValueError("Invalid metadata")
            if hasattr(db, "blobopen"):
                with db.blobopen(table, "data", rowid, readonly=True) as blob:
                    return _model(
                        lambda pos, n: blob[pos:pos + n],
                        size,
                        max(0, normalized_input),
                        table == "gen_metadata",
                    )

            # Python 3.10 has no incremental SQLite BLOB API.
            def read(pos: int, n: int) -> bytes:
                return db.execute(
                    f"SELECT substr(data, ?, ?) FROM {table} WHERE rowid = ?",
                    (pos + 1, n, rowid),
                ).fetchone()[0]

            return _model(read, size, max(0, normalized_input), table == "gen_metadata")
    raise ValueError("No current metadata")


def _timestamp(value: Any) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        ts = float(value)
        if not math.isfinite(ts) or ts <= 0:
            raise ValueError("Invalid numeric timestamp")
        return ts / 1000.0 if ts >= 1e12 else ts
    if not isinstance(value, str):
        raise ValueError("Invalid timestamp")
    text = value.strip()
    if not text:
        raise ValueError("Empty timestamp")
    # SQLite's Go timestamps can trim fractional seconds to 1–5 digits.
    # Python 3.10 accepts only 3 or 6.
    text = re.sub(r"\.(\d{1,9})(?=Z|[+-])", lambda m: "." + m[1][:6].ljust(6, "0"), text)
    stamp = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing time zone")
    return stamp.timestamp()


def _parse_killed(value: Any) -> bool:
    if value is None or value is False:
        return False
    if value is True:
        return True
    if type(value) is int:
        if value < 0:
            raise ValueError("Invalid killed flag")
        return value != 0
    raise ValueError("Invalid killed flag")


def _is_zero_timestamp(value: Any) -> bool:
    return value is None or (
        isinstance(value, str) and (not value.strip() or value.strip().startswith("0001-01-01"))
    )


def role_activity_states(
    sample: Mapping[str, Any] | None,
    roles: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Derive deterministic `'running' | 'idle' | 'unknown'` state per family or TriBody role.

    Works on both full `collect_activity()` snapshots and legacy 3-key mocked dicts.
    """
    if not isinstance(sample, Mapping):
        if roles is not None:
            return {role_id: "unknown" for role_id in roles}
        return {family: "unknown" for family in _TRACKED_FAMILIES}

    status = sample.get("status")
    unattributed = sample.get("unattributed", 0)
    sessions = sample.get("sessions")
    active_families: set[str] = set()
    if isinstance(sessions, list):
        for item in sessions:
            if (
                isinstance(item, Mapping)
                and item.get("status") == "running"
                and item.get("role") in _TRACKED_FAMILIES
            ):
                active_families.add(str(item["role"]))

    baseline = "idle" if status == "ok" and not unattributed else "unknown"
    family_states = {
        family: ("running" if family in active_families else baseline)
        for family in _TRACKED_FAMILIES
    }
    if roles is None:
        return family_states
    return {role_id: family_states.get(family, "unknown") for role_id, family in roles.items()}


def collect_activity(
    *,
    home: Path | None = None,
    now_ts: float | None = None,
    fresh_seconds: float = _FRESH_SECONDS,
    env: Mapping[str, str] | None = None,
    is_windows: bool | None = None,
    include_role_states: bool = False,
) -> dict[str, Any]:
    """Return transient provider sessions. The caller handles opt-in and role mapping."""
    if (
        not isinstance(fresh_seconds, (int, float))
        or isinstance(fresh_seconds, bool)
        or not math.isfinite(fresh_seconds)
        or fresh_seconds <= 0
    ):
        raise ValueError("fresh_seconds must be positive")
    now = time.time() if now_ts is None else now_ts
    records: dict[str, tuple[float, Path, int | None]] = {}
    available = partial = False

    for directory in discover_activity_dirs(home=home, env=env, is_windows=is_windows):
        path = directory / "conversation_summaries.db"
        try:
            if not path.exists():
                continue
            with closing(_open_readonly(path)) as db:
                cols = _table_columns(db, "conversation_summaries")
                if "conversation_id" not in cols or "status" not in cols:
                    raise ValueError("Unsupported summary schema")
                time_col = (
                    "last_modified_time"
                    if "last_modified_time" in cols
                    else ("updated_at" if "updated_at" in cols else None)
                )
                if time_col is None:
                    raise ValueError("Missing summary timestamp column")
                killed_expr = "killed" if "killed" in cols else "0"
                step_expr = "last_user_input_step_index" if "last_user_input_step_index" in cols else "-1"
                # Never select title, summary, prompt, or message body columns.
                rows = db.execute(
                    f"SELECT conversation_id, status, {killed_expr}, {time_col}, {step_expr} "
                    f"FROM conversation_summaries WHERE status IS NOT NULL AND status <> '' "
                    f"ORDER BY (UPPER(TRIM(status))='CASCADE_RUN_STATUS_RUNNING') DESC, {time_col} DESC LIMIT 512"
                ).fetchall()
            available = True
        except _ERRORS:
            partial = True
            continue
        for sid, status, killed, modified, last_input in rows:
            if not isinstance(sid, str) or not isinstance(status, str):
                partial = True
                continue
            # The desktop mirrors CLI conversations and can report them as
            # idle mid-turn. The CLI's own index and metadata win on overlap.
            records.pop(sid, None)
            try:
                is_killed = _parse_killed(killed)
            except ValueError:
                partial = True
                continue
            status_norm = status.strip().upper()
            if not status_norm or is_killed or status_norm in _IDLE_STATUSES:
                continue
            running = status_norm in _RUNNING_STATUSES
            try:
                if running and _is_zero_timestamp(modified):
                    updated = _session_mtime(directory, sid)
                else:
                    updated = _timestamp(modified)
            except _ERRORS:
                partial |= running
                continue
            if running:
                records[sid] = (updated, directory, last_input)
            elif now - updated <= fresh_seconds:
                partial = True

    sessions = []
    counts = {"gemini": 0, "claude": 0}
    unknown = 0
    for sid, (updated, directory, last_input) in records.items():
        if not -_FUTURE_SKEW_SECONDS <= now - updated <= fresh_seconds:
            partial = True
            continue
        if len(sessions) + unknown >= _MAX_ACTIVE:
            partial = True
            break
        try:
            role = _provider(directory, sid, last_input)
        except _ERRORS:
            unknown += 1
            continue
        counts[role] += 1
        sessions.append({
            "session_id": f"COL-AG-{role.upper()}-{counts[role]:02d}",
            "role": role,
            "label": f"Antigravity · {role.title()} #{counts[role]}",
            "status": "running",
            "task_id": None,
            "updated_at": dt.datetime.fromtimestamp(updated, dt.timezone.utc).isoformat(timespec="seconds"),
        })
    status = "unavailable" if not available else "partial" if partial or unknown else "ok"
    result: dict[str, Any] = {"sessions": sessions, "unattributed": unknown, "status": status}
    if include_role_states:
        result["role_states"] = role_activity_states(result)
    return result
