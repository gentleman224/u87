"""Out-of-the-box MCP config generator, safe idempotent installer, and doctor for Codex & Antigravity."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import tomllib
import uuid
from pathlib import Path
from typing import Any

from .config import _atomic_write_json, _replace_with_retry, repo_root, resolve_data_dir

DEFAULT_SERVER_NAME = "3bp"
DEFAULT_STARTUP_TIMEOUT_SEC = 15
DEFAULT_TOOL_TIMEOUT_SEC = 660


def validate_server_name(name: str) -> str:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("server_name must match [A-Za-z0-9_-]{1,64}")
    return name


def default_codex_config_path(*, env: dict[str, str] | None = None, home: Path | None = None) -> Path:
    env_map = os.environ if env is None else env
    codex_home = env_map.get("CODEX_HOME")
    if codex_home and codex_home.strip():
        return Path(codex_home).expanduser().resolve() / "config.toml"
    base = home if home is not None else Path.home()
    return base / ".codex" / "config.toml"


def default_antigravity_config_path(*, home: Path | None = None) -> Path:
    """Official global Antigravity MCP config shared by App, IDE, and agy CLI."""
    base = home if home is not None else Path.home()
    return base / ".gemini" / "config" / "mcp_config.json"


def legacy_antigravity_config_path(*, home: Path | None = None) -> Path:
    """Legacy pre-migration Antigravity MCP config path."""
    base = home if home is not None else Path.home()
    return base / ".gemini" / "antigravity" / "mcp_config.json"


def build_server_spec(
    *,
    client: str,
    data_dir: Path | None = None,
    python_executable: str | None = None,
    source_root: Path | None = None,
    server_name: str = DEFAULT_SERVER_NAME,
    startup_timeout_sec: int = DEFAULT_STARTUP_TIMEOUT_SEC,
    tool_timeout_sec: int = DEFAULT_TOOL_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Build a cross-project reusable stdio server specification for Codex or Antigravity.

    Crucially, this does NOT pin `cwd` to the 3BP repository; instead it sets `PYTHONPATH`
    and `TRIBODY_HOME` in `env` so `python -m tribody mcp` runs inside any user project's
    working directory while sharing a single 3BP state store.
    """
    validate_server_name(server_name)
    if client not in ("codex", "antigravity"):
        raise ValueError("client must be 'codex' or 'antigravity'")

    resolved_root = (source_root or repo_root()).resolve()
    resolved_data = resolve_data_dir(data_dir)
    py_exe = str(Path(python_executable).expanduser()) if python_executable else sys.executable
    caller_role = "executor" if client == "codex" else "hub"

    env_vars = {
        "PYTHONUTF8": "1",
        "PYTHONSAFEPATH": "1",
        "PYTHONPATH": str(resolved_root),
        "TRIBODY_HOME": str(resolved_data),
        "TRIBODY_MCP_CALLER_ROLE": caller_role,
    }
    args = ["-m", "tribody", "mcp"]

    if client == "codex":
        return {
            "name": server_name,
            "client": "codex",
            "command": py_exe,
            "args": args,
            "env": env_vars,
            "enabled": True,
            "startup_timeout_sec": int(startup_timeout_sec),
            "tool_timeout_sec": int(tool_timeout_sec),
        }

    return {
        "name": server_name,
        "client": "antigravity",
        "command": py_exe,
        "args": args,
        "env": env_vars,
        "timeoutSeconds": int(tool_timeout_sec),
    }


def _toml_quote(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\b", "\\b")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\f", "\\f")
        .replace("\r", "\\r")
    )
    return f'"{escaped}"'


def render_codex_toml_block(spec: dict[str, Any]) -> str:
    name = validate_server_name(spec["name"])
    args_str = ", ".join(_toml_quote(str(a)) for a in spec.get("args", []))
    lines = [
        f"[mcp_servers.{name}]",
        f"command = {_toml_quote(str(spec['command']))}",
        f"args = [{args_str}]",
        f"enabled = {'true' if spec.get('enabled', True) else 'false'}",
    ]
    if spec.get("startup_timeout_sec") is not None:
        lines.append(f"startup_timeout_sec = {int(spec['startup_timeout_sec'])}")
    if spec.get("tool_timeout_sec") is not None:
        lines.append(f"tool_timeout_sec = {int(spec['tool_timeout_sec'])}")
    env_map = spec.get("env") or {}
    if env_map:
        lines.append("")
        lines.append(f"[mcp_servers.{name}.env]")
        for key in sorted(env_map):
            lines.append(f"{key} = {_toml_quote(str(env_map[key]))}")
    return "\n".join(lines) + "\n"


def _shell_join(parts: list[str]) -> str:
    if os.name == "nt":
        return " ".join(f'"{p}"' if (" " in p or "\t" in p) else p for p in parts)
    return shlex.join(parts)


def render_codex_cli_command(spec: dict[str, Any]) -> str:
    name = validate_server_name(spec["name"])
    parts = ["codex", "mcp", "add", name]
    for key in sorted(spec.get("env") or {}):
        parts.extend(["--env", f"{key}={spec['env'][key]}"])
    parts.append("--")
    parts.append(str(spec["command"]))
    parts.extend(str(a) for a in spec.get("args", []))
    return _shell_join(parts)


def render_antigravity_cli_command(spec: dict[str, Any]) -> str:
    name = validate_server_name(spec["name"])
    parts = ["agy", "mcp", "add"]
    for key in sorted(spec.get("env") or {}):
        parts.extend(["-e", f"{key}={spec['env'][key]}"])
    parts.append(name)
    parts.append("--")
    parts.append(str(spec["command"]))
    parts.extend(str(a) for a in spec.get("args", []))
    return _shell_join(parts)


def render_antigravity_json_snippet(spec: dict[str, Any]) -> dict[str, Any]:
    name = validate_server_name(spec["name"])
    entry: dict[str, Any] = {
        "command": str(spec["command"]),
        "args": [str(a) for a in spec.get("args", [])],
        "env": {str(k): str(v) for k, v in (spec.get("env") or {}).items()},
    }
    if spec.get("timeoutSeconds") is not None:
        entry["timeoutSeconds"] = int(spec["timeoutSeconds"])
    return {"mcpServers": {name: entry}}


def _same_legacy_server(servers, spec):
    entry = servers.get("tribody")
    return (spec["name"] == DEFAULT_SERVER_NAME and "3bp" not in servers
            and isinstance(entry, dict) and entry.get("command") == spec["command"]
            and entry.get("args") == ["-m", "tribody", "mcp"]
            and entry.get("env") == spec["env"])


def merge_antigravity_json(existing_text: str | None, spec: dict[str, Any]) -> dict[str, Any]:
    """Idempotently merge `mcpServers.<name>` into Antigravity `mcp_config.json`."""
    if existing_text and existing_text.strip():
        parsed = json.loads(existing_text)
        if not isinstance(parsed, dict):
            raise ValueError("Existing Antigravity mcp_config.json root must be a JSON object")
    else:
        parsed = {}

    servers = parsed.get("mcpServers")
    if servers is None:
        servers = {}
        parsed["mcpServers"] = servers
    elif not isinstance(servers, dict):
        raise ValueError("Existing mcpServers field in mcp_config.json must be a JSON object")

    snippet = render_antigravity_json_snippet(spec)
    name = validate_server_name(spec["name"])
    if _same_legacy_server(servers, spec):
        del servers["tribody"]
    servers[name] = snippet["mcpServers"][name]
    return parsed


_TABLE_HEADER_RE = re.compile(r"^\s*(?:\[\[([^\[\]]+)\]\]|\[([^\[\]]+)\])\s*(?:#.*)?$")


def _normalize_table_path(header: str) -> str:
    parts = [part.strip().strip('"').strip("'") for part in header.split(".")]
    return ".".join(p for p in parts if p)


def merge_codex_toml(existing_text: str | None, spec: dict[str, Any]) -> str:
    """Idempotently merge `[mcp_servers.<name>]` into Codex `config.toml`.

    Preserves unrelated tables, array-of-tables (`[[...]]`), keys, and comments,
    removes any previous `[mcp_servers.<name>]` / `[mcp_servers.<name>.*]` sections,
    appends the fresh block, and validates the resulting TOML with stdlib `tomllib`.
    """
    name = validate_server_name(spec["name"])
    target_prefix = f"mcp_servers.{name}"
    block = render_codex_toml_block(spec)

    if existing_text and existing_text.strip():
        # Verify existing file is valid TOML before mutating it.
        servers = tomllib.loads(existing_text).get("mcp_servers", {})
        targets = [target_prefix]
        if _same_legacy_server(servers, spec):
            targets.append("mcp_servers.tribody")
        kept_lines: list[str] = []
        skipping = False
        for line in existing_text.splitlines():
            match = _TABLE_HEADER_RE.match(line)
            if match:
                raw_header = match.group(1) or match.group(2)
                table_path = _normalize_table_path(raw_header)
                skipping = any(table_path == t or table_path.startswith(t + ".") for t in targets)
            if not skipping:
                kept_lines.append(line)
        # Strip trailing blank lines before appending clean block.
        while kept_lines and not kept_lines[-1].strip():
            kept_lines.pop()
        if kept_lines:
            merged = "\n".join(kept_lines) + "\n\n" + block
        else:
            merged = block
    else:
        merged = block

    # Validate merged TOML before returning or writing.
    parsed = tomllib.loads(merged)
    entry = parsed.get("mcp_servers", {}).get(name)
    if not isinstance(entry, dict) or entry.get("command") != str(spec["command"]):
        raise ValueError("Merged Codex TOML failed verification")
    return merged


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        _replace_with_retry(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def install_mcp_config(
    *,
    client: str = "all",
    apply: bool = False,
    data_dir: Path | None = None,
    python_executable: str | None = None,
    source_root: Path | None = None,
    server_name: str = DEFAULT_SERVER_NAME,
    codex_config: Path | None = None,
    agy_config: Path | None = None,
    home: Path | None = None,
) -> dict[str, Any]:
    """Generate (and optionally apply) MCP client configurations for Codex and/or Antigravity."""
    if client not in ("codex", "antigravity", "all"):
        raise ValueError("client must be 'codex', 'antigravity', or 'all'")
    validate_server_name(server_name)

    targets = ["codex", "antigravity"] if client == "all" else [client]
    results: dict[str, Any] = {}
    resolved_data = resolve_data_dir(data_dir)
    resolved_root = (source_root or repo_root()).resolve()

    pending = []
    for target in targets:
        spec = build_server_spec(
            client=target,
            data_dir=resolved_data,
            python_executable=python_executable,
            source_root=resolved_root,
            server_name=server_name,
        )
        if target == "codex":
            cfg_path = (codex_config.expanduser().resolve() if codex_config else default_codex_config_path(home=home))
            existing = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else None
            merged_toml = merge_codex_toml(existing, spec)
            changed = (existing or "") != merged_toml
            written = False
            if apply and changed:
                pending.append((cfg_path, merged_toml))
                written = True
            results["codex"] = {
                "config_path": str(cfg_path),
                "existed": existing is not None,
                "changed": changed,
                "written": written,
                "server_name": server_name,
                "snippet": render_codex_toml_block(spec),
                "cli_command": render_codex_cli_command(spec),
                "spec": spec,
            }
        else:
            cfg_path = (agy_config.expanduser().resolve() if agy_config else default_antigravity_config_path(home=home))
            legacy_path = legacy_antigravity_config_path(home=home)
            existing = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else None
            merged_obj = merge_antigravity_json(existing, spec)
            merged_text = json.dumps(merged_obj, indent=2, ensure_ascii=False) + "\n"
            changed = (existing or "") != merged_text
            written = False
            if apply and changed:
                pending.append((cfg_path, merged_text))
                written = True
            note = None
            if agy_config is None and legacy_path.exists() and legacy_path != cfg_path:
                note = (
                    f"Legacy Antigravity config also detected at {legacy_path}. "
                    "Modern Antigravity (App/IDE/CLI) uses ~/.gemini/config/mcp_config.json; "
                    "pass --agy-config to target another path."
                )
            results["antigravity"] = {
                "config_path": str(cfg_path),
                "existed": existing is not None,
                "changed": changed,
                "written": written,
                "server_name": server_name,
                "snippet": json.dumps(render_antigravity_json_snippet(spec), indent=2, ensure_ascii=False),
                "cli_command": render_antigravity_cli_command(spec),
                "legacy_path_detected": str(legacy_path) if legacy_path.exists() else None,
                "note": note,
                "spec": spec,
            }

    # Parse and validate both clients before modifying either one.
    for path, text in pending:
        _atomic_write_text(path, text)
    return {
        "ok": True,
        "mode": "apply" if apply else "dry_run",
        "server_name": server_name,
        "data_dir": str(resolved_data),
        "source_root": str(resolved_root),
        "clients": results,
    }


def doctor_mcp_install(
    *,
    server_name: str = DEFAULT_SERVER_NAME,
    data_dir: Path | None = None,
    codex_config: Path | None = None,
    agy_config: Path | None = None,
    home: Path | None = None,
) -> dict[str, Any]:
    """Read-only diagnostic checking Codex and Antigravity MCP registration status."""
    validate_server_name(server_name)
    resolved_data = resolve_data_dir(data_dir)
    codex_path = codex_config.expanduser().resolve() if codex_config else default_codex_config_path(home=home)
    agy_path = agy_config.expanduser().resolve() if agy_config else default_antigravity_config_path(home=home)
    legacy_agy_path = legacy_antigravity_config_path(home=home)

    codex_info: dict[str, Any] = {"config_path": str(codex_path), "exists": codex_path.exists(), "configured": False}
    if codex_path.exists():
        try:
            parsed = tomllib.loads(codex_path.read_text(encoding="utf-8"))
            entry = parsed.get("mcp_servers", {}).get(server_name)
            codex_info["valid_toml"] = True
            if isinstance(entry, dict):
                codex_info["configured"] = True
                codex_info["enabled"] = entry.get("enabled", True)
                codex_info["command"] = entry.get("command")
                codex_info["args"] = entry.get("args", [])
        except (OSError, tomllib.TOMLDecodeError) as exc:
            codex_info["valid_toml"] = False
            codex_info["error"] = str(exc)

    agy_info: dict[str, Any] = {
        "config_path": str(agy_path),
        "exists": agy_path.exists(),
        "configured": False,
        "legacy_config_exists": legacy_agy_path.exists(),
    }
    if agy_path.exists():
        try:
            parsed = json.loads(agy_path.read_text(encoding="utf-8"))
            servers = parsed.get("mcpServers", {}) if isinstance(parsed, dict) else {}
            entry = servers.get(server_name) if isinstance(servers, dict) else None
            agy_info["valid_json"] = True
            if isinstance(entry, dict):
                agy_info["configured"] = True
                agy_info["disabled"] = bool(entry.get("disabled", False))
                agy_info["command"] = entry.get("command")
                agy_info["args"] = entry.get("args", [])
        except (OSError, ValueError) as exc:
            agy_info["valid_json"] = False
            agy_info["error"] = str(exc)

    return {
        "ok": True,
        "server_name": server_name,
        "python": sys.executable,
        "data_dir": str(resolved_data),
        "source_root": str(repo_root()),
        "codex": codex_info,
        "antigravity": agy_info,
    }
