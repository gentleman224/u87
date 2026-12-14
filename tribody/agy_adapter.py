"""Cross-platform Antigravity CLI (`agy`) adapter, model taxonomy, and safe argv builder.

This module is the single source of truth for:
- Discovering the `agy` CLI across POSIX and Windows (old cmd, PowerShell, Git Bash,
  npm shims, WinGet/Scoop, and standard `%LOCALAPPDATA%` / `%ProgramFiles%` installs)
  while rejecting implicit current-directory lookups.
- Safely wrapping `.cmd`/`.bat` launchers without `shell=True` injection.
- Classifying Gemini vs Antigravity Claude model IDs while guaranteeing standalone
  Codex / OpenAI / GPT and Claude Code are never attributed to Antigravity pools.
- Building safe `list[str]` argv vectors via `build_gemini_argv(model, reviewing, prompt)`
  for `subprocess.run(..., shell=False)` callers.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Mapping, Sequence

# Maximum accepted model identifier length (defensive bound for SQLite/protobuf/CLI input).
_MAX_MODEL_LEN = 128

# Control characters (including NUL, CR, LF) are never valid in model IDs or executable paths.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

# Characters unsafe to pass through Windows cmd.exe when invoking .cmd/.bat wrappers.
_CMD_UNSAFE_RE = re.compile(r'[\r\n\x00&|<>^%!"()]')
_CMD_PATH_UNSAFE_RE = re.compile(r'[\r\n\x00&|<>^%!"]')

# Standalone non-Antigravity providers that must NEVER map into Antigravity pools.
_EXCLUDED_PROVIDER_RE = re.compile(
    r"(?:"
    r"\bclaude[-_ ]+code\b"
    r"|\bcodex\b"
    r"|\bopenai\b"
    r"|\bchatgpt\b"
    r"|\bgpt(?:[-_ .0-9]|$)"
    r"|\bastra(?:[-_ .0-9]|$)"
    r"|\bsol(?:[-_ .0-9]|$)"
    r"|\bo[134](?:[-_ .]|$)"
    r"|^3p[-_]"
    r")",
    re.IGNORECASE,
)

# Provider/namespace prefixes stripped before matching model slugs.
_NAMESPACE_PREFIX_RE = re.compile(
    r"^(?:models/|google/|vertex/|vertexai/|vertex-ai/|antigravity/|anthropic/|model[_-])+",
    re.IGNORECASE,
)

# Gemini model IDs: 2.x/3.x/4.x slugs, display names, and Antigravity codenames.
_GEMINI_PREFIX_RE = re.compile(r"^gemini(?:$|[-_ .0-9/])", re.IGNORECASE)
_GEMINI_CODENAME_RE = re.compile(
    r"^(?:neon|carbon|hydrogen|argon)"
    r"(?:[-_ .]+(?:low|medium|high|xhigh|extra|max|pro|flash|preview|exp|v?\d+(?:\.\d+)*))?$",
    re.IGNORECASE,
)

# Claude model IDs inside Antigravity.
_CLAUDE_PREFIX_RE = re.compile(r"^(?:claude|opus|sonnet|haiku)(?:$|[-_ .0-9/])", re.IGNORECASE)

# Orchestrator forms (Gemini planner by default; Claude planner if explicitly named).
_ORCHESTRATOR_RE = re.compile(r"\borchestrator\b", re.IGNORECASE)
_ORCHESTRATOR_CLAUDE_RE = re.compile(r"\b(?:claude|opus|sonnet|haiku)\b", re.IGNORECASE)
_ORCHESTRATOR_PLANNER_RE = re.compile(
    r"^orchestrator(?:\s*\(\s*(neon|carbon|argon|hydrogen)\s*\))?$",
    re.IGNORECASE,
)

# Strict canonical Gemini CLI model slug check.
_CANONICAL_GEMINI_SLUG_RE = re.compile(r"^gemini(?:-[a-z0-9]+(?:\.[a-z0-9]+)*)+$")

# Safe model characters accepted before normalization (blocks shell/flag metacharacters).
_RAW_GEMINI_MODEL_SAFE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\- ()]{0,127}$")

# Trailing quota window suffix stripped when inspecting usage bucket IDs.
_USAGE_WINDOW_SUFFIX_RE = re.compile(r"[-_](?:5h|hours|weekly|7d)$", re.IGNORECASE)

# Windows drive-letter absolute path (e.g., C:\... or C:/...) or UNC path (\\server\share).
_WIN_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/])")
# Git Bash / MSYS2 drive path (e.g., /c/Users/...).
_MSYS_DRIVE_PATH_RE = re.compile(r"^/([A-Za-z])/(.*)$")

# Windows native & wrapper extensions in strict preference order.
_WIN_NATIVE_NAMES = ("agy.exe",)
_WIN_WRAPPER_NAMES = ("agy.cmd", "agy.bat")
_WIN_ALLOWED_SUFFIXES_ALL = frozenset({".exe", ".cmd", ".bat"})
_WIN_ALLOWED_SUFFIXES_NATIVE = frozenset({".exe"})


def _get_env_ci(env: Mapping[str, str], key: str) -> str | None:
    """Case-insensitive environment lookup for Windows compatibility."""
    if key in env:
        return env[key]
    target = key.lower()
    for k, v in env.items():
        if k.lower() == target:
            return v
    return None


def _is_abs_path(raw: str, *, is_windows: bool) -> bool:
    if not raw:
        return False
    if is_windows:
        if _WIN_ABS_PATH_RE.match(raw):
            return True
        if os.name != "nt" and raw.startswith("/"):
            # Allow POSIX-style synthetic temp paths in cross-platform unit tests.
            return True
        return False
    return raw.startswith("/")


def _normalize_path_entry(raw: str, *, is_windows: bool) -> str:
    cleaned = raw.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
        cleaned = cleaned[1:-1].strip()
    if is_windows:
        match = _MSYS_DRIVE_PATH_RE.match(cleaned)
        if match:
            drive = match.group(1).upper()
            rest = match.group(2).replace("/", "\\")
            cleaned = f"{drive}:\\{rest}"
    return cleaned


def _path_key(path: Path, *, is_windows: bool) -> str:
    try:
        resolved = str(path.resolve())
    except OSError:
        resolved = str(path)
    return resolved.lower() if is_windows else resolved


def _same_dir(a: Path, b: Path, *, is_windows: bool) -> bool:
    return _path_key(a, is_windows=is_windows) == _path_key(b, is_windows=is_windows)


def _is_runnable_file(path: Path, *, is_windows: bool) -> bool:
    try:
        if not path.is_file():
            return False
    except OSError:
        return False
    if is_windows:
        # On real Windows, executable status is determined by extension (.exe/.cmd/.bat),
        # and in simulated Windows tests on POSIX a touched .exe/.cmd may lack +x.
        return True
    return os.access(path, os.X_OK)


def _split_path_entries(env: Mapping[str, str], *, is_windows: bool) -> list[Path]:
    raw_path = _get_env_ci(env, "PATH") or ""
    if is_windows:
        stripped_head = raw_path.strip().strip('"')
        if ";" in raw_path or _WIN_ABS_PATH_RE.match(stripped_head):
            parts = raw_path.split(";")
        elif os.name != "nt" and ":" in raw_path:
            # Simulated Windows tests on POSIX passing colon-separated temp dirs.
            parts = raw_path.split(":")
        else:
            parts = raw_path.split(";")
    else:
        parts = raw_path.split(os.pathsep)
    seen: set[str] = set()
    dirs: list[Path] = []
    for item in parts:
        entry = _normalize_path_entry(item, is_windows=is_windows)
        if not entry or entry in (".", "./", ".\\") or not _is_abs_path(entry, is_windows=is_windows):
            continue
        candidate = Path(entry)
        key = _path_key(candidate, is_windows=is_windows)
        if key not in seen:
            seen.add(key)
            dirs.append(candidate)
    return dirs


def _windows_common_install_dirs(env: Mapping[str, str], *, native_only: bool) -> list[Path]:
    """Return standard Windows Antigravity CLI install directories in priority order."""
    candidates: list[Path] = []
    local_app = _normalize_path_entry(_get_env_ci(env, "LOCALAPPDATA") or "", is_windows=True)
    app_data = _normalize_path_entry(_get_env_ci(env, "APPDATA") or "", is_windows=True)
    prog_files = _normalize_path_entry(_get_env_ci(env, "ProgramFiles") or "", is_windows=True)
    prog_files_x86 = _normalize_path_entry(_get_env_ci(env, "ProgramFiles(x86)") or "", is_windows=True)
    user_profile = _normalize_path_entry(_get_env_ci(env, "USERPROFILE") or "", is_windows=True)

    if local_app and _is_abs_path(local_app, is_windows=True):
        la = Path(local_app)
        candidates.extend([
            la / "agy" / "bin",
            la / "Programs" / "Antigravity" / "bin",
            la / "Programs" / "Antigravity",
            la / "Antigravity" / "bin",
            la / "Antigravity",
            la / "Google" / "Antigravity" / "bin",
            la / "Google" / "Antigravity",
            la / "Microsoft" / "WinGet" / "Links",
        ])
    if prog_files and _is_abs_path(prog_files, is_windows=True):
        pf = Path(prog_files)
        candidates.extend([
            pf / "Antigravity" / "bin",
            pf / "Antigravity",
            pf / "Google" / "Antigravity" / "bin",
            pf / "Google" / "Antigravity",
        ])
    if prog_files_x86 and _is_abs_path(prog_files_x86, is_windows=True):
        pf86 = Path(prog_files_x86)
        candidates.extend([
            pf86 / "Antigravity" / "bin",
            pf86 / "Antigravity",
        ])
    if user_profile and _is_abs_path(user_profile, is_windows=True):
        up = Path(user_profile)
        candidates.extend([
            up / ".antigravity" / "bin",
            up / ".local" / "bin",
            up / "scoop" / "shims",
        ])
    if app_data and _is_abs_path(app_data, is_windows=True):
        ad = Path(app_data)
        candidates.append(ad / "npm")

    if not native_only:
        # For wrapper pass, npm and shim directories are the primary locations.
        prioritized: list[Path] = []
        if app_data and _is_abs_path(app_data, is_windows=True):
            prioritized.append(Path(app_data) / "npm")
        if local_app and _is_abs_path(local_app, is_windows=True):
            prioritized.append(Path(local_app) / "Microsoft" / "WinGet" / "Links")
        if user_profile and _is_abs_path(user_profile, is_windows=True):
            prioritized.append(Path(user_profile) / "scoop" / "shims")
        for extra in candidates:
            if extra not in prioritized:
                prioritized.append(extra)
        return prioritized
    return candidates


def _where_exe_fallback(
    env: Mapping[str, str],
    cwd_path: Path,
    *,
    allow_wrappers: bool,
) -> Path | None:
    """Bounded `where.exe agy` fallback on Windows (filters out implicit CWD hits)."""
    where_bin = shutil.which("where.exe") or shutil.which("where")
    if not where_bin:
        return None
    allowed = _WIN_ALLOWED_SUFFIXES_ALL if allow_wrappers else _WIN_ALLOWED_SUFFIXES_NATIVE
    try:
        proc = subprocess.run(
            [where_bin, "agy"],
            shell=False,
            timeout=2.0,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={k: v for k, v in env.items()},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None

    native_hit: Path | None = None
    wrapper_hit: Path | None = None
    for raw_line in proc.stdout.splitlines():
        line = _normalize_path_entry(raw_line, is_windows=True)
        if not line or not _is_abs_path(line, is_windows=True):
            continue
        candidate = Path(line)
        suffix = candidate.suffix.lower()
        if suffix not in allowed:
            continue
        if _same_dir(candidate.parent, cwd_path, is_windows=True):
            continue
        if not _is_runnable_file(candidate, is_windows=True):
            continue
        if suffix == ".exe" and native_hit is None:
            native_hit = candidate
        elif suffix in (".cmd", ".bat") and wrapper_hit is None:
            wrapper_hit = candidate
    return native_hit or wrapper_hit


def is_windows_batch_script(binary: Path | str) -> bool:
    """Return True if `binary` points to a Windows `.cmd` or `.bat` batch launcher."""
    return Path(str(binary)).suffix.lower() in (".cmd", ".bat")


def find_agy(
    *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    is_windows: bool | None = None,
    allow_wrappers: bool = True,
    allow_where_fallback: bool = True,
) -> Path | None:
    """Locate the Antigravity CLI (`agy`) safely across POSIX and Windows terminals.

    Resolution order:
    1. Explicit `TRIBODY_AGY_BIN` environment override (must be an absolute path;
       never falls back if explicitly set and invalid).
    2. Native executable (`agy.exe` on Windows, `agy` on POSIX) across `PATH`,
       excluding implicit current-directory lookups.
    3. On Windows, native `agy.exe` in common user/system installation locations
       (`%LOCALAPPDATA%`, `%ProgramFiles%`, `%USERPROFILE%`, `%APPDATA%\\npm`)
       to recover from stale old cmd / PowerShell / Git Bash `PATH` environments.
    4. On Windows (when `allow_wrappers=True`), `.cmd`/`.bat` shims in `PATH` and
       common npm/WinGet/Scoop locations.
    5. `shutil.which` (and `where.exe` on Windows when `allow_where_fallback=True`),
       still excluding implicit current-directory hits.
    """
    active_env: Mapping[str, str] = os.environ if env is None else env
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    cwd_path = Path.cwd() if cwd is None else Path(cwd)

    # 1. Explicit override (strict: must be absolute, never falls through on failure).
    raw_override = _get_env_ci(active_env, "TRIBODY_AGY_BIN")
    if raw_override is not None and raw_override.strip():
        override = _normalize_path_entry(raw_override, is_windows=win)
        if _CONTROL_CHARS_RE.search(override) or not _is_abs_path(override, is_windows=win):
            return None
        path = Path(override)
        if win:
            allowed = _WIN_ALLOWED_SUFFIXES_ALL if allow_wrappers else _WIN_ALLOWED_SUFFIXES_NATIVE
            if path.suffix.lower() not in allowed:
                return None
        return path if _is_runnable_file(path, is_windows=win) else None

    path_dirs = _split_path_entries(active_env, is_windows=win)

    def _scan_dirs(dirs: Sequence[Path], names: Sequence[str]) -> Path | None:
        for directory in dirs:
            if _same_dir(directory, cwd_path, is_windows=win):
                continue
            for name in names:
                candidate = directory / name
                if _is_runnable_file(candidate, is_windows=win):
                    return candidate
        return None

    # 2. Native executable in PATH.
    native_names = _WIN_NATIVE_NAMES if win else ("agy",)
    found = _scan_dirs(path_dirs, native_names)
    if found is not None:
        return found

    if win:
        # 3. Standard Windows install directories (native .exe first).
        common_native_dirs = _windows_common_install_dirs(active_env, native_only=True)
        found = _scan_dirs(common_native_dirs, _WIN_NATIVE_NAMES)
        if found is not None:
            return found

        # 4. Batch wrappers (.cmd/.bat) in PATH then common npm/shim dirs.
        if allow_wrappers:
            found = _scan_dirs(path_dirs, _WIN_WRAPPER_NAMES)
            if found is not None:
                return found
            common_wrapper_dirs = _windows_common_install_dirs(active_env, native_only=False)
            found = _scan_dirs(common_wrapper_dirs, _WIN_WRAPPER_NAMES)
            if found is not None:
                return found

    # 5. shutil.which fallback over sanitized PATH (excludes CWD).
    sanitized_path = (";" if win else os.pathsep).join(
        str(d) for d in path_dirs if not _same_dir(d, cwd_path, is_windows=win)
    )
    if sanitized_path:
        which_hit = shutil.which("agy", path=sanitized_path)
        if which_hit:
            candidate = Path(which_hit)
            allowed = _WIN_ALLOWED_SUFFIXES_ALL if allow_wrappers else _WIN_ALLOWED_SUFFIXES_NATIVE
            if (
                _is_abs_path(str(candidate), is_windows=win)
                and not _same_dir(candidate.parent, cwd_path, is_windows=win)
                and (not win or candidate.suffix.lower() in allowed)
                and _is_runnable_file(candidate, is_windows=win)
            ):
                return candidate

    if win and allow_where_fallback:
        return _where_exe_fallback(active_env, cwd_path, allow_wrappers=allow_wrappers)

    return None


def wrap_command_argv(
    binary: Path | str,
    args: Sequence[str],
    *,
    is_windows: bool | None = None,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """Return a `shell=False`-safe argv list, wrapping Windows `.cmd`/`.bat` launchers safely.

    Native binaries (`agy`, `agy.exe`) are returned directly as `[binary, *args]`.
    Windows `.cmd`/`.bat` scripts are wrapped as `[COMSPEC, "/d", "/c", binary, *args]`
    only after verifying neither the script path nor any argument contains cmd.exe
    metacharacters or newlines (preventing BatBadBut / shell injection).
    """
    bin_str = str(binary).strip()
    if not bin_str or _CONTROL_CHARS_RE.search(bin_str):
        raise ValueError("Invalid executable path")
    str_args = [str(a) for a in args]
    for item in str_args:
        if "\x00" in item:
            raise ValueError("Arguments must not contain NUL bytes")

    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if not (win and is_windows_batch_script(bin_str)):
        return [bin_str, *str_args]

    if _CMD_PATH_UNSAFE_RE.search(bin_str):
        raise ValueError("Windows batch wrapper path contains unsafe shell characters")
    for item in str_args:
        if _CMD_UNSAFE_RE.search(item):
            raise ValueError(
                "Cannot safely pass shell metacharacters or newlines to a Windows .cmd/.bat wrapper; "
                "configure TRIBODY_AGY_BIN to point to agy.exe."
            )

    active_env: Mapping[str, str] = os.environ if env is None else env
    raw_comspec = (_get_env_ci(active_env, "COMSPEC") or "").strip()
    comspec = raw_comspec if (raw_comspec and not _CMD_PATH_UNSAFE_RE.search(raw_comspec)) else r"C:\Windows\System32\cmd.exe"
    return [comspec, "/d", "/c", bin_str, *str_args]


def classify_model_family(raw: str | bytes | None) -> str | None:
    """Classify a raw model ID or display name into `'gemini'`, `'claude'`, or `None`.

    Single source of truth shared by `agy_usage.py`, `activity.py`, and `antigravity.py`:
    - Recognizes Gemini 2.x/3.x/4.x slugs & display names, Antigravity codenames
      (`neon`, `carbon`, `hydrogen`, `argon`), and Gemini Orchestrator variants.
    - Recognizes Antigravity Claude models (`claude-*`, `Claude Opus/Sonnet/Haiku`,
      `Orchestrator (Claude|Opus|Sonnet)`).
    - Strictly returns `None` for standalone `claude-code` / `claude code`,
      Codex / OpenAI / GPT (`codex*`, `gpt-*`, `openai/*`, `o1*`/`o3*`/`o4*`,
      `astra*`, `sol*`), raw `3p-*` bucket tokens, and any unrecognized/unsafe strings.
    """
    if raw is None:
        return None
    if isinstance(raw, bytes):
        if not 0 < len(raw) <= _MAX_MODEL_LEN:
            return None
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
    elif isinstance(raw, str):
        text = raw
    else:
        return None

    text = text.strip()
    if not text or len(text) > _MAX_MODEL_LEN or _CONTROL_CHARS_RE.search(text):
        return None

    lower = text.lower()
    if _EXCLUDED_PROVIDER_RE.search(lower):
        return None

    if _ORCHESTRATOR_RE.search(lower):
        if _ORCHESTRATOR_CLAUDE_RE.search(lower):
            return "claude"
        return "gemini"

    stripped = _NAMESPACE_PREFIX_RE.sub("", lower).strip()
    if not stripped:
        return None

    if _GEMINI_PREFIX_RE.match(stripped) or _GEMINI_CODENAME_RE.match(stripped):
        return "gemini"
    if _CLAUDE_PREFIX_RE.match(stripped):
        return "claude"
    return None


# Backwards-friendly alias for callers importing `classify_model`.
classify_model = classify_model_family


def model_pool_for_family(family: str | None) -> str | None:
    """Return Antigravity quota pool name (`'gemini'` or `'claude_gpt'`) for a family."""
    if family == "gemini":
        return "gemini"
    if family == "claude":
        return "claude_gpt"
    return None


def classify_usage_pool(
    bucket_id: str | None = None,
    group_name: str | None = None,
) -> tuple[str, str] | None:
    """Map an `agy usage --json` bucket/group into `(role_key, pool_name)` or `None`.

    Note: Antigravity's `"Claude and GPT models"` (`3p-*`) bucket represents
    Antigravity's internal shared `claude_gpt` pool (mapped to `"claude"`).
    Standalone Codex / OpenAI buckets without Antigravity's `3p-`/`claude` markers
    are never mapped.
    """
    bid = bucket_id.strip().lower() if isinstance(bucket_id, str) else ""
    gname = group_name.strip().lower() if isinstance(group_name, str) else ""

    if bid and not _CONTROL_CHARS_RE.search(bid) and len(bid) <= _MAX_MODEL_LEN:
        if bid.startswith(("3p-", "3p_", "claude-", "claude_")):
            return ("claude", "claude_gpt")
        bid_base = _USAGE_WINDOW_SUFFIX_RE.sub("", bid)
        family = classify_model_family(bid_base) or classify_model_family(bid)
        if family is not None:
            pool = model_pool_for_family(family)
            if pool is not None:
                return (family, pool)

    if gname and not _CONTROL_CHARS_RE.search(gname) and len(gname) <= _MAX_MODEL_LEN:
        if re.search(r"\b(claude|3p|third[- ]party)\b", gname):
            return ("claude", "claude_gpt")
        if re.search(r"\bgemini\b", gname) and not re.search(r"\b(codex|openai)\b", gname):
            return ("gemini", "gemini")
        family = classify_model_family(gname)
        if family is not None:
            pool = model_pool_for_family(family)
            if pool is not None:
                return (family, pool)

    return None


def classify_provider_role(provider: str | None) -> str | None:
    """Map a TriBody role `provider` label to Antigravity's `'gemini'` or `'claude'` pool.

    Standalone Codex / OpenAI / GPT and standalone Claude Code are strictly excluded
    so Codex roles never inherit or infer quota from Antigravity's `claude_gpt` pool.
    """
    if not isinstance(provider, str):
        return None
    name = provider.strip().lower()
    if not name or len(name) > _MAX_MODEL_LEN or _CONTROL_CHARS_RE.search(name):
        return None
    if _EXCLUDED_PROVIDER_RE.search(name):
        return None
    if re.search(r"\b(claude|opus|sonnet|haiku)\b", name):
        return "claude"
    if re.search(r"\b(gemini|antigravity)\b", name):
        return "gemini"
    return classify_model_family(name)


def normalize_gemini_model_id(model: str) -> str:
    """Validate and normalize a Gemini model ID for safe `agy --model=...` invocation.

    Raises `ValueError` for non-string, empty, flag-like (`-...`), unsafe, or non-Gemini
    identifiers (including Claude, Codex, GPT, OpenAI, and unknown models).
    """
    if not isinstance(model, str):
        raise ValueError("model must be a non-empty Gemini model string")
    raw = model.strip()
    if not raw or len(raw) > _MAX_MODEL_LEN:
        raise ValueError("model must be a non-empty Gemini model string")
    if raw.startswith("-") or _CONTROL_CHARS_RE.search(raw):
        raise ValueError(f"Unsafe Gemini model identifier: {raw!r}")
    if not _RAW_GEMINI_MODEL_SAFE_RE.fullmatch(raw):
        raise ValueError(f"Invalid characters in Gemini model identifier: {raw!r}")
    if classify_model_family(raw) != "gemini":
        raise ValueError(f"Model is not a recognized Gemini model: {raw!r}")

    orch_match = _ORCHESTRATOR_PLANNER_RE.fullmatch(raw)
    if orch_match:
        planner = orch_match.group(1)
        if planner:
            return f"Orchestrator ({planner.capitalize()})"
        return "gemini-pro-orchestrator"

    stripped = _NAMESPACE_PREFIX_RE.sub("", raw.lower()).strip()
    if "(" in stripped or ")" in stripped:
        # Allow display-name effort parentheses such as "Gemini 4 Neon (High)" -> "gemini-4-neon-high".
        stripped = re.sub(r"[()]", " ", stripped)
    slug = re.sub(r"[\s_]+", "-", stripped).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    slug = re.sub(r"-extra$", "-xhigh", slug)

    if _GEMINI_CODENAME_RE.fullmatch(slug):
        slug = f"gemini-4-{slug}"

    if not _CANONICAL_GEMINI_SLUG_RE.fullmatch(slug):
        raise ValueError(f"Cannot normalize Gemini model identifier: {raw!r}")
    return slug


def build_gemini_argv(
    model: str,
    reviewing: bool,
    prompt: str,
    *,
    agy_bin: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    is_windows: bool | None = None,
) -> list[str]:
    """Build a safe, `shell=False` argv list for invoking Antigravity CLI with Gemini.

    Parameters
    ----------
    model:
        Gemini model identifier or display name (e.g. `"gemini-4-neon"`,
        `"Gemini 4 Neon (High)"`, `"gemini-3.8-flash"`, `"gemini-pro-orchestrator"`).
        Non-Gemini, empty, or flag-like values raise `ValueError`.
    reviewing:
        Boolean execution mode selector:
        - `True`: read-only review/planning mode (`--mode=plan`)
        - `False`: autonomous headless execution mode (`--mode=auto`)
    prompt:
        Non-empty prompt string passed via `--prompt=<prompt>` (never split as `-p <prompt>`),
        so prompts beginning with `-`, containing newlines, quotes, or shell metacharacters
        cannot be interpreted as CLI flags or shell commands.
    """
    normalized_model = normalize_gemini_model_id(model)
    if not isinstance(reviewing, bool):
        raise ValueError("reviewing must be a bool")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    if "\x00" in prompt:
        raise ValueError("prompt must not contain NUL bytes")

    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if agy_bin is not None:
        bin_str = str(agy_bin).strip()
        if not bin_str or bin_str.startswith("-") or _CONTROL_CHARS_RE.search(bin_str):
            raise ValueError(f"Invalid agy_bin executable path: {agy_bin!r}")
        resolved_bin: str | Path = bin_str
    else:
        found = find_agy(env=env, cwd=cwd, is_windows=win)
        resolved_bin = str(found) if found is not None else ("agy.exe" if win else "agy")

    mode = "plan" if reviewing else "auto"
    cli_args = [
        f"--model={normalized_model}",
        f"--mode={mode}",
        "--disable-slash-commands",
        f"--prompt={prompt}",
    ]
    return wrap_command_argv(resolved_bin, cli_args, is_windows=win, env=env)
