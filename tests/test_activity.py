"""Synthetic Antigravity summaries and executor headers. Never opens the user's data."""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tribody.activity import (
    _model,
    _open_readonly,
    collect_activity,
    discover_activity_dirs,
    role_activity_states,
)

_RUNNING = "CASCADE_RUN_STATUS_RUNNING"
_IDLE = "CASCADE_RUN_STATUS_IDLE"
_ZERO = "0001-01-01 00:00:00+00:00"
_NOW = 1_800_000_000


def _varint(n: int) -> bytes:
    return bytes([n]) if n < 128 else bytes([128 | n & 127]) + _varint(n >> 7)


def _blob(tag: int, body: bytes) -> bytes:
    return _varint(tag * 8 + 2) + _varint(len(body)) + body


def _executor(model: bytes, step: int = 10) -> bytes:
    # A model name also occurs in unrelated configuration. Only 10/1/28 counts.
    planner = _blob(13, b"gemini-unrelated" + bytes(3000)) + _blob(28, model) + _blob(41, bytes(9000))
    return b"\x18" + _varint(step) + _blob(10, _blob(1, planner))


class ActivityTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "用户 #1"
        self.desktop = self.home / ".gemini" / "antigravity"
        self.cli = self.home / ".gemini" / "antigravity-cli"

    def snapshot(self) -> dict:
        return collect_activity(home=self.home, now_ts=_NOW)

    def summary(self, root: Path, *, sid: str = "", status: str = _RUNNING, age: int = 1,
                killed: int = 0, step: int = 2, modified: str | None = None) -> str:
        root.mkdir(parents=True, exist_ok=True)
        sid = sid or str(uuid.uuid4())
        stamp = modified or dt.datetime.fromtimestamp(_NOW - age, dt.timezone.utc).isoformat()
        with closing(sqlite3.connect(root / "conversation_summaries.db")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS conversation_summaries (conversation_id TEXT PRIMARY KEY, "
                       "status, killed, last_modified_time, last_user_input_step_index, title)")
            db.execute("INSERT OR REPLACE INTO conversation_summaries VALUES (?, ?, ?, ?, ?, 'PRIVATE TITLE')",
                       (sid, status, killed, stamp, step))
        return sid

    def session(self, root: Path, sid: str, header: bytes | None, input_step: int = 0) -> Path:
        path = root / "conversations" / f"{sid}.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE executor_metadata (idx INTEGER PRIMARY KEY, data BLOB)")
            db.execute("CREATE TABLE steps (idx INTEGER PRIMARY KEY, step_type INTEGER)")
            db.execute("INSERT INTO steps VALUES (?, 14)", (input_step,))
            if header is not None:
                db.execute("INSERT INTO executor_metadata VALUES (0, ?)", (header,))
        return path

    def test_missing_or_bad_database_is_unavailable(self) -> None:
        self.assertEqual(self.snapshot(), {"sessions": [], "unattributed": 0, "status": "unavailable"})
        self.assertFalse(self.home.exists())
        self.desktop.mkdir(parents=True)
        (self.desktop / "conversation_summaries.db").write_bytes(b"wrong format")
        self.assertEqual(self.snapshot()["status"], "unavailable")
        self.summary(self.cli, status=_IDLE)
        self.assertEqual(self.snapshot()["status"], "partial")

    def test_anonymous_roles_and_cli_authority_over_desktop_mirror(self) -> None:
        first = self.summary(self.desktop)
        self.session(self.desktop, first, _executor(b"gemini-4-example"))
        second = self.summary(self.cli, step=-1, modified="2027-01-15 07:59:59.12345+00:00")
        self.session(self.cli, second, _executor(b"claude-opus-example"))
        self.summary(self.desktop, sid=second, status=_IDLE, age=0)
        before = sorted(self.home.rglob("*"))
        snapshot = self.snapshot()
        self.assertEqual(snapshot["status"], "ok")
        self.assertCountEqual([s["role"] for s in snapshot["sessions"]], ["gemini", "claude"])
        self.assertEqual(sorted(self.home.rglob("*")), before)
        for private in (str(self.home), first, second, "PRIVATE TITLE", "opus-example"):
            self.assertNotIn(private, json.dumps(snapshot, ensure_ascii=False))
        self.summary(self.desktop, sid=second)
        self.assertEqual(len(self.snapshot()["sessions"]), 2)
        self.summary(self.cli, sid=second, status=_IDLE)
        self.summary(self.desktop, sid=first, status=_IDLE)
        self.assertEqual(self.snapshot(), {"sessions": [], "unattributed": 0, "status": "ok"})

    def test_idle_killed_unknown_stale_and_future(self) -> None:
        self.summary(self.desktop, status="")
        self.summary(self.desktop, status=_IDLE, modified=_ZERO)
        self.summary(self.desktop, killed=1)
        self.assertEqual(self.snapshot()["status"], "ok")
        for age in (301, -10):
            sid = self.summary(self.desktop, age=age)
            self.session(self.desktop, sid, _executor(b"claude-opus"))
        self.summary(self.desktop, status="NEW_STATUS")
        self.summary(self.desktop, modified="bad timestamp")
        self.assertEqual(self.snapshot(), {"sessions": [], "unattributed": 0, "status": "partial"})

    def test_missing_unsupported_stale_and_unsafe_models_stay_unattributed(self) -> None:
        self.summary(self.cli, sid="../invalid")
        self.summary(self.cli)
        for data in (None, b"\x80", b"\x18\x01\x52\x7f", _executor(b"other"), _executor(b"claude-old", step=1)):
            self.session(self.cli, self.summary(self.cli), data)
        self.session(self.cli, self.summary(self.cli, step=-1), _executor(b"claude-old"), input_step=12)
        self.assertEqual(self.snapshot(), {"sessions": [], "unattributed": 8, "status": "partial"})

    def test_zero_cli_date_uses_fresh_session_file_only_with_running_signal(self) -> None:
        sid = self.summary(self.cli, modified=_ZERO, step=-1)
        path = self.session(self.cli, sid, None)
        os.utime(path, (_NOW, _NOW))
        self.assertEqual(self.snapshot(), {"sessions": [], "unattributed": 1, "status": "partial"})
        os.utime(path, (_NOW - 600, _NOW - 600))
        self.assertEqual(self.snapshot(), {"sessions": [], "unattributed": 0, "status": "partial"})
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("INSERT INTO executor_metadata VALUES (1, ?)", (_executor(b"claude-sonnet"),))
            db.commit()
            wal = Path(str(path) + "-wal")
            os.utime(path, (_NOW - 600, _NOW - 600))
            os.utime(wal, (_NOW, _NOW))
            self.assertEqual([s["role"] for s in self.snapshot()["sessions"]], ["claude"])
            self.summary(self.cli, sid=sid, status=_IDLE, modified=_ZERO)
            self.assertEqual(self.snapshot()["sessions"], [])

    def test_model_change_visible_in_wal_and_no_previous_turn_fallback(self) -> None:
        sid = self.summary(self.desktop)
        path = self.session(self.desktop, sid, _executor(b"gemini-pro"))
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            self.summary(self.desktop, sid=sid, step=11)
            self.assertEqual(self.snapshot()["unattributed"], 1)
            db.execute("INSERT INTO executor_metadata VALUES (1, ?)", (_executor(b"claude-sonnet", 13),))
            db.commit()
            self.assertEqual(self.snapshot()["sessions"][0]["role"], "claude")
            db.execute("INSERT INTO executor_metadata VALUES (2, ?)", (b"unsupported",))
            db.commit()
            self.assertEqual(self.snapshot()["unattributed"], 1)

    def test_live_generation_uses_current_turn_and_never_reuses_older_metadata(self) -> None:
        sid = self.summary(self.cli, step=-1)
        path = self.session(self.cli, sid, _executor(b"gemini-old", 181), input_step=180)
        indexes = _blob(2, _varint(181) + _varint(182))
        compact = indexes + _blob(1, _blob(19, b"claude-sonnet"))
        expanded = indexes + _blob(3, _blob(28, b"gemini-pro")) + _blob(1, bytes(100000))
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE gen_metadata (idx INTEGER PRIMARY KEY, data BLOB)")
            for i, (payload, role) in enumerate([
                (compact, "claude"),
                (expanded, "gemini"),
                (_blob(2, _varint(179)) + _blob(3, _blob(28, b"claude-old")), None),
                (_blob(2, b"\x80") + _blob(3, _blob(28, b"gemini-example")), None),
                (indexes + _blob(3, _blob(28, b"other-model")), None),
            ]):
                db.execute("INSERT INTO gen_metadata VALUES (?, ?)", (i, payload))
                db.commit()
                result = self.snapshot()
                self.assertEqual([s["role"] for s in result["sessions"]], [role] if role else [])
                self.assertEqual(result["unattributed"], int(role is None))

    def test_generation_skips_payload_and_unrelated_fields_by_offset(self) -> None:
        hidden = b"PRIVATE CONTENT" * 128
        wire = (_blob(2, _varint(3)) + _blob(3, _blob(13, hidden) + _blob(28, b"claude-sonnet"))
                + _blob(1, hidden * 100))
        first = wire.index(hidden)
        last = wire.index(hidden, first + len(hidden))

        def read(offset: int, size: int) -> bytes:
            self.assertTrue(offset + size <= first or first + len(hidden) <= offset < offset + size <= last)
            return wire[offset:offset + size]

        self.assertEqual(_model(read, len(wire), 0, True), "claude")

    def test_modern_gemini_and_claude_model_ids_recognized(self) -> None:
        gemini_models = [
            b"gemini-2.5-flash",
            b"gemini-2.5-pro",
            b"gemini-3.1-pro",
            b"gemini-3.8-flash",
            b"gemini-4-neon",
            b"gemini-4-carbon",
            b"gemini-4-hydrogen",
            b"gemini-4-argon",
            b"gemini-pro-orchestrator",
            b"models/gemini-4-neon",
            b"google/gemini-3.1-pro-high",
            b"vertex/gemini-2.5-flash",
            b"MODEL_GEMINI_4_NEON",
            b"Gemini 4 Neon",
            b"Gemini 4 Neon (High)",
            b"Gemini 4 Carbon",
            b"Gemini 4 Hydrogen",
            b"Orchestrator (Neon)",
            b"orchestrator",
            b"neon",
            b"carbon",
            b"hydrogen",
        ]
        claude_models = [
            b"claude-opus-4-6",
            b"claude-sonnet-4-5",
            b"Claude Opus 4.6",
            b"Claude Sonnet 4.5",
            b"anthropic/claude-opus-4-6",
            b"MODEL_CLAUDE_4_6_OPUS",
            b"Orchestrator (Claude)",
            b"opus-4.6",
            b"sonnet-4.5",
        ]
        for expected, batch in (("gemini", gemini_models), ("claude", claude_models)):
            for raw_model in batch:
                with self.subTest(expected=expected, raw_model=raw_model):
                    wire = _executor(raw_model, step=10)
                    self.assertEqual(_model(lambda pos, n, w=wire: w[pos:pos + n], len(wire), 2, False), expected)
                    gen_wire = _blob(2, _varint(3)) + _blob(3, _blob(28, raw_model))
                    self.assertEqual(
                        _model(lambda pos, n, w=gen_wire: w[pos:pos + n], len(gen_wire), 2, True),
                        expected,
                    )

    def test_codex_openai_gpt_claude_code_and_unsafe_models_never_attributed(self) -> None:
        excluded_models = [
            b"codex",
            b"codex-mini",
            b"gpt-5.3-codex",
            b"gpt-6.3-astra",
            b"gpt-6-sol",
            b"gpt-4o",
            b"openai/gpt-5",
            b"o3-mini",
            b"o4-mini",
            b"claude-code",
            b"Claude Code",
            b"3p-5h",
            b"3p-weekly",
            b"gemini-4-neon\x00spoof",
            b"gemini-4-neon\ninjected",
            b"gemini-" + b"a" * 130,
        ]
        for raw_model in excluded_models:
            with self.subTest(raw_model=raw_model):
                sid = self.summary(self.cli)
                self.session(self.cli, sid, _executor(raw_model))
        snap = self.snapshot()
        self.assertEqual(snap["sessions"], [])
        self.assertEqual(snap["unattributed"], len(excluded_models))
        self.assertEqual(snap["status"], "partial")
        self.assertEqual(role_activity_states(snap), {"gemini": "unknown", "claude": "unknown"})

    def test_busy_to_idle_and_stale_expiration_transitions(self) -> None:
        sid = self.summary(self.desktop, age=5)
        self.session(self.desktop, sid, _executor(b"Gemini 4 Neon"))
        roles = {"hub": "gemini", "advisor": "claude"}

        # Fresh running turn: hub is running, advisor is cleanly idle.
        live = collect_activity(home=self.home, now_ts=_NOW, include_role_states=True)
        self.assertEqual(live["status"], "ok")
        self.assertEqual([s["role"] for s in live["sessions"]], ["gemini"])
        self.assertEqual(live["role_states"], {"gemini": "running", "claude": "idle"})
        self.assertEqual(role_activity_states(live, roles), {"hub": "running", "advisor": "idle"})

        # Exact boundary at 300s is still fresh; at 301s it expires so it never stays stuck running.
        at_boundary = collect_activity(home=self.home, now_ts=_NOW + 295)
        self.assertEqual(len(at_boundary["sessions"]), 1)
        expired = collect_activity(home=self.home, now_ts=_NOW + 296)
        self.assertEqual(expired, {"sessions": [], "unattributed": 0, "status": "partial"})
        self.assertEqual(role_activity_states(expired, roles), {"hub": "unknown", "advisor": "unknown"})

        # Custom shorter freshness window also expires cleanly.
        custom_expired = collect_activity(home=self.home, now_ts=_NOW + 60, fresh_seconds=60)
        self.assertEqual(custom_expired, {"sessions": [], "unattributed": 0, "status": "partial"})
        for bad_fresh in (0, -5, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                collect_activity(home=self.home, now_ts=_NOW, fresh_seconds=bad_fresh)  # type: ignore[arg-type]

        # Terminal / waiting Cascade statuses transition cleanly back to idle (ok, not partial).
        for terminal in (
            "CASCADE_RUN_STATUS_IDLE",
            "CASCADE_RUN_STATUS_COMPLETED",
            "CASCADE_RUN_STATUS_DONE",
            "CASCADE_RUN_STATUS_WAITING_FOR_USER",
            "CASCADE_RUN_STATUS_CANCELLED",
            "CASCADE_RUN_STATUS_ERROR",
        ):
            with self.subTest(terminal=terminal):
                self.summary(self.desktop, sid=sid, status=terminal, age=1)
                done_snap = self.snapshot()
                self.assertEqual(done_snap, {"sessions": [], "unattributed": 0, "status": "ok"})
                self.assertEqual(role_activity_states(done_snap, roles), {"hub": "idle", "advisor": "idle"})

    def test_partial_unattributed_keeps_confirmed_role_running_and_other_unknown(self) -> None:
        gemini_sid = self.summary(self.cli)
        self.session(self.cli, gemini_sid, _executor(b"gemini-4-carbon"))
        codex_sid = self.summary(self.cli)
        self.session(self.cli, codex_sid, _executor(b"gpt-6.3-astra"))

        snap = self.snapshot()
        self.assertEqual(snap["status"], "partial")
        self.assertEqual(snap["unattributed"], 1)
        self.assertEqual([s["role"] for s in snap["sessions"]], ["gemini"])
        self.assertEqual(
            role_activity_states(snap, {"hub": "gemini", "advisor": "claude"}),
            {"hub": "running", "advisor": "unknown"},
        )
        # Legacy 3-key or malformed inputs degrade safely in role_activity_states.
        self.assertEqual(role_activity_states(None, {"hub": "gemini"}), {"hub": "unknown"})
        self.assertEqual(
            role_activity_states({"sessions": [], "status": "ok", "unattributed": 0}),
            {"gemini": "idle", "claude": "idle"},
        )

    def test_windows_userprofile_and_localappdata_path_discovery(self) -> None:
        # Pure Windows drive-letter path discovery and desktop-before-CLI ordering.
        win_dirs = discover_activity_dirs(
            env={
                "userprofile": r'"C:\Profiles\Dev"',
                "localappdata": r"C:\Profiles\Dev\AppData\Local",
                "HOME": "relative/ignored",
            },
            is_windows=True,
        )
        rendered = [str(p).replace("\\", "/") for p in win_dirs]
        self.assertIn("C:/Profiles/Dev/.gemini/antigravity", rendered)
        self.assertIn("C:/Profiles/Dev/.gemini/antigravity-cli", rendered)
        self.assertIn("C:/Profiles/Dev/AppData/Local/Antigravity", rendered)
        self.assertIn("C:/Profiles/Dev/AppData/Local/Antigravity-CLI", rendered)
        self.assertLess(
            rendered.index("C:/Profiles/Dev/.gemini/antigravity"),
            rendered.index("C:/Profiles/Dev/.gemini/antigravity-cli"),
        )
        self.assertLess(
            rendered.index("C:/Profiles/Dev/AppData/Local/Antigravity"),
            rendered.index("C:/Profiles/Dev/AppData/Local/Antigravity-CLI"),
        )
        self.assertFalse(any("relative/ignored" in p for p in rendered))

        # Simulated Windows filesystem layout via USERPROFILE + LOCALAPPDATA env vars.
        with tempfile.TemporaryDirectory() as tmp:
            win_profile = Path(tmp) / "win_profile"
            win_local = win_profile / "AppData" / "Local"
            desktop_root = win_profile / ".gemini" / "antigravity"
            cli_root = win_local / "Antigravity-CLI"
            shared_sid = self.summary(desktop_root, status=_IDLE, age=0)
            self.summary(cli_root, sid=shared_sid, status=_RUNNING, age=2)
            self.session(cli_root, shared_sid, _executor(b"Gemini 4 Hydrogen"))

            snap = collect_activity(
                env={"USERPROFILE": str(win_profile), "LOCALAPPDATA": str(win_local)},
                is_windows=True,
                now_ts=_NOW,
            )
            self.assertEqual(snap["status"], "ok")
            self.assertEqual([s["role"] for s in snap["sessions"]], ["gemini"])

        # Empty explicit env never leaks real host HOME.
        self.assertEqual(
            collect_activity(env={}, now_ts=_NOW),
            {"sessions": [], "unattributed": 0, "status": "unavailable"},
        )

    def test_readonly_lock_and_symlink_safety(self) -> None:
        sid = self.summary(self.desktop)
        session_path = self.session(self.desktop, sid, _executor(b"gemini-4-neon"))

        # _open_readonly enforces PRAGMA query_only = ON and blocks writes.
        with closing(_open_readonly(session_path)) as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("CREATE TABLE forbidden_write (x INTEGER)")

        # Locked summary DB degrades gracefully without raising.
        with patch("tribody.activity._open_readonly", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertEqual(self.snapshot(), {"sessions": [], "unattributed": 0, "status": "unavailable"})

        # Locked summary DB on desktop while CLI DB is readable yields partial.
        cli_sid = self.summary(self.cli)
        self.session(self.cli, cli_sid, _executor(b"claude-opus-4-6"))
        real_open = _open_readonly

        def lock_desktop_only(path: Path) -> sqlite3.Connection:
            if path == self.desktop / "conversation_summaries.db":
                raise sqlite3.OperationalError("database is locked")
            return real_open(path)

        with patch("tribody.activity._open_readonly", side_effect=lock_desktop_only):
            snap = self.snapshot()
            self.assertEqual(snap["status"], "partial")
            self.assertEqual([s["role"] for s in snap["sessions"]], ["claude"])

        # Locked per-session DB degrades that turn to unattributed (partial), not a crash.
        def lock_session_only(path: Path) -> sqlite3.Connection:
            if path == session_path:
                raise sqlite3.OperationalError("database is locked")
            return real_open(path)

        with patch("tribody.activity._open_readonly", side_effect=lock_session_only):
            snap = self.snapshot()
            self.assertEqual(snap["status"], "partial")
            self.assertEqual(snap["unattributed"], 1)
            self.assertEqual([s["role"] for s in snap["sessions"]], ["claude"])

        # Symlinked DB file is rejected cleanly.
        sym_db = self.desktop / "conversations" / f"{uuid.uuid4()}.db"
        try:
            os.symlink(session_path, sym_db)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Unprivileged Windows: keep the rejection assertion on an existing DB.
            with patch.object(Path, "is_symlink", return_value=True), self.assertRaises(ValueError):
                _open_readonly(session_path)
        else:
            self.addCleanup(lambda: sym_db.unlink(missing_ok=True))
            with self.assertRaises(ValueError):
                _open_readonly(sym_db)

        # Orphan -wal without -shm is rejected rather than creating sidecars.
        orphan_wal = Path(str(session_path) + "-wal")
        orphan_wal.write_bytes(b"wal")
        self.addCleanup(lambda: orphan_wal.unlink(missing_ok=True))
        with self.assertRaises(ValueError):
            _open_readonly(session_path)

    def test_schema_variants_numeric_timestamps_and_zero_body_reads(self) -> None:
        # Variant 1: updated_at (epoch ms), omitted killed & last_user_input_step_index, private body columns.
        self.desktop.mkdir(parents=True, exist_ok=True)
        sid = str(uuid.uuid4())
        with closing(sqlite3.connect(self.desktop / "conversation_summaries.db")) as db, db:
            db.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, status TEXT, updated_at INTEGER, "
                "title TEXT, prompt_body TEXT)"
            )
            db.execute(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?, 'SECRET TITLE', 'SECRET PROMPT BODY')",
                (sid, "  cascade_run_status_running  ", (_NOW - 10) * 1000),
            )
        session_path = self.desktop / "conversations" / f"{sid}.db"
        session_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(session_path)) as db, db:
            # Executor table without idx column (orders by rowid DESC), and no steps table.
            db.execute("CREATE TABLE executor_metadata (data BLOB)")
            db.execute("CREATE TABLE messages (body TEXT)")
            db.execute("INSERT INTO messages VALUES ('TOP SECRET CHAT TRANSCRIPT')")
            db.execute("INSERT INTO executor_metadata VALUES (?)", (_executor(b"Gemini 3.1 Pro", step=0),))

        snap = self.snapshot()
        self.assertEqual(snap["status"], "ok")
        self.assertEqual([s["role"] for s in snap["sessions"]], ["gemini"])
        dumped = json.dumps(snap, ensure_ascii=False)
        for secret in ("SECRET TITLE", "SECRET PROMPT BODY", "TOP SECRET CHAT TRANSCRIPT", sid):
            self.assertNotIn(secret, dumped)

        # Variant 2: summary table missing required columns degrades cleanly.
        self.cli.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.cli / "conversation_summaries.db")) as db, db:
            db.execute("CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO conversation_summaries VALUES (?)", (str(uuid.uuid4()),))
        snap_partial = self.snapshot()
        self.assertEqual(snap_partial["status"], "partial")
        self.assertEqual([s["role"] for s in snap_partial["sessions"]], ["gemini"])

        # Variant 3: executor_metadata missing data column stays unattributed cleanly (and epoch seconds work).
        bad_sid = str(uuid.uuid4())
        with closing(sqlite3.connect(self.desktop / "conversation_summaries.db")) as db, db:
            db.execute(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?, 'T', 'P')",
                (bad_sid, _RUNNING, _NOW - 5),
            )
        bad_session = self.desktop / "conversations" / f"{bad_sid}.db"
        with closing(sqlite3.connect(bad_session)) as db, db:
            db.execute("CREATE TABLE executor_metadata (idx INTEGER PRIMARY KEY, payload BLOB)")
            db.execute("INSERT INTO executor_metadata VALUES (0, ?)", (b"anything",))
        snap_bad = self.snapshot()
        self.assertEqual(snap_bad["status"], "partial")
        self.assertEqual(snap_bad["unattributed"], 1)
