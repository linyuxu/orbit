"""Skills and commands an agent in a folder can run, for `/` in the input (editor.md §5).

Claude Code: <folder>/.claude/skills/*/SKILL.md and ~/.claude/skills/*/SKILL.md (name and description from the
front matter), <folder>/.claude/commands/*.md and ~/.claude/commands/*.md. Codex: .agents/skills from the folder
to its Git root, personal skills and legacy CODEX_HOME skills/prompts. Codex skills insert $name; commands use /name.
Orbit's own skills ship in <repo>/plugin/skills (a Claude Code plugin, `--plugin-dir`) and are offered to every harness.
"""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any

from orbit import ROOT


ORBIT_SKILLS = ROOT / "plugin" / "skills"


def _front(text: str) -> dict[str, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*(\n|$)", text, re.S)
    out: dict[str, str] = {}
    if not m:
        return out
    key = None
    for line in m.group(1).splitlines():
        kv = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if kv:
            key = kv.group(1).lower()
            v = kv.group(2).strip()
            out[key] = "" if v in (">", ">-", ">+", "|", "|-", "|+") else v.strip("\"'")  # a folded / literal block
        elif key and line.startswith((" ", "\t")):  # a folded value continues
            out[key] = (out[key] + " " + line.strip()).strip()
    return out


def _first_line(text: str) -> str:
    body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", text, flags=re.S)
    for line in body.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line
    return ""


def _version(p: Path) -> tuple:
    return tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"[.\-]", p.name))


def codex_plugin_skill_dirs(codex_home: Path) -> list[tuple[Path, str, str]]:
    """Enabled Codex plugins, including ones shipped with the desktop app but absent from the CLI cache."""
    try:
        config = tomllib.loads((codex_home / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    marketplaces = config.get("marketplaces") or {}
    out = []
    for key, setting in (config.get("plugins") or {}).items():
        if not isinstance(setting, dict) or setting.get("enabled") is not True or "@" not in key:
            continue
        plugin, marketplace = key.rsplit("@", 1)
        candidates = []
        market = marketplaces.get(marketplace) or {}
        if market.get("source_type") == "local" and market.get("source"):
            root = Path(market["source"]).expanduser()
            candidates.extend((root / "plugins" / plugin, root / plugin))
        cache = codex_home / "plugins" / "cache" / marketplace / plugin
        if cache.is_dir():
            candidates.extend(sorted(cache.iterdir(), key=_version, reverse=True))  # (26.1201.9 < 26.1201.10)
        if marketplace == "openai-bundled":
            candidates.extend(app / "Contents" / "Resources" / "plugins" / marketplace / "plugins" / plugin
                              for app in (Path("/Applications/ChatGPT.app"), Path.home() / "Applications" / "ChatGPT.app",
                                          Path("/Applications/Codex.app")))
        for root in candidates:
            skills = root / "skills"
            if skills.is_dir():
                out.append((skills, "skills", f"plugin:{key}"))
                break
    return out


def _skill_dirs(base: Path, source: str) -> list[dict[str, Any]]:
    out = []
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        f = d / "SKILL.md"
        if not f.is_file():
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")[:8000]
        except OSError:
            continue
        fm = _front(text)
        name = fm.get("name") or d.name
        if source.startswith("plugin:"):
            name = source.removeprefix("plugin:").split("@", 1)[0] + ":" + name
        out.append({"name": name, "description": fm.get("description") or _first_line(text),
                    "kind": "skill", "source": source, "path": str(f)})
    return out


def _commands(base: Path, source: str) -> list[dict[str, Any]]:
    out = []
    if not base.is_dir():
        return out
    for f in sorted(base.rglob("*.md")):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError:
            continue
        name = ":".join(f.relative_to(base).with_suffix("").parts)
        fm = _front(text)
        out.append({"name": name, "description": fm.get("description") or _first_line(text), "kind": "command",
                    "source": source, "path": str(f)})
    return out


def list_skills(cwd: str, harness: str = "claude") -> list[dict[str, Any]]:
    folder = Path(os.path.expanduser(cwd or "~"))
    found: list[dict[str, Any]] = []
    from orbit.desk.session import DRIVERS
    cls = DRIVERS.get(harness)
    for d, kind, source in (cls.skill_dirs(folder) if cls else []):  # the harness's own (in the order it reads them)
        found += _skill_dirs(d, source) if kind == "skills" else _commands(d, source)
    found += _skill_dirs(ORBIT_SKILLS, "orbit")
    seen, out = set(), []
    for s in found:  # the folder's own wins over the user's of the same name
        if s["name"] not in seen:
            seen.add(s["name"])
            orbit_file = ORBIT_SKILLS / s["name"] / "SKILL.md"
            if s["source"] == "user" and orbit_file.is_file() and Path(s["path"]).samefile(orbit_file):
                s["source"] = "orbit"  # `orbit tools install` links this skill into the user's Codex home
            if harness == "codex" and s["kind"] == "skill" and s["source"] != "orbit":
                s["invocation"] = "$" + s["name"]
            out.append(s)
    return out
