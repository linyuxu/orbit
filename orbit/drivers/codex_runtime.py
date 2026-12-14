"""Detect changes to a long-lived Codex process's MCP runtime, without persisting configuration or secrets."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import tomllib
from pathlib import Path
from xml.parsers.expat import ExpatError


def runtime_stamp(cwd: str, program: list[str]) -> str | None:
    """A digest of MCP/plugin configuration and local entry points. Invalid/in-flight config: don't recycle.
    File identity catches an app update at the same path; model/preferences edits alone need no MCP restart.
    This is read-only: never rewrite paths, discover another app's sockets, or copy desktop credentials."""
    folder = Path(cwd).expanduser().absolute()
    root = next((p for p in (folder, *folder.parents) if (p / ".git").exists()), folder)
    parents = [folder]
    while parents[-1] != root:
        parents.append(parents[-1].parent)
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    configs = [home / "config.toml", *(p / ".codex" / "config.toml" for p in reversed(parents))]
    settings, paths = [], set()

    def add_path(value):
        if isinstance(value, str) and value.startswith(("/", "~/")):
            path = Path(value).expanduser()
            paths.add(path)
            if path.suffix == ".app":
                # A Desktop Computer Use update can replace the binary without touching the bundle root.
                info = path / "Contents" / "Info.plist"
                paths.add(info)
                try:
                    name = plistlib.loads(info.read_bytes()).get("CFBundleExecutable")
                    if isinstance(name, str) and name and Path(name).name == name:
                        paths.add(path / "Contents" / "MacOS" / name)
                except (OSError, ValueError, plistlib.InvalidFileException, AttributeError, ExpatError):
                    pass

    def executable(value):
        if isinstance(value, str):
            add_path(shutil.which(value) or value)

    if program:
        executable(program[0])
        for arg in program[1:]:
            add_path(arg)
    for config in dict.fromkeys(configs):
        try:
            data = tomllib.loads(config.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError):
            return None
        relevant = {k: data[k] for k in ("mcp_servers", "plugins", "marketplaces", "features") if k in data}
        settings.append((str(config), relevant))
        servers = data.get("mcp_servers") or {}
        if not isinstance(servers, dict):
            return None
        for server in servers.values():
            if not isinstance(server, dict) or server.get("enabled") is False:
                continue
            executable(server.get("command"))
            for arg in server.get("args") or []:
                add_path(arg)
            env = server.get("env") or {}
            if not isinstance(env, dict):
                return None
            for key in ("SKY_CUA_SERVICE_PATH", "CODEX_CLI_PATH", "NODE_REPL_NODE_PATH"):
                add_path(env.get(key))
            try:
                services = json.loads(env.get("NODE_REPL_TRUSTED_SERVICES", "{}"))
            except (TypeError, ValueError):
                services = {}
            if isinstance(services, dict):
                for value in services.values():
                    add_path(value)
    files = []
    for path in sorted(paths):
        try:
            stat = path.stat()
            files.append((str(path), str(path.resolve()), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
        except OSError:
            files.append((str(path), None))
    payload = json.dumps((settings, files), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def control_failure(item: dict) -> str:
    """Only known control-transport failures, never arbitrary webpage/tool instructions. No raw output is retained."""
    if item.get("type") not in ("mcpToolCall", "mcp_tool_call", "McpToolCall"):
        return ""
    server = str(item.get("server") or "").lower()
    if not any(name in server for name in ("cua_repl", "node_repl", "computer-use")):
        return ""
    result = item.get("result") or {}
    output = json.dumps({k: item.get(k) for k in ("result", "error")}, ensure_ascii=False).lower()
    # A page can quote an error message. A successful accessibility snapshot is data, not a failed connection.
    if not item.get("error") and not (isinstance(result, dict) and result.get("isError")):
        if "axwebarea" in output or "browser tab:" in output:
            return ""
    if "cannot find module" in output and any(s in output for s in ("browser-service", "sky", "trusted-worker")):
        return "A computer/browser control component could not load."
    # (not "browser access host is unavailable": that host is Codex Desktop's own, never there for a process Orbit
    # runs, and the same call's native app control works; a refresh cannot bring it, and the step did not fail)
    if any(s in output for s in ("native pipe startup failed", "app discovery timed out", "native pipe connection timed out")):
        return "The native computer control service did not connect."
    return ""
