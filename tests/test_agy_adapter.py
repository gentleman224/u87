"""Unit tests for tribody.agy_adapter (PATH discovery, model taxonomy, safe argv builder)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tribody.agy_adapter import (
    _normalize_path_entry,
    build_gemini_argv,
    classify_model,
    classify_model_family,
    classify_provider_role,
    classify_usage_pool,
    find_agy,
    is_windows_batch_script,
    model_pool_for_family,
    normalize_gemini_model_id,
    wrap_command_argv,
)


class AgyPathDiscoveryTests(unittest.TestCase):
    def test_windows_prefers_native_exe_over_earlier_cmd_in_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            npm_dir = root / "npm"
            bin_dir = root / "bin"
            cwd_dir = root / "work"
            for d in (npm_dir, bin_dir, cwd_dir):
                d.mkdir()
            (npm_dir / "agy.cmd").write_text("@echo off\n", encoding="utf-8")
            exe = bin_dir / "agy.exe"
            exe.write_bytes(b"MZ")

            env = {"Path": f'"{npm_dir}";{bin_dir}'}
            found = find_agy(env=env, cwd=cwd_dir, is_windows=True, allow_where_fallback=False)
            self.assertEqual(found, exe)

    def test_windows_stale_terminal_path_recovers_from_common_install_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cwd_dir = root / "work"
            cwd_dir.mkdir()
            local_app = root / "LocalAppData"
            prog_files = root / "ProgramFiles"
            user_prof = root / "UserProfile"
            app_data = root / "AppData"

            # 1. %LOCALAPPDATA%\Programs\Antigravity\bin\agy.exe
            local_exe = local_app / "Programs" / "Antigravity" / "bin" / "agy.exe"
            local_exe.parent.mkdir(parents=True)
            local_exe.write_bytes(b"MZ")
            env = {
                "PATH": "",
                "LOCALAPPDATA": str(local_app),
                "ProgramFiles": str(prog_files),
                "USERPROFILE": str(user_prof),
                "APPDATA": str(app_data),
            }
            self.assertEqual(
                find_agy(env=env, cwd=cwd_dir, is_windows=True, allow_where_fallback=False),
                local_exe,
            )

            # 2. Fallback to %ProgramFiles%\Antigravity\bin\agy.exe when LocalAppData absent
            local_exe.unlink()
            pf_exe = prog_files / "Antigravity" / "bin" / "agy.exe"
            pf_exe.parent.mkdir(parents=True)
            pf_exe.write_bytes(b"MZ")
            self.assertEqual(
                find_agy(env=env, cwd=cwd_dir, is_windows=True, allow_where_fallback=False),
                pf_exe,
            )

            # 3. Fallback to %USERPROFILE%\.antigravity\bin\agy.exe
            pf_exe.unlink()
            up_exe = user_prof / ".antigravity" / "bin" / "agy.exe"
            up_exe.parent.mkdir(parents=True)
            up_exe.write_bytes(b"MZ")
            self.assertEqual(
                find_agy(env=env, cwd=cwd_dir, is_windows=True, allow_where_fallback=False),
                up_exe,
            )

            # 4. Fallback to %APPDATA%\npm\agy.cmd when no native .exe exists
            up_exe.unlink()
            npm_cmd = app_data / "npm" / "agy.cmd"
            npm_cmd.parent.mkdir(parents=True)
            npm_cmd.write_text("@echo off\n", encoding="utf-8")
            self.assertEqual(
                find_agy(env=env, cwd=cwd_dir, is_windows=True, allow_where_fallback=False),
                npm_cmd,
            )
            self.assertIsNone(
                find_agy(env=env, cwd=cwd_dir, is_windows=True, allow_wrappers=False, allow_where_fallback=False)
            )

    def test_explicit_override_is_strict_and_never_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cwd_dir = root / "work"
            bin_dir = root / "bin"
            cwd_dir.mkdir()
            bin_dir.mkdir()
            path_exe = bin_dir / "agy.exe"
            path_exe.write_bytes(b"MZ")
            cwd_exe = cwd_dir / "agy.exe"
            cwd_exe.write_bytes(b"MZ")

            # Relative override rejected (must NOT fall back to PATH).
            env_rel = {"TRIBODY_AGY_BIN": ".\\agy.exe", "PATH": str(bin_dir)}
            self.assertIsNone(find_agy(env=env_rel, cwd=cwd_dir, is_windows=True, allow_where_fallback=False))

            # Missing absolute override rejected (must NOT fall back to PATH).
            env_missing = {"TRIBODY_AGY_BIN": str(root / "missing" / "agy.exe"), "PATH": str(bin_dir)}
            self.assertIsNone(find_agy(env=env_missing, cwd=cwd_dir, is_windows=True, allow_where_fallback=False))

            # Explicit override inside CWD is permitted (and handles surrounding quotes).
            env_cwd = {"TRIBODY_AGY_BIN": f'"{cwd_exe}"', "PATH": str(bin_dir)}
            self.assertEqual(
                find_agy(env=env_cwd, cwd=cwd_dir, is_windows=True, allow_where_fallback=False),
                cwd_exe,
            )

    def test_windows_where_fallback_filters_cwd_and_prefers_exe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cwd_dir = root / "cwd"
            alt_dir = root / "alt"
            cwd_dir.mkdir()
            alt_dir.mkdir()
            cwd_exe = cwd_dir / "agy.exe"
            alt_cmd = alt_dir / "agy.cmd"
            alt_exe = alt_dir / "agy.exe"
            cwd_exe.write_bytes(b"MZ")
            alt_cmd.write_text("@echo off\n", encoding="utf-8")
            alt_exe.write_bytes(b"MZ")

            fake_stdout = f"{cwd_exe}\n{alt_cmd}\n{alt_exe}\n"
            with patch("tribody.agy_adapter.shutil.which", side_effect=lambda name, path=None: "where.exe" if "where" in name else None), \
                 patch("tribody.agy_adapter.subprocess.run", return_value=subprocess.CompletedProcess([], 0, fake_stdout)):
                found = find_agy(env={"PATH": ""}, cwd=cwd_dir, is_windows=True, allow_where_fallback=True)
            self.assertEqual(found, alt_exe)

    def test_msys_git_bash_path_normalization(self) -> None:
        self.assertEqual(
            _normalize_path_entry('"/c/Tools/Antigravity/bin"', is_windows=True),
            r"C:\Tools\Antigravity\bin",
        )
        self.assertEqual(
            _normalize_path_entry("/opt/antigravity/bin", is_windows=False),
            "/opt/antigravity/bin",
        )

    def test_wrap_command_argv_native_and_cmd_safety(self) -> None:
        self.assertTrue(is_windows_batch_script(r"C:\Tools\agy.cmd"))
        self.assertTrue(is_windows_batch_script(r"C:\Tools\agy.BAT"))
        self.assertFalse(is_windows_batch_script(r"C:\Tools\agy.exe"))

        # Native binary passed directly.
        self.assertEqual(
            wrap_command_argv(r"C:\Tools\agy.exe", ["usage", "--json"], is_windows=True),
            [r"C:\Tools\agy.exe", "usage", "--json"],
        )

        # Safe .cmd wrapper uses COMSPEC /d /c.
        self.assertEqual(
            wrap_command_argv(
                r"C:\Tools\agy.cmd",
                ["usage", "--json"],
                is_windows=True,
                env={"COMSPEC": r"C:\Windows\System32\cmd.exe"},
            ),
            [r"C:\Windows\System32\cmd.exe", "/d", "/c", r"C:\Tools\agy.cmd", "usage", "--json"],
        )

        # Unsafe cmd.exe metacharacters or newlines must be rejected for .cmd/.bat.
        for payload in ("hello & calc", "a|b", "a>b", "%PATH%", "line1\nline2", 'say "hi"'):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    wrap_command_argv(r"C:\Tools\agy.cmd", [f"--prompt={payload}"], is_windows=True)


class ModelTaxonomyTests(unittest.TestCase):
    def test_gemini_model_id_variants(self) -> None:
        gemini_cases = [
            "gemini-4-neon",
            "gemini-4-neon-xhigh",
            "gemini-4-carbon",
            "gemini-4-hydrogen-high",
            "gemini-4-argon",
            "gemini-3.8-flash",
            "gemini-3.1-pro",
            "gemini-2.5-pro",
            "gemini-2.0-flash",
            "gemini-pro-orchestrator",
            "Gemini 4 Neon",
            "Gemini 4 Carbon (High)",
            "Gemini 4 Hydrogen Extra",
            "models/gemini-2.5-pro",
            "google/gemini-3.1-pro",
            "vertex/gemini-4-neon",
            "MODEL_GEMINI_4_NEON",
            "Orchestrator",
            "Orchestrator (Neon)",
            "Orchestrator (Carbon)",
            "Orchestrator (Argon)",
            "Orchestrator (Hydrogen)",
            "neon",
            "carbon",
            "hydrogen",
            "argon",
            "neon-xhigh",
            b"gemini-4-neon",
            b"MODEL_GEMINI_3_8_FLASH",
        ]
        for raw in gemini_cases:
            with self.subTest(raw=raw):
                self.assertEqual(classify_model_family(raw), "gemini")
                self.assertEqual(classify_model(raw), "gemini")
                self.assertEqual(model_pool_for_family("gemini"), "gemini")

    def test_claude_model_id_variants(self) -> None:
        claude_cases = [
            "claude-opus-5-5",
            "claude-sonnet-5.5",
            "claude-3-7-sonnet",
            "anthropic/claude-opus-4-6",
            "MODEL_CLAUDE_OPUS_5_5",
            "Claude Opus 5.5",
            "Claude Sonnet",
            "opus-5.5",
            "sonnet-4.5",
            "haiku-4",
            "Orchestrator (Claude)",
            "Orchestrator (Opus)",
            b"claude-sonnet",
        ]
        for raw in claude_cases:
            with self.subTest(raw=raw):
                self.assertEqual(classify_model_family(raw), "claude")
                self.assertEqual(model_pool_for_family("claude"), "claude_gpt")

    def test_codex_openai_claude_code_and_unsafe_models_strictly_excluded(self) -> None:
        excluded = [
            None,
            "",
            "   ",
            "other",
            "other-model",
            "codex",
            "codex-cli",
            "openai/codex",
            "openai/gpt-5",
            "gpt-6.3-astra",
            "GPT-6.3 Astra",
            "GPT-6 Sol",
            "gpt-4o",
            "o3-mini",
            "o1-preview",
            "o4-mini",
            "astra63",
            "sol",
            "chatgpt",
            "claude-code",
            "Claude Code",
            "claude_code",
            "3p-5h",
            "3p-weekly",
            "neon-postgres",
            "gemini-4-neon\nmalicious",
            "gemini-4-neon\x00",
            b"\xff\xfe",
            "gemini-" + "a" * 130,
        ]
        for raw in excluded:
            with self.subTest(raw=raw):
                self.assertIsNone(classify_model_family(raw))

    def test_usage_pool_and_provider_role_isolation(self) -> None:
        self.assertEqual(classify_usage_pool("gemini-4-neon-5h", "Gemini Models"), ("gemini", "gemini"))
        self.assertEqual(classify_usage_pool("neon-weekly", ""), ("gemini", "gemini"))
        self.assertEqual(classify_usage_pool("3p-5h", "Claude and GPT models"), ("claude", "claude_gpt"))
        self.assertEqual(classify_usage_pool("claude-weekly", ""), ("claude", "claude_gpt"))
        self.assertIsNone(classify_usage_pool("codex-5h", "Codex CLI"))
        self.assertIsNone(classify_usage_pool("gpt-6.3-5h", "OpenAI"))
        self.assertIsNone(classify_usage_pool("unknown-5h", ""))

        self.assertEqual(classify_provider_role("Gemini"), "gemini")
        self.assertEqual(classify_provider_role("Antigravity"), "gemini")
        self.assertEqual(classify_provider_role("Claude"), "claude")
        self.assertEqual(classify_provider_role("Claude Opus"), "claude")
        for non_agy in ("Codex", "Codex CLI", "OpenAI", "GPT-6.3 Astra", "GPT-6 Sol", "Claude Code", "Other", ""):
            with self.subTest(provider=non_agy):
                self.assertIsNone(classify_provider_role(non_agy))


class BuildGeminiArgvTests(unittest.TestCase):
    def test_reviewing_and_execution_modes_and_normalization(self) -> None:
        argv_review = build_gemini_argv(
            "Gemini 4 Neon (High)",
            True,
            "Audit tribody/agy_adapter.py for edge cases.",
            agy_bin="/usr/local/bin/agy",
            is_windows=False,
        )
        self.assertEqual(
            argv_review,
            [
                "/usr/local/bin/agy",
                "--model=gemini-4-neon-high",
                "--mode=plan",
                "--disable-slash-commands",
                "--prompt=Audit tribody/agy_adapter.py for edge cases.",
            ],
        )

        argv_exec = build_gemini_argv(
            "Gemini 4 Hydrogen Extra",
            False,
            "Write unit tests",
            agy_bin="/usr/local/bin/agy",
            is_windows=False,
        )
        self.assertEqual(
            argv_exec,
            [
                "/usr/local/bin/agy",
                "--model=gemini-4-hydrogen-xhigh",
                "--mode=auto",
                "--disable-slash-commands",
                "--prompt=Write unit tests",
            ],
        )

        self.assertEqual(normalize_gemini_model_id("neon"), "gemini-4-neon")
        self.assertEqual(normalize_gemini_model_id("Orchestrator"), "gemini-pro-orchestrator")
        self.assertEqual(normalize_gemini_model_id("Orchestrator (Neon)"), "Orchestrator (Neon)")
        self.assertEqual(normalize_gemini_model_id("models/gemini-3.8-flash"), "gemini-3.8-flash")

    def test_exact_three_arg_signature_falls_back_cleanly_when_cli_absent(self) -> None:
        with patch("tribody.agy_adapter.find_agy", return_value=None):
            argv = build_gemini_argv("gemini-4-neon", True, "Summarize diff")
        self.assertEqual(argv[0], "agy.exe" if os.name == "nt" else "agy")
        self.assertIn("--model=gemini-4-neon", argv)
        self.assertIn("--mode=plan", argv)
        self.assertEqual(argv[-1], "--prompt=Summarize diff")

    def test_prompt_leading_dashes_slashes_newlines_and_shell_chars_safe_on_native_bin(self) -> None:
        tricky_prompts = [
            "--dangerously-skip-permissions",
            "-p evil",
            "- bullet 1\n- bullet 2",
            "/logout now",
            "Check `uname -a` && $(whoami) | cat; 'quotes' \"double\"",
            "检查中文提示词和特殊符号 $HOME %PATH%",
        ]
        for prompt in tricky_prompts:
            with self.subTest(prompt=prompt):
                argv = build_gemini_argv(
                    "gemini-4-neon",
                    True,
                    prompt,
                    agy_bin="/opt/bin/agy",
                    is_windows=False,
                )
                self.assertEqual(argv[0], "/opt/bin/agy")
                self.assertEqual(argv[-1], f"--prompt={prompt}")
                self.assertFalse(any(tok == "--dangerously-skip-permissions" for tok in argv))

    def test_windows_cmd_wrapper_safely_wraps_clean_prompt_and_blocks_injection(self) -> None:
        safe = build_gemini_argv(
            "gemini-4-neon",
            True,
            "Review adapter tests cleanly",
            agy_bin=r"C:\Tools\agy.cmd",
            is_windows=True,
            env={"COMSPEC": r"C:\Windows\System32\cmd.exe"},
        )
        self.assertEqual(safe[:4], [r"C:\Windows\System32\cmd.exe", "/d", "/c", r"C:\Tools\agy.cmd"])
        self.assertEqual(safe[-1], "--prompt=Review adapter tests cleanly")

        with self.assertRaises(ValueError):
            build_gemini_argv(
                "gemini-4-neon",
                True,
                "Review & calc.exe",
                agy_bin=r"C:\Tools\agy.cmd",
                is_windows=True,
            )

    def test_rejects_invalid_models_reviewing_and_prompts(self) -> None:
        bad_models = [
            "",
            "   ",
            "-m",
            "--model=gemini-4-neon",
            "claude-opus-5-5",
            "gpt-6.3-astra",
            "codex",
            "Orchestrator (Claude)",
            "gemini-4-neon; rm -rf /",
            "gemini-4-neon\n--yolo",
            None,
        ]
        for bad in bad_models:
            with self.subTest(model=bad):
                with self.assertRaises(ValueError):
                    build_gemini_argv(bad, True, "hello", agy_bin="/opt/bin/agy", is_windows=False)

        for bad_rev in ("true", "false", 1, 0, None):
            with self.subTest(reviewing=bad_rev):
                with self.assertRaises(ValueError):
                    build_gemini_argv("gemini-4-neon", bad_rev, "hello", agy_bin="/opt/bin/agy", is_windows=False)

        for bad_prompt in ("", "   \n\t ", "bad\x00prompt", None, 123):
            with self.subTest(prompt=bad_prompt):
                with self.assertRaises(ValueError):
                    build_gemini_argv("gemini-4-neon", True, bad_prompt, agy_bin="/opt/bin/agy", is_windows=False)
