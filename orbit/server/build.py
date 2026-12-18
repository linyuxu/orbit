"""A build's additions to Orbit, without editing Orbit's files (Req #55, #73, #75). The contract: builddoc/features/build.md.

A build is two folders, by default in this checkout (web/build/, orbit/build/), or $ORBIT_BUILD/web and
$ORBIT_BUILD/server for a build kept outside it:

- web: its *.js and *.css, put in the page (index.html, as served) after Orbit's scripts and before main.js starts
  it, in name order; served at /build/<name>. The page code registers with window.orbit (web/src/ext.js).
- server: its *.py modules (a leading _ skipped), imported in name order before the Desk is made (prepare). A module
  may define register_drivers(drivers) (its harnesses, in DRIVERS before the saved sessions are restored),
  settings_defaults() (a dict over Orbit's default settings; what the user set still wins), register_routes(get, post)
  (get(pattern, fn) / post(pattern, fn): a regex fullmatched on the path, tried after Orbit's own) and on_start(desk)
  (once the server is made). A module that fails is skipped and logged; Orbit goes on.
- server/requirements.txt: the packages its modules import, installed (uv pip install --target, or pip) into
  <Orbit's home>/build-packages when the file changed, and that folder put on sys.path: outside the checkout's .venv,
  which `uv sync` keeps to Orbit's own lock.

A route's fn(req) gets req.desk, req.match, req.query (each parameter's first value), req.body (POST: the JSON
object), req.handler; it returns what is sent as JSON (a (value, status) pair for another status), or None once it
answered through req.handler itself. What it raises is answered 500 with the error.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from orbit import ROOT

MAIN_TAG = b'<script src="/src/main.js"></script>'


@dataclass
class Req:
    desk: Any
    match: re.Match
    query: dict
    body: dict | None
    handler: Any


class Build:
    def __init__(self, web: Path, server: Path):
        self.web, self.server = web, server
        self.routes: dict[str, list[tuple[re.Pattern, Callable]]] = {"GET": [], "POST": []}
        self.modules: list = []
        self.errors: list[str] = []
        self.prepared = False

    @classmethod
    def here(cls) -> "Build":
        d = os.environ.get("ORBIT_BUILD")
        if d:
            return cls(Path(d).expanduser() / "web", Path(d).expanduser() / "server")
        return cls(ROOT / "web" / "build", ROOT / "orbit" / "build")

    def _err(self, what: str) -> None:
        msg = f"orbit build: {what}: {traceback.format_exc(limit=3).strip().splitlines()[-1]}"
        self.errors.append(msg)
        print(msg, file=sys.stderr, flush=True)

    def packages(self) -> None:
        """Its requirements.txt installed into <home>/build-packages (again when the file changed), put on sys.path."""
        req = self.server / "requirements.txt"
        if not req.is_file():
            return
        from orbit.home import home
        target = home() / "build-packages"
        stamp = target / ".requirements.sha256"
        want = hashlib.sha256(req.read_bytes()).hexdigest()
        try:
            had = stamp.read_text().strip()
        except OSError:
            had = ""
        if had != want:
            uv = shutil.which("uv")
            cmd = ([uv, "pip", "install", "--python", sys.executable] if uv else [sys.executable, "-m", "pip", "install"]) + \
                ["--target", str(target), "-r", str(req)]
            target.mkdir(parents=True, exist_ok=True)
            print(f"orbit build: installing {req} into {target}", file=sys.stderr, flush=True)
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            except (OSError, subprocess.TimeoutExpired) as e:
                r = subprocess.CompletedProcess(cmd, 1, "", str(e))
            if r.returncode == 0:
                stamp.write_text(want)
            else:
                msg = f"orbit build: {req} not installed: {(r.stderr or r.stdout).strip().splitlines()[-1:] or r.returncode}"
                self.errors.append(msg)
                print(msg, file=sys.stderr, flush=True)
        if target.is_dir() and str(target) not in sys.path:
            sys.path.append(str(target))  # (after Orbit's own and the standard library: never in their place)

    def prepare(self) -> "Build":
        """Before the Desk is made: its packages, its modules imported, its harnesses (register_drivers) and default
        settings (settings_defaults) in."""
        if self.prepared:
            return self
        self.prepared = True
        if not self.server.is_dir():
            return self
        self.packages()
        for f in sorted(self.server.glob("*.py")):
            if f.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"orbit_build_{f.stem}_{id(self):x}", f)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
            except Exception:
                self._err(f"{f.name} did not load")
                continue
            self.modules.append(mod)
        from orbit.desk.session import DRIVERS, ORBIT_SETTINGS, SETTINGS
        for mod in self.modules:
            name = Path(mod.__file__).name
            if hasattr(mod, "register_drivers"):
                try:
                    mod.register_drivers(DRIVERS)
                except Exception:
                    self._err(f"{name} register_drivers")
            if hasattr(mod, "settings_defaults"):
                try:
                    d = mod.settings_defaults()
                except Exception:
                    self._err(f"{name} settings_defaults")
                    continue
                for k, v in (d or {}).items():
                    if k in ORBIT_SETTINGS and type(v) is not type(ORBIT_SETTINGS[k]) and not (type(ORBIT_SETTINGS[k]) is float and type(v) is int):
                        self._note(f"{name} settings_defaults: {k} takes a {type(ORBIT_SETTINGS[k]).__name__}")
                        continue
                    SETTINGS[k] = v
        return self

    def _note(self, msg: str) -> None:
        self.errors.append(f"orbit build: {msg}")
        print(f"orbit build: {msg}", file=sys.stderr, flush=True)

    def load(self, desk) -> "Build":
        """Once the server is made: the modules' routes taken, and each started (on_start)."""
        self.prepare()
        for mod in self.modules:
            f = Path(mod.__file__)
            if hasattr(mod, "register_routes"):
                try:
                    mod.register_routes(lambda pat, fn: self.routes["GET"].append((re.compile(pat), fn)),
                                        lambda pat, fn: self.routes["POST"].append((re.compile(pat), fn)))
                except Exception:
                    self._err(f"{f.name} register_routes")
        for mod in self.modules:
            if hasattr(mod, "on_start"):
                try:
                    mod.on_start(desk)
                except Exception:
                    self._err(f"{mod.__file__} on_start")
        return self

    # ------------------------------------------------------------------ the page
    def page_files(self) -> list[str]:
        if not self.web.is_dir():
            return []
        return sorted(f.name for f in self.web.iterdir() if f.is_file() and f.suffix in (".js", ".css"))

    def page(self, html: bytes) -> bytes:
        """index.html with the build's styles (end of <head>) and scripts (before main.js)."""
        names = self.page_files()
        if not names:
            return html
        css = "".join(f'<link rel="stylesheet" href="/build/{n}">\n' for n in names if n.endswith(".css")).encode()
        js = "".join(f'<script src="/build/{n}"></script>\n' for n in names if n.endswith(".js")).encode()
        if css:
            html = html.replace(b"</head>", css + b"</head>", 1)
        if js:
            html = html.replace(MAIN_TAG, js + MAIN_TAG, 1) if MAIN_TAG in html else html.replace(b"</body>", js + b"</body>", 1)
        return html

    def file(self, rel: str) -> Path | None:
        base = self.web.resolve()
        target = (base / rel).resolve()
        return target if str(target).startswith(str(base) + os.sep) and target.is_file() else None

    # ------------------------------------------------------------------ routes
    def route(self, handler, method: str, path: str, query: dict, body: dict | None) -> bool:
        """Answer path with a build's route, if one matches; True when it did."""
        for pat, fn in self.routes.get(method, []):
            m = pat.fullmatch(path)
            if not m:
                continue
            try:
                r = fn(Req(handler.desk, m, {k: v[0] for k, v in query.items()}, body, handler))
            except Exception as e:
                self._err(f"{method} {path}")
                handler._json({"error": f"{type(e).__name__}: {e}"}, 500)
                return True
            if r is not None:
                obj, code = r if isinstance(r, tuple) and len(r) == 2 and isinstance(r[1], int) else (r, 200)
                handler._json(obj, code)
            return True
        return False
