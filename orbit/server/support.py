"""What the routes lean on: uploads, the page log, installed fonts, folder completion, the HTTP server class."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from orbit.services import usage


UPLOAD_MAX = 100 * 1024 * 1024
UPLOAD_RAW_MAX = 4 * 1024 * 1024 * 1024  # a raw upload (a phone's video): the body, streamed to disk (upload_raw)
USAGE = usage.Usage()


LOG_LOCK = threading.Lock()
LOG_MAX = 1 << 20  # page.log rolls over to page.log.1 at 1 MB


def append_log(path: Path, entry: dict) -> None:
    line = json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}, ensure_ascii=False)[:20000]
    with LOG_LOCK:
        try:
            if path.exists() and path.stat().st_size > LOG_MAX:
                os.replace(path, path.with_name(path.name + ".1"))
        except OSError:
            pass
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def save_upload(state: Path, name: str, data_b64: str) -> dict:
    """Write an uploaded file under <state>/uploads/<date>/ and return its path (what the request text carries)."""
    import base64
    try:
        data = base64.b64decode(data_b64, validate=True)
    except ValueError:
        raise ValueError("the file is not base64") from None
    if not data:
        raise ValueError("empty file")
    if len(data) > UPLOAD_MAX:
        raise ValueError(f"too large (more than {UPLOAD_MAX // 1024 // 1024} MB)")
    target = upload_target(state, name)
    target.write_bytes(data)
    return {"path": str(target), "size": len(data)}


def upload_target(state: Path, name: str, default_ext: str = ".png") -> Path:
    """Where an upload goes: <state>/uploads/<date>/<time>-<id>-<its name, made safe>."""
    import uuid
    safe = re.sub(r"[^\w.\-]+", "-", os.path.basename(name)).strip("-.") or "pasted"
    if "." not in safe:
        safe += default_ext
    folder = state / "uploads" / time.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:6]}-{safe}"


def upload_raw(state: Path, name: str, rfile, n: int) -> dict:
    """A raw upload (POST /api/upload/raw?name=: the body is the file, a phone's video say): streamed to disk, a MB at
    a time, without base64 or the whole of it in memory; UPLOAD_RAW_MAX at most. A body cut short leaves nothing."""
    if n <= 0:
        raise ValueError("empty file")
    if n > UPLOAD_RAW_MAX:
        raise ValueError(f"too large (more than {UPLOAD_RAW_MAX // 1024 ** 3} GB)")
    target = upload_target(state, name, ".bin")
    left = n
    try:
        with open(target, "wb") as f:
            while left > 0:
                got = rfile.read(min(left, 1024 * 1024))
                if not got:
                    break
                f.write(got)
                left -= len(got)
        if left:
            raise ValueError(f"the upload stopped after {n - left} of {n} bytes")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return {"path": str(target), "size": n}


_FONTS: list[str] | None = None


def font_families() -> list[str]:
    """Installed font families (macOS NSFontManager through JXA), for Settings → Note font. Cached."""
    global _FONTS
    if _FONTS is None:
        js = ("ObjC.import('AppKit'); var a = $.NSFontManager.sharedFontManager.availableFontFamilies; var out = [];"
              "for (var i = 0; i < a.count; i++) out.push(ObjC.unwrap(a.objectAtIndex(i))); out.join('\\n')")
        try:
            r = subprocess.run(["osascript", "-l", "JavaScript", "-e", js], capture_output=True, text=True, timeout=20)
            names = [n.strip() for n in r.stdout.splitlines() if n.strip() and not n.startswith(".")]
        except (OSError, subprocess.TimeoutExpired):
            names = []
        _FONTS = sorted(set(names), key=str.lower)
    return _FONTS


def complete_dir(q: str) -> list[str]:
    """Folder completions for the New session dialog."""
    q = q or "~/"
    exp = os.path.expanduser(q)
    base, prefix = (exp, "") if exp.endswith("/") else os.path.split(exp)
    try:
        names = sorted(n for n in os.listdir(base or "/") if not n.startswith(".") or prefix.startswith("."))
    except OSError:
        return []
    out = []
    shown_base = q[: len(q) - len(prefix)] if prefix else q
    for n in names:
        if n.lower().startswith(prefix.lower()) and os.path.isdir(os.path.join(base or "/", n)):
            out.append(shown_base + n + "/")
        if len(out) >= 50:
            break
    return out



WEBPDF_MAX = 200 * 1024 * 1024  # bytes of a web PDF passed on, at most
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"


def web_url(url: str) -> str:
    """A web address Orbit fetches (an http(s) one); ValueError otherwise."""
    from urllib.parse import urlparse
    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError("an http(s) address")
    return url


def looks_pdf(url: str) -> bool:
    """A web address that names a PDF by its path (…/x.pdf, arXiv's /pdf/ID): no need to ask the site."""
    from urllib.parse import urlparse
    path = urlparse(url).path.lower()
    return path.endswith(".pdf") or "/pdf/" in path


def web_kind(url: str) -> str:
    """What a web address serves, by its Content-Type (a HEAD, else the first byte); "" when the site does not say."""
    import urllib.request
    web_url(url)
    if looks_pdf(url):
        return "application/pdf"
    for method, headers in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": _UA, **headers})
            with urllib.request.urlopen(req, timeout=8) as r:
                ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ct:
                    return ct
        except Exception:  # noqa: BLE001 - a site that refuses HEAD: the GET; neither: unknown
            continue
    return ""


def choose_folder(prompt: str = "", start: str = "") -> dict:
    """The system's folder picker on this Mac (a folder field's 📁: the page is on this machine): {"path"}, or
    {"path": None} when cancelled; ValueError elsewhere. Blocks until the user picks (at most 10 minutes)."""
    if sys.platform != "darwin":
        raise ValueError("the system's folder picker is macOS's: type the path")
    q = lambda t: '"' + str(t).replace("\\", "\\\\").replace('"', '\\"') + '"'
    cmd = f"POSIX path of (choose folder with prompt {q(prompt or 'Choose a folder')}"
    d = os.path.expanduser(start or "")
    if d and os.path.isdir(d):
        cmd += f" default location (POSIX file {q(d)})"
    cmd += ")"
    try:
        r = subprocess.run(["osascript", "-e", "activate", "-e", cmd], capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return {"path": None}
    if r.returncode != 0:  # (-128: cancelled)
        return {"path": None}
    path = r.stdout.strip()
    return {"path": path.rstrip("/") or "/" if path else None}


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # the listen backlog: 5 by default, and a browser opening a page connects for more at once (resets)

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
            return  # a closed tab or SSE stream, not an error
        super().handle_error(request, client_address)
