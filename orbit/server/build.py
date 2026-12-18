"""A build's additions to Orbit, without editing Orbit's files (Req #55, #73). The contract: docs/build.md.

A build is two folders, by default in this checkout (web/build/, orbit/build/), or $ORBIT_BUILD/web and
$ORBIT_BUILD/server for a build kept outside it:

- web: its *.js and *.css, put in the page (index.html, as served) after Orbit's scripts and before main.js starts
  it, in name order; served at /build/<name>. The page code registers with window.orbit (web/src/ext.js).
- server: its *.py modules (a leading _ skipped), imported in name order when the server is made. A module may define
  register_routes(get, post): get(pattern, fn) / post(pattern, fn) add routes (a regex fullmatched on the path,
  tried after Orbit's own); and on_start(desk), called once the server is made. A module that fails is skipped and
  logged; Orbit goes on.

A route's fn(req) gets req.desk, req.match, req.query (each parameter's first value), req.body (POST: the JSON
object), req.handler; it returns what is sent as JSON (a (value, status) pair for another status), or None once it
answered through req.handler itself. What it raises is answered 500 with the error.
"""

from __future__ import annotations

import importlib.util
import os
import re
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

    def load(self, desk) -> "Build":
        """Import the server modules, take their routes, start them (on_start)."""
        if not self.server.is_dir():
            return self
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
