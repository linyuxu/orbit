"""The request handler: guards (Host / Origin, the token), then the routes of GET and POST.

The page is read from disk on every request, so ⌘⇧R reloads the UI without a restart.
Requests with a foreign Host or Origin are refused (DNS rebinding, cross-site POSTs)."""

from __future__ import annotations

import json
import mimetypes
import shutil
import tarfile
import os
import re
import subprocess
import sys
import threading
import time
from html import escape as html_escape
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse

from orbit import ROOT
from orbit.desk import MODES, Desk
from orbit.desk.session import DRIVERS, Stopping
from orbit.machines import federation, https, remote
from orbit.server.forward import FILE_ROUTES, Forward
from orbit.server.streams import Streams
from orbit.server.watch import Watch
from orbit.server.support import UPLOAD_MAX, USAGE, WEBPDF_MAX, append_log, choose_folder, complete_dir, font_families, save_upload, web_kind, web_url
from orbit.services import schedule
from orbit.services.shell import open_terminal_app
from orbit.workspace import files, findfiles, notes, skills


WEB = ROOT / "web"
IPA = ROOT / "dist" / "Orbit.ipa"  # the iPhone app, as ios/install.sh --ota packs it: installed from a link, anywhere (Tailscale)
MACAPP = ROOT / "dist" / "Orbit.app"  # the Mac app, as app/build-app.sh builds it: another Mac installs it (Settings → Machines → Mac app…)
APK = ROOT / "dist" / "Orbit.apk"  # the Android app, as android/install.sh builds it (Settings → Machines → Android app…)
mimetypes.add_type("application/vnd.android.package-archive", ".apk")  # (its download: Chrome installs it)
DEFAULT_PORT = 8770


# Orbit's keys in an agent's page in a side tab (see Handler._show_page): web/src/framekeys.js, the one copy (the Mac
# app puts the same into every frame; side.js takes only its keys)
SHOW_KEYS = "<script>" + (WEB / "src" / "framekeys.js").read_text() + "</script>"
# Ask Anywhere in an agent's page (its own origin: Orbit's page cannot reach in): web/src/pageasides.js in the page
# reports a selection and draws the highlights it is sent, by messages (asides.js, its pages' part).
PAGE_ASIDES = "<script>" + (WEB / "src" / "pageasides.js").read_text() + "</script>"

class Handler(Forward, Streams, Watch, BaseHTTPRequestHandler):
    server_version = "orbit"
    desk: Desk
    port: int
    sharing = None  # orbit.server.sharing.Sharing, set by make_server
    build = None  # orbit.server.build.Build: a build's page files and routes, set by make_server
    trust_loopback = True  # tests turn it off to play another machine over 127.0.0.1
    stop_server = None  # stops the server (POST /api/shutdown), set by make_server (and main)

    def log_message(self, fmt, *args):  # quiet: only errors
        if len(args) > 1 and isinstance(args[1], str) and args[1].startswith(("4", "5")):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    # ------------------------------------------------------------------ guards
    def _allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"[::1]:{self.port}"}

    def _guard(self, write: bool) -> bool:
        # From another machine (`orbit serve --remote`): the token decides, the Host header does not (a page that
        # rebinds a DNS name to this address still has no token). Writes from a browser must come from this origin.
        # A request that names another host is another machine's, wherever it comes from: a proxy on this machine
        # (Tailscale in userspace mode, an ssh tunnel, a reverse proxy) hands it over from 127.0.0.1. It needs the
        # token like any other; a page that rebinds a DNS name to 127.0.0.1 has none.
        local_host = self.headers.get("Host", "") in self._allowed_hosts()
        self.from_remote = not (self.trust_loopback and remote.is_loopback(self.client_address[0]) and local_host)
        if self.from_remote and not https.via_https(self.headers):  # from the network, HTTPS only (once it is on)
            to = https.saved_url(self.desk.state_dir)
            if to:
                if self.command in ("GET", "HEAD"):
                    self.send_response(308)
                    self.send_header("Location", to + self.path)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    self._json({"error": f"this server takes requests from other machines over HTTPS: {to}"}, 421)
                return False
        if self.from_remote:
            given = remote.presented(self.headers, urlparse(self.path).query)
            self.push_relay = ""
            if urlparse(self.path).path == "/api/push/relay" and self.command == "POST":  # another machine's relay token
                from orbit.services import push
                self.push_relay = push.of(self.desk).relay_name(given)
            if not self.push_relay and not remote.valid(self.desk.state_dir, given):
                if self.command == "GET" and "text/html" in (self.headers.get("Accept") or ""):
                    self._unpaired_page()  # a browser (a phone) opened the address without its link
                else:
                    self._json({"error": "this server needs its token (on that machine: orbit url)"}, 401)
                return False
            origin = self.headers.get("Origin")
            if write and origin is not None and urlparse(origin).netloc != self.headers.get("Host", ""):
                self._json({"error": "forbidden origin"}, 403)
                return False
            return True
        host = self.headers.get("Host", "")
        if host not in self._allowed_hosts():
            self._json({"error": "forbidden host"}, 403)
            return False
        origin = self.headers.get("Origin")
        if write and origin is not None:
            ok = {f"http://{h}" for h in self._allowed_hosts()} | {"tauri://localhost", "http://tauri.localhost"}
            if origin not in ok:
                self._json({"error": "forbidden origin"}, 403)
                return False
        return True

    # ------------------------------------------------------------------ where a request came from
    def _origin(self, o: Any) -> dict | None:
        """A request's origin as sent ({"label", "url"?, "data"?}: a webhook, a chat that sent it), checked."""
        if not isinstance(o, dict):
            return None
        if o.get("kind") == "aside":  # a question asked in place (web/src/asides.js): in an answer (card) or a file (path)
            a = {"kind": "aside", "id": str(o.get("id") or "")[:40],
                 **{k: str(o.get(k) or "")[:n] for k, n in (("quote", 2000), ("prefix", 80), ("suffix", 80), ("ask", 8000))}}
            if isinstance(o.get("card"), (int, float)) and not isinstance(o["card"], bool) and 0 < o["card"] < 1e9:
                a["card"] = o["card"]  # (a turn the agent took by itself is numbered between requests: 168.504)
            elif isinstance(o.get("path"), str) and o["path"].startswith("/") and len(o["path"]) <= 1000:
                a["path"], a["lines"] = o["path"], str(o.get("lines") or "")[:20]  # (asidefile.py writes the answer there)
                if isinstance(o.get("pdf"), str) and o["pdf"]:  # (asked in a PDF: kept in its notes, that path)
                    a["pdf"], a["page"] = o["pdf"][:1000], int(o.get("page") or 0)
                elif isinstance(o.get("html"), str) and o["html"]:  # (asked in a page: kept in its notes, that path)
                    a["html"] = o["html"][:1000]
            else:
                raise ValueError("origin aside: card (the answer's #) or path (a Markdown file's)")
            if not re.fullmatch(r"[\w-]{1,40}", a["id"]) or not a["quote"].strip():
                raise ValueError("origin aside: id and quote")
            return a
        if o.get("kind") == "schedule":  # sent by a scheduler (another machine's, for a session here): which job, when
            sch = {k: str(o.get(k) or "")[:n] for k, n in (("id", 40), ("name", 200), ("when", 120))}
            return {"kind": "schedule", **sch, **({"watch": True} if o.get("watch") else {})}
        if o.get("kind") == "agent":  # another session's request (orbit-agent send / steer): who, for Orbit; no label
            f = o.get("from") if isinstance(o.get("from"), dict) else {}  # (a label would read as a webhook's on the card)
            who = {k: str(f.get(k) or "")[:n] for k, n in (("sid", 80), ("name", 120), ("machine", 64))}
            return {"kind": "agent", "from": who} if who["sid"] or who["name"] else None
        out: dict[str, Any] = {"label": str(o.get("label") or "")[:80]}
        url = str(o.get("url") or "")
        if url.startswith(("https://", "http://", "slack://")) and len(url) <= 1000:
            out["url"] = url
        if "data" in o:
            data = json.dumps(o["data"])
            if len(data) > 8000:
                raise ValueError("origin.data: 8000 characters of JSON at most")
            out["data"] = o["data"]
        return out if out["label"] else None

    # ------------------------------------------------------------------ helpers
    def _relay(self, b: dict) -> None:
        """POST /api/relay {from, target, text}: the words, if they are the user's own (said in a voice call to `from`,
        or typed there), as a request in `target`, alone (orbit/desk/relay.py has the rules and the trust boundary)."""
        from orbit.desk import relay
        try:
            text = relay.check_text(b.get("text"))
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        src, target = str(b.get("from") or ""), str(b.get("target") or "")
        s = self.desk.sessions.get(src)
        if s is None:
            return self._json({"error": "from: the relaying session (yours: $ORBIT_SESSION)"}, 404)
        if target == src:
            return self._json({"error": "that is this session"}, 400)
        proof = relay.find_proof(self.desk, src, text)
        rem = federation.split(target)
        if rem:  # another machine's session: that server delivers (and looks itself if nothing was found here)
            if not self.desk.federation:
                return self._json({"error": "no other machines here"}, 404)
            body = {"from": src, "from_name": s.name, "from_machine": relay.host(), "target": rem[1], "text": text}
            if proof:
                body.update(proof=proof, client_id=relay.client_id(src, target, text, proof))
            code, r = self.desk.federation.call(rem[0], "POST", "/api/relay/forward", body)
            return self._json(r, code)
        if target not in self.desk.sessions:
            return self._json({"error": "no such session (target)"}, 404)
        if not proof:
            return self._json({"error": relay.NOT_THEIRS}, 403)
        return self._json(relay.deliver(self.desk, target, text, {"sid": src, "name": s.name}, proof))

    def _relay_forward(self, b: dict) -> None:
        """POST /api/relay/forward: a relay from the server of another machine (with this one's token; never this
        machine's own processes, which use /api/relay and its check). Its proof is taken as that server's (marked
        verified_by it); without one, the words must be found here (a call here to that machine's session)."""
        from orbit.desk import relay
        if not self.from_remote:
            return self._json({"error": "only from another machine's server: here, use /api/relay"}, 403)
        try:
            text = relay.check_text(b.get("text"))
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        src, target = str(b.get("from") or "")[:200], str(b.get("target") or "")
        if target not in self.desk.sessions:
            return self._json({"error": "no such session (target)"}, 404)
        machine = str(b.get("from_machine") or "")[:60]
        proof, verified_by = b.get("proof"), ""
        if isinstance(proof, dict) and proof.get("kind") in ("voice", "typed"):
            proof = {k: proof[k] for k in ("kind", "call", "delegation", "card", "at") if k in proof}
            verified_by = machine or "another machine"
        else:
            proof = relay.find_proof(self.desk, src, text)
        if not proof:
            return self._json({"error": relay.NOT_THEIRS}, 403)
        cid = b.get("client_id") if isinstance(b.get("client_id"), str) and b["client_id"].startswith("relay:") else ""
        info = {"sid": src, "name": str(b.get("from_name") or "")[:120], "machine": machine}
        return self._json(relay.deliver(self.desk, target, text, info, proof, verified_by=verified_by, cid=cid))

    def _show_page(self, data: bytes, info: dict | None = None) -> None:
        """An agent's page (/show/<id>), sandboxed: it runs scripts but in its own origin (no Orbit API). Orbit's
        own keys still work in it (⌘⇧O back to the main tab, ⌘W, …): a small script passes them to the page around
        it, which takes only those (side.js); the page's own keys (⌘C, ⌘F, …) stay its own."""
        bridge = SHOW_KEYS.encode()
        if b"/* Orbit: its keys from this side tab */" in data[:8192]:
            bridge = b""  # (another machine's page: its server put it in already; twice would act twice)
        if b"/* Orbit: Ask Anywhere in this page */" not in data[:65536]:  # (the same: another machine's put it in)
            page = json.dumps({"source": (info or {}).get("source") or "", "title": (info or {}).get("title") or ""}).replace("</", "<\\/")
            bridge += f"<script>window.__ORBIT_PAGE__ = {page};</script>".encode() + PAGE_ASIDES.encode()
        m = next((x for x in (re.search(pat, data[:4096], re.I) for pat in (rb"<head[^>]*>", rb"<html[^>]*>", rb"<!doctype[^>]*>")) if x), None)  # (in that order)
        data = data[:m.end()] + bridge + data[m.end():] if m else bridge + data
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-popups allow-forms")
        self.end_headers()
        self.wfile.write(data)

    GZIP_MIN = 32 * 1024  # a JSON answer this big goes gzipped to a client that takes it (a long session's cards: 17 MB → ~2)

    def _gzipped(self, body: bytes) -> bytes:
        """body gzipped, its header sent, when it is big and the client takes gzip (a browser does; another server's
        urllib asks for none); else as it is."""
        if len(body) < self.GZIP_MIN or "gzip" not in (self.headers.get("Accept-Encoding") or ""):
            return body
        import gzip
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        return gzip.compress(body, compresslevel=5)

    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        body = self._gzipped(body)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _dictate(self, q: dict) -> None:
        """POST /api/dictate?sid=&level=: the body is a recording (Content-Type audio/…); → {raw, text, level, ms}. The
        keywords are the session's (its name, folder, recent requests): a session of another machine's gives none."""
        from orbit.services import dictate
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > dictate.MAX_BYTES:
            return self._json({"error": "a recording, 25 MB at most"}, 400)
        audio, left = bytearray(), n
        while left > 0:
            got = self.rfile.read(min(left, 1024 * 1024))
            if not got:
                break
            audio += got
            left -= len(got)
        sid, words = (q.get("sid") or [""])[0], []
        if sid in self.desk.sessions:
            s = self.desk.get(sid)
            recent = [c.get("text") or "" for c in self.desk.cards(sid)[-8:]]
            words = dictate.keywords(s.name, s.cwd, recent)
        words = dictate.words_for(self.desk.state_dir, words)  # (and the speaker's own, learned: Typeless's dictionary)
        level = (q.get("level") or [""])[0] or str(self.desk.settings.get("live_dictate") or "light")
        try:
            return self._json(dictate.dictate(self.desk.state_dir, bytes(audio), self.headers.get("Content-Type") or "", level, words,
                                              via=(q.get("via") or [""])[0][:40]))
        except ValueError as e:
            return self._json({"error": str(e)}, 502 if str(e).startswith("OpenAI") else 400)

    def _place(self, q: dict) -> None:
        """POST /api/files/place?path=&force=: the body (a tar of one file or folder) placed at that path, as cp does
        (transfer.place: a file already there refused unless force=1; modes kept)."""
        import tempfile
        from orbit.workspace import transfer
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > transfer.MAX_PACK:
            return self._json({"error": "a tar body, 20 GB at most"}, 400)
        tmp = tempfile.SpooledTemporaryFile(max_size=transfer.SPOOL)
        left = n
        while left > 0:
            got = self.rfile.read(min(left, 1024 * 1024))
            if not got:
                break
            tmp.write(got)
            left -= len(got)
        tmp.seek(0)
        try:
            r = transfer.place(tmp, q.get("path", [""])[0], force=q.get("force", ["0"])[0] == "1")
        except FileExistsError as e:
            return self._json({"error": str(e)}, 409)
        except (ValueError, OSError, tarfile.TarError) as e:
            return self._json({"error": str(e)}, 400)
        finally:
            tmp.close()
        self._json(r)

    def _unpack(self, q: dict, one: bool = False) -> None:
        """POST /api/files/unpack?dir=&name=&copy=: the body (a tar of one file or folder) into that folder; one (put):
        the body is the file itself (dir may be another machine's)."""
        import tempfile
        from orbit.workspace import transfer
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > transfer.MAX_PACK:
            return self._json({"error": "a tar body, 20 GB at most"}, 400)
        tmp = tempfile.SpooledTemporaryFile(max_size=transfer.SPOOL)
        left = n
        while left > 0:
            got = self.rfile.read(min(left, 1024 * 1024))
            if not got:
                break
            tmp.write(got)
            left -= len(got)
        tmp.seek(0)
        try:
            if one:
                r = transfer.put(self.desk.state_dir, q.get("dir", [""])[0], q.get("name", [""])[0], tmp)
            else:
                r = transfer.unpack(tmp, q.get("dir", [""])[0], q.get("name", [""])[0], copy=q.get("copy", ["1"])[0] != "0")
        except (ValueError, OSError, tarfile.TarError) as e:
            return self._json({"error": str(e)}, 400)
        finally:
            tmp.close()
        self._json(r)

    def _body(self, limit: int = 0) -> dict | None:
        """The JSON object sent ({} when none or not one); with a limit, None (and 413 answered) past it."""
        n = int(self.headers.get("Content-Length") or 0)
        if limit and n > limit:
            left = n if n <= 16 * limit else 0  # (read and dropped, so the client hears the answer; a huge one: cut)
            while left > 0:
                got = self.rfile.read(min(left, 65536))
                if not got:
                    break
                left -= len(got)
            self.close_connection = True
            self._json({"error": f"{n} bytes: a request is {limit} bytes at most"}, 413)
            return None
        if not n:
            return {}
        try:
            v = json.loads(self.rfile.read(n))
        except json.JSONDecodeError:
            return {}
        return v if isinstance(v, dict) else {}

    def _https_status(self, fresh: bool = False) -> dict:
        """HTTPS by Tailscale (machines/https.py), with the URLs that carry this server's token (this machine only)."""
        st = https.status(self.desk.state_dir, self.port, fresh=fresh)
        if st["on"]:
            tok = remote.token(self.desk.state_dir)
            st["open_url"] = f"{st['url']}/?token={tok}"
            st["phone_url"] = f"{st['url']}/m/?token={tok}"
            st["ipad_url"] = f"{st['url']}/?token={tok}"
            st["android_url"] = f"{st['url']}/android/Orbit.apk?token={tok}"  # (the APK: Settings → Machines → Android app…)
            st["android_built"] = APK.is_file()
            st["mac_cmd"] = f"curl -fsSL '{st['url']}/mac/install.sh?token={tok}' | sh"  # (another Mac: the app, connected here)
            st["mac_built"] = sys.platform == "darwin" and (MACAPP / "Contents" / "MacOS").is_dir()
            st["join_url"] = remote.join_url(st["url"], tok)  # (the code another Orbit's phone scans to add this machine)
        return st

    UNPAIRED = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Orbit</title><style>
body { margin:0; min-height:100vh; display:grid; place-items:center; background:#f9f9f8; color:#1d1d1f;
  font:16px/1.5 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif; }
@media (prefers-color-scheme: dark) { body { background:#18191b; color:#ececec; } p { color:#a8a8ad !important; } code { background:#2a2c31 !important; } }
main { max-width:340px; padding:32px 24px; text-align:center; }
img { width:72px; height:72px; border-radius:16px; }
h1 { font-size:21px; margin:16px 0 8px; }
p { color:#6b6b70; margin:0 0 12px; }
code { font:14px ui-monospace,Menlo,Consolas,monospace; background:#eeeeec; padding:1px 5px; border-radius:5px; }
</style></head><body><main><img src="/m/icon-192.png" alt="">
<h1>Orbit on {{HOST}}</h1>
<p>This address needs Orbit's link, once per phone or browser.</p>
<p>On that Mac, open Orbit → <b>Settings → Machines → Phone…</b> (or <b>Tablet…</b>) and scan the code with the Camera.</p>
<p>Without the app there: <code>orbit https status</code> prints the link.</p></main></body></html>"""

    def _unpaired_page(self) -> None:
        host = (self.headers.get("Host") or "").split(":")[0]
        data = self.UNPAIRED.replace("{{HOST}}", html_escape(host.split(".")[0] or "this machine")).encode()
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------ the phone's app (web/m/, a PWA)
    def _mobile_token(self) -> str:
        """The token a page from the network carries (the home-screen app keeps its own storage on iOS: its manifest's
        start_url logs it in); "" on this machine."""
        return remote.presented(self.headers, urlparse(self.path).query) if self.from_remote else ""

    def _token_cookie(self) -> str:
        """The cookie that carries the token a browser presented (the page's fetches, events and images)."""
        return (f"{remote.COOKIE}={remote.presented(self.headers, urlparse(self.path).query)}; "
                "HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000")

    def _mobile_page(self, cookie: bool = False) -> None:
        try:
            html = (WEB / "m" / "index.html").read_text()
        except OSError:
            return self._json({"error": "not found"}, 404)
        tok = self._mobile_token()
        data = html.replace("{{TOKEN_QS}}", ("?token=" + tok) if tok else "").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", self._token_cookie())
        self.end_headers()
        self.wfile.write(data)

    def _mobile_manifest(self, desk: bool = False) -> None:
        """The home-screen app's manifest: the phone's (/m/), or the full page's for an iPad (desk: /, ?app=1)."""
        tok = self._mobile_token()
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(":")[0]
        machine = host.split(".")[0] if host and not host[0].isdigit() and host != "localhost" else "this Mac"
        base = "/" if desk else "/m/"
        start = base + ("?app=1" if desk else "") + (("&" if desk else "?") + f"token={tok}" if tok else "")
        doc = {"name": f"Orbit · {machine}", "short_name": "Orbit", "id": base,
               "start_url": start, "scope": base, "display": "standalone",
               "background_color": "#f9f9f8", "theme_color": "#f9f9f8",
               "icons": [{"src": "/m/icon-192.png", "sizes": "192x192", "type": "image/png"},
                         {"src": "/m/icon-512.png", "sizes": "512x512", "type": "image/png"},
                         {"src": "/m/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"}]}
        data = json.dumps(doc).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/manifest+json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    MAC_INSTALL = r"""#!/bin/sh
# Orbit for this Mac, connected to __BASE__: the app alone (no server here), from that server's build.
# Run as it was given: curl -fsSL '__BASE__/mac/install.sh?token=…' | sh
set -e
BASE='__BASE__'; TOKEN='__TOKEN__'
say() { echo "orbit: $*"; }
[ "$(uname -s)" = Darwin ] || { say "this installs the Mac app (on a Mac)"; exit 1; }
[ "$(uname -m)" = arm64 ] || { say "the app is built for Apple silicon (arm64); this Mac is $(uname -m): open $BASE/?token=… in a browser instead"; exit 1; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
say "downloading the app from $BASE"
curl -fSL --progress-bar -H "Authorization: Bearer $TOKEN" "$BASE/mac/Orbit.zip" -o "$T/Orbit.zip"
if pgrep -xq Orbit; then say "quitting the Orbit that runs"; osascript -e 'tell application "Orbit" to quit' >/dev/null 2>&1 || true; sleep 2; fi
mkdir -p "$HOME/Applications"
rm -rf "$HOME/Applications/Orbit.app"
ditto -x -k "$T/Orbit.zip" "$HOME/Applications"
xattr -dr com.apple.quarantine "$HOME/Applications/Orbit.app" 2>/dev/null || true
# The server it shows: this one (its app.json; Connect to Server… changes it, an empty one is this Mac's own)
CFG="${ORBIT_HOME:-$HOME/.orbit}"; mkdir -p "$CFG"; chmod 700 "$CFG"
osascript -l JavaScript - "$CFG/app.json" "$BASE/?token=$TOKEN" >/dev/null <<'JS'
function run(argv) {
  let o = {};
  try { o = JSON.parse($.NSString.stringWithContentsOfFileEncodingError(argv[0], 4, null).js) || {}; } catch (e) {}
  o.server = argv[1];
  $(JSON.stringify(o, null, 2)).writeToFileAtomicallyEncodingError(argv[0], true, 4, null);
}
JS
chmod 600 "$CFG/app.json"
open "$HOME/Applications/Orbit.app"
say "installed ~/Applications/Orbit.app, connected to $BASE (no server on this Mac). Run this again for a newer build."
"""

    def _mac_app(self, p: str) -> None:
        """The Mac app for another Mac: install.sh (this server's address and token in it) or the app, zipped (ditto,
        again only when the app was built since)."""
        if sys.platform != "darwin" or not (MACAPP / "Contents" / "MacOS").is_dir():
            return self._json({"error": "no Mac app built here: run app/build-app.sh on this Mac"}, 404)
        if p == "/mac/install.sh":
            proto = "https" if https.via_https(self.headers) else "http"
            base = f"{proto}://{self.headers.get('Host')}"
            body = self.MAC_INSTALL.replace("__BASE__", base).replace("__TOKEN__", remote.token(self.desk.state_dir)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/x-shellscript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        z = MACAPP.parent / "Orbit-mac.zip"
        built = max((f.stat().st_mtime for f in (MACAPP / "Contents").rglob("*") if f.is_file()), default=0)
        if not z.is_file() or z.stat().st_mtime < built:
            tmp = z.with_suffix(".tmp.zip")
            r = subprocess.run(["ditto", "-c", "-k", "--keepParent", str(MACAPP), str(tmp)], capture_output=True, text=True)
            if r.returncode != 0:
                return self._json({"error": f"could not pack the app: {r.stderr.strip()}"}, 500)
            os.replace(tmp, z)
        return self._file(z, cache=False, headers={"Content-Type": "application/zip",
                                                   "Content-Disposition": 'attachment; filename="Orbit.zip"'})

    def _web_pdf(self, url: str) -> None:
        """A PDF from the web, passed on as it comes (a site beside, a tab): only a PDF (anything else could run as
        Orbit's page), never sniffed, at most WEBPDF_MAX bytes."""
        import urllib.request
        try:
            web_url(url)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) Orbit", "Accept": "application/pdf,*/*"})
            r = urllib.request.urlopen(req, timeout=20)
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001 - unreachable, refused, an HTTP error
            return self._json({"error": f"could not fetch it: {e}"}, 502)
        with r:
            ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ct != "application/pdf":
                return self._json({"error": f"not a PDF ({ct or 'unknown'})"}, 415)
            n = int(r.headers.get("Content-Length") or 0)
            if n > WEBPDF_MAX:
                return self._json({"error": "too large"}, 413)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Disposition", "inline")
            self.send_header("Cache-Control", "private, max-age=3600")
            if n:
                self.send_header("Content-Length", str(n))
            else:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            sent = 0
            try:
                while sent < WEBPDF_MAX:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    sent += len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _index(self, headers: dict | None = None) -> None:
        """The page, with a build's scripts and styles in it (server/build.py)."""
        html = (WEB / "index.html").read_bytes()
        if self.build:
            html = self.build.page(html)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(html)

    def _file(self, path: Path, cache: bool, headers: dict | None = None) -> None:
        try:
            data = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            self._json({"error": "not found"}, 404)
            return
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # Local and small: always revalidate, so a rebuilt bundle loads on the next ⌘⇧R.
        self.send_header("Cache-Control", "no-cache" if cache else "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------ GET
    MOBILE_PUBLIC = ("/m/icon-192.png", "/m/icon-512.png", "/m/apple-touch-icon.png")

    def do_GET(self):
        path0 = urlparse(self.path).path
        if path0 in self.MOBILE_PUBLIC:  # (fetched by the phone without the cookie: nothing secret)
            return self._file(WEB / "m" / path0[3:], cache=True)
        m = re.fullmatch(r"/vendor/fonts/([\w-]+\.woff2)", path0)
        if m:  # the shipped fonts: a stylesheet's fetch carries no token (the phone's app may have no cookie yet)
            return self._file(WEB / "vendor" / "fonts" / m.group(1), cache=True)
        if not self._guard(write=False):
            return
        u = urlparse(self.path)
        p = u.path
        m = re.fullmatch(r"/api/remote/([a-z0-9_-]+)(/.*)", p)
        if m:
            return self._proxy(m.group(1), m.group(2), u.query)
        if p in FILE_ROUTES:
            q0 = {k: v[0] for k, v in parse_qs(u.query).items()}
            name = federation.machine_in(q0)
            if name:  # a file of another machine (/@NAME/...): that server reads it
                return self._remote_files(name, "GET", p, q0, None)
        m = re.fullmatch(r"/api/shell/(\w[\w-]*~\w+)/stream", p)
        if m:  # another machine's shell: its stream comes through
            name, shid = federation.split(m.group(1))
            return self._proxy(name, f"/api/shell/{shid}/stream", "")
        if p == "/android/version":  # the built APK's version (dist/Orbit.json, android/install.sh): the app updates itself to it
            try:
                return self._json(json.loads(APK.with_suffix(".json").read_text()))
            except (OSError, ValueError):
                return self._json({"versionCode": 0})
        if p in ("/mac/install.sh", "/mac/Orbit.zip"):  # the Mac app for another Mac, connected to this server
            return self._mac_app(p)
        if p == "/android/Orbit.apk":  # the Android app (android/install.sh builds it into dist/): Settings → Machines → Android app…
            if not APK.is_file():
                return self._json({"error": "not built yet: run android/install.sh on the Mac"}, 404)
            return self._file(APK, cache=False, headers={"Content-Disposition": 'attachment; filename="Orbit.apk"'})
        if p in ("/ios/Orbit.ipa", "/ios/manifest.plist"):  # the iPhone app over the air (itms-services: Safari's link,
            if not IPA.is_file():  # no cable, no Wi-Fi in common; its profile names the phone): ios/install.sh --ota
                return self._json({"error": "not packed yet: run ios/install.sh --ota on the Mac"}, 404)
            if p == "/ios/Orbit.ipa":
                return self._file(IPA, cache=False, headers={"Content-Type": "application/octet-stream"})
            meta = json.loads((IPA.parent / "Orbit.ipa.json").read_text())
            base = f"https://{self.headers.get('Host')}"
            tok = remote.token(self.desk.state_dir)
            from xml.sax.saxutils import escape
            body = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>items</key><array><dict>
<key>assets</key><array><dict><key>kind</key><string>software-package</string>
<key>url</key><string>{escape(f"{base}/ios/Orbit.ipa?token={tok}&v={meta.get('built', 0)}")}</string></dict></array>
<key>metadata</key><dict><key>bundle-identifier</key><string>{escape(meta['id'])}</string>
<key>bundle-version</key><string>{escape(meta.get('version', '1'))}</string>
<key>kind</key><string>software</string><key>title</key><string>Orbit</string></dict>
</dict></array></dict></plist>
""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if p == "/ios/install":  # a page with the link (Safari opens itms-services only from a tap)
            from urllib.parse import quote
            tok = remote.token(self.desk.state_dir)
            man = quote(f"https://{self.headers.get('Host')}/ios/manifest.plist?token={tok}", safe="")
            body = (f'<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Orbit for iPhone</title>'
                    f'<body style="font:17px -apple-system;padding:40px 24px;text-align:center">'
                    f'<p><a style="display:inline-block;padding:14px 28px;border-radius:12px;background:#0a84ff;color:#fff;text-decoration:none" '
                    f'href="itms-services://?action=download-manifest&amp;url={man}">Install Orbit</a></p>'
                    f'<p style="color:#888;font-size:14px">Then the Home Screen: it installs over the app there.</p>').encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if p == "/m":  # the phone's app lives under /m/ (its service worker's scope), with the query as it is
            self.send_response(301)
            self.send_header("Location", "/m/" + ("?" + u.query if u.query else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if p == "/m/" and self.from_remote and "token=" in u.query:
            # The phone's link (also its home-screen app's start_url): the page keeps the token itself (the home-screen
            # app has its own storage, where the cookie may not be yet) and takes it out of the address bar.
            return self._mobile_page(cookie=True)
        if p == "/" and self.from_remote and "token=" in u.query and "app=1" in u.query:
            # The iPad's home-screen app (its manifest's start_url): its own storage, so the page comes at once with the
            # cookie (no redirect: as the phone's), and the page takes the token out of the address.
            return self._index(headers={"Set-Cookie": self._token_cookie()})
        if p in ("/", "/index.html", "/m/"):
            if self.from_remote and "token=" in u.query:
                # A browser opened the URL with ?token=: a cookie carries it from now on (also for the page's
                # fetches, events and images), and the token leaves the address bar.
                self.send_response(302)
                self.send_header("Set-Cookie", self._token_cookie())
                rest = urlencode([(k, v) for k, v in parse_qsl(u.query) if k != "token"])
                self.send_header("Location", ("/m/" if p.startswith("/m") else "/") + ("?" + rest if rest else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if p.startswith("/m"):
                return self._mobile_page()
            return self._index()
        if p == "/m/manifest.webmanifest":
            return self._mobile_manifest()
        if p == "/manifest.webmanifest":
            return self._mobile_manifest(desk=True)
        m = re.fullmatch(r"/m/([\w.-]+)", p)
        if m:  # the phone's app (web/m/): its scripts, styles, icons, service worker
            target = WEB / "m" / m.group(1)
            extra = {"Service-Worker-Allowed": "/m/"} if m.group(1) == "sw.js" else None
            return self._file(target, cache=True, headers=extra)
        m = re.fullmatch(r"/build/(.+)", p)
        if m:  # a build's page files (server/build.py)
            target = self.build.file(m.group(1)) if self.build else None
            return self._file(target, cache=False) if target else self._json({"error": "not found"}, 404)
        m = re.fullmatch(r"/(vendor|styles|src)/(.+)", p)
        if m:  # the page's files: vendored libraries, its styles and scripts (read from disk: ⌘⇧R loads edits)
            base = (WEB / m.group(1)).resolve()
            target = (base / m.group(2)).resolve()
            if not str(target).startswith(str(base) + os.sep):
                return self._json({"error": "not found"}, 404)
            return self._file(target, cache=m.group(1) == "vendor")
        m = re.fullmatch(r"/grouppage/([\w-]+(?:~[\w-]+)?)", p)
        if m:  # a group's own page, sandboxed as an agent's page (scripts, no Orbit API); another machine's from there
            fed = federation.split(m.group(1))
            if fed and self.desk.federation:
                st, data = self.desk.federation.raw(fed[0], f"/grouppage/{fed[1]}?" + urlencode({"folder": parse_qs(urlparse(self.path).query).get("folder", [""])[0]}))
                return self._show_page(data) if st == 200 else self._json({"error": "not found"}, 404)
            try:
                info = self.desk.group_page_info(m.group(1), parse_qs(urlparse(self.path).query).get("folder", [""])[0])
            except KeyError:
                return self._json({"error": "no such group"}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            if not info["exists"]:
                return self._json({"error": "no page"}, 404)
            return self._show_page(Path(info["path"]).read_bytes(), {"source": info["path"], "title": info["title"]})
        m = re.fullmatch(r"/show/(\w+)", p)
        if m:
            target = self.desk.show_path(m.group(1))
            if not target:
                return self._json({"error": "not found"}, 404)
            return self._show_page(target.read_bytes(), self.desk.show_info(m.group(1)))
        if p == "/api/ctx":
            return self._json(self.desk.get_ctx())
        if p == "/api/schedules":
            return self._json({"schedules": self.desk.scheduler.list(), "archived": self.desk.scheduler.list_archived(), "now": time.time()})
        m = re.fullmatch(r"/api/schedules/([\w-]+)/journal", p)
        if m:  # a job's journal, also a removed one's (the Schedules cards' Task and journal)
            try:
                return self._json({"text": self.desk.scheduler.journal_text(m.group(1))})
            except KeyError:
                return self._json({"error": "no such schedule"}, 404)
        if p == "/api/files/pack":  # a file or folder of this machine as a tar (another server moving or copying it)
            from orbit.workspace import transfer
            try:
                data = transfer.pack(parse_qs(u.query).get("path", [""])[0])
            except (ValueError, OSError) as e:
                return self._json({"error": str(e)}, 404 if isinstance(e, FileNotFoundError) else 400)
            data.seek(0, 2)
            n = data.tell()
            data.seek(0)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-tar")
            self.send_header("Content-Length", str(n))
            self.end_headers()
            shutil.copyfileobj(data, self.wfile, 1024 * 1024)
            data.close()
            return
        if p == "/api/clipboard/files":  # the files on this Mac's clipboard (Finder's copy): this machine's page only
            if self.from_remote:
                return self._json({"error": "only on the server's own machine"}, 403)
            from orbit.workspace import transfer
            try:
                return self._json(transfer.read_clipboard())
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        if p == "/api/push":  # the phone's notifications: the VAPID public key, the devices, the last sends
            from orbit.services import push
            return self._json(push.of(self.desk).status())
        if p == "/api/version":
            from orbit import __version__
            return self._json({"version": __version__})
        if p == "/api/settings":
            return self._json(self.desk.settings)
        if p == "/api/asides":  # ?path=: which of a file's questions asked in place became requests (asides.js)
            return self._json({"asides": self.desk.asides_in(parse_qs(u.query).get("path", [""])[0])})
        if p == "/api/keys":  # Orbit's own API keys: whether each is set and its last four characters (the phone too:
            # no key in it, only "sk-…abcd"; adding, removing or giving a key's value stays this machine's)
            from orbit.services import keys
            return self._json({"keys": keys.status(self.desk.state_dir)})
        if p == "/api/dictate/dictionary":  # Settings → Voice → Dictation: the words given, learned, corrected; the last
            from orbit.services import dictate  # dictations (heard → written: what goes wrong where)
            return self._json(dictate.overview(self.desk.state_dir))
        if p == "/api/live/preview":  # Settings → Voice: a voice saying hello (made once, then kept; this machine only)
            if self.from_remote:
                return self._json({"error": "only on the server's own machine"}, 403)
            from orbit.services.live import preview as live_preview
            voice = (parse_qs(u.query).get("voice") or [""])[0]
            try:
                f = live_preview.preview(self.desk.state_dir, self.desk.settings, voice)
            except PermissionError as e:
                return self._json({"error": str(e), "need": "gemini-key" if "Gemini" in str(e) else "openai-key"}, 400)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except (RuntimeError, OSError) as e:
                return self._json({"error": f"no preview: {e}"}, 502)
            return self._file(f, cache=True)
        if p == "/api/live/options":  # Settings → Voice: what each setting may be
            from orbit.services.live import config as live_config
            return self._json({"voices": [{"name": v, "about": a} for v, a in live_config.VOICES],
                               "languages": live_config.LANGUAGES, "models": live_config.MODELS,
                               "wake": live_config.WAKE, "prompt_max": live_config.PROMPT_MAX})
        if p == "/api/live/usage":  # what the voice calls cost: this month, and the balance left if the user gave one
            from orbit.services.live import usage as live_usage
            return self._json(live_usage.summary(self.desk.state_dir, self.desk.settings))
        m = re.fullmatch(r"/api/live/watch/(call-[0-9a-f]+)/down", p)
        if m:  # the watch's call: the voice's audio and the call's events, as frames (server/watch.py)
            return self._watch_down(m.group(1))
        if p == "/api/live":  # the voice call: phase, bound session, transcript so far (any client with the token: the phone)
            return self._json(self.desk.live.state())
        if p == "/api/term-font":  # the font of iTerm's default profile, for the ⌘J terminal ({} without iTerm)
            from orbit.services import termfont
            return self._json(termfont.public(termfont.iterm_font()))
        if p in ("/api/term-font/file/regular", "/api/term-font/file/bold"):  # its file (only the one found for it)
            from orbit.services import termfont
            f = termfont.font_file(p.rsplit("/", 1)[1])
            if not f:
                return self._json({"error": "no such font file"}, 404)
            return self._file(f, cache=True, headers={"Content-Type": "font/otf" if f.suffix.lower() == ".otf" else "font/ttf"})
        if p == "/api/harnesses":
            return self._json({"harnesses": self.desk.harnesses()})
        if p == "/api/harness-server":  # whether the agents run in the Harness Server (or directly, and why)
            if self.from_remote:
                return self._json({"error": "only on the server's own machine"}, 403)
            return self._json(self.desk.harness_status())
        m = re.fullmatch(r"/api/sessions/([\w-]+)/cards/(\d+(?:\.\d+)?)", p)
        if m:  # one card; ?wait=S: once it is final (following a paused request to its continuation), or after S s;
            # ?exact=1: that card as it is now, whatever its id (a client that missed a card patch)
            qs = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if qs.get("exact") == "1" or "." in m.group(2):
                    return self._json({"card": self.desk.card(m.group(1), float(m.group(2)))})
                return self._json(self.desk.wait_card(m.group(1), int(m.group(2)), float(qs.get("wait", "0"))))
            except KeyError:
                return self._json({"error": "no such session or request"}, 404)
        if p == "/api/resolve":  # a file an answer names → its absolute path (or null)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if q.get("dirs"):  # (a path typed in ⌘P: a folder too; ~ and ./ ../ from the folder given)
                ref, cwd = q.get("ref", "").strip(), q.get("cwd", "")
                d = Path(os.path.expanduser(ref)) if ref else None
                if d is not None and not d.is_absolute() and cwd:
                    d = Path(os.path.expanduser(cwd)) / d
                if d is not None and d.is_absolute() and d.is_dir():
                    return self._json({"path": os.path.realpath(d), "dir": True, "root": None})
            hit = files.resolve(q.get("ref", ""), q.get("cwd", ""))
            root = files.git_root(Path(hit)) if hit else None
            return self._json({"path": hit, "root": str(root) if root else None})
        if p == "/api/badge":
            return self._json({"count": self.desk.badge})
        if p == "/api/fonts":
            return self._json({"families": font_families()})
        if p == "/api/calendar":
            if not self.desk.settings.get("calendar"):
                return self._json({"enabled": False, "events": []})
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                frm, to = float(q["from"]), float(q["to"])
            except (KeyError, ValueError):
                return self._json({"error": "from and to (epoch seconds) are required"}, 400)
            return self._json({"enabled": True, **self.desk.calendar.events(frm, to, fresh=q.get("fresh") == "1")})
        if p == "/api/events":
            return self._sse()
        if p == "/api/fleet":
            return self._json({"fleet": self.desk.fleet()})
        if p == "/api/shells":
            return self._json({"shells": self.desk.shells.list()})
        if p == "/api/whoami":  # ?pids=1,2,…: an orbit-agent with no $ORBIT_SESSION, its ancestors: whose agent it runs under
            pids = {int(x) for x in parse_qs(u.query).get("pids", [""])[0].split(",") if x.strip().isdigit()}
            return self._json({"sid": self.desk.whoami(pids) if pids else ""})
        if p == "/api/shells/stream":
            return self._shell_mux()
        m = re.fullmatch(r"/api/shell/(\w+)/stream", p)
        if m:
            return self._shell_stream(m.group(1))
        if p == "/api/sessions":
            qs = parse_qs(u.query)
            closed = qs.get("closed", ["0"])[0] == "1"
            if qs.get("local", ["0"])[0] == "1":  # another server asking: this machine's only (one hop, no loops)
                return self._json({"sessions": self.desk.list(closed=closed), "groups": [{**g, "folder_homes": True} for g in self.desk.groups], "modes": MODES})
            return self._json({"sessions": self.desk.all_sessions(closed=closed), "groups": self.desk.all_groups(),
                               "modes": MODES, "machines": self.desk.federation.machines() if self.desk.federation else []})
        m = re.fullmatch(r"/api/sessions/(\w[\w-]*~[\w-]+)/(cards(?:/\d+(?:\.\d+)?)?|resume-command)", p)
        if m:  # a session on another machine (all its cards, or one; its resume command, for a terminal there)
            fed = federation.split(m.group(1))
            return self._json(*reversed(self.desk.federation.call(fed[0], "GET", f"/api/sessions/{fed[1]}/{m.group(2)}"
                                                                  + (f"?{u.query}" if u.query else ""))))
        if p == "/api/layout":  # the tab layout every screen shares (desk/layout.py)
            return self._json(self.desk.layout())
        m = re.fullmatch(r"/api/sessions/([\w-]+(?:~[\w-]+)?)/side", p)
        if m:  # its side panel (desk/sides.py); another machine's: from there
            fed = federation.split(m.group(1))
            if fed:
                return self._json(*reversed(self.desk.federation.side(fed[0], fed[1])))
            try:
                return self._json(self.desk.side_state(m.group(1)))
            except KeyError:
                return self._json({"error": "no such session"}, 404)
        m = re.fullmatch(r"/api/remote-show/([\w-]+)/(\w+)", p)
        if m:  # an agent's page on another machine (its side tab here): fetched from there, as sandboxed
            st, data = self.desk.federation.raw(m.group(1), f"/show/{m.group(2)}")
            if st != 200:
                return self._json({"error": "not found"}, st if st in (404, 502) else 502)
            return self._show_page(data)
        m = re.fullmatch(r"/api/sessions/([\w-]+)/resume-command", p)
        if m:  # Copy resume command: the session's conversation, continued in a terminal
            try:
                return self._json(self.desk.resume_command(m.group(1)))
            except KeyError:
                return self._json({"error": "no such session"}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        m = re.fullmatch(r"/api/sessions/([\w-]+)/cards", p)
        if m:  # ?last=N (&before=ID): its latest N cards (before that one), and whether earlier ones are left (a phone opening a long session)
            try:
                cards = self.desk.cards(m.group(1))
            except KeyError:
                return self._json({"error": "no such session"}, 404)
            qc = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not qc.get("last"):
                return self._json({"cards": cards})
            end = len(cards)
            if qc.get("before"):
                end = next((i for i, c in enumerate(cards) if str(c.get("id")) == qc["before"]), end)
            start = max(0, end - max(1, int(qc["last"])))
            return self._json({"cards": cards[start:end], "more": start > 0})
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        m = re.fullmatch(r"/api/sessions/([\w-]+)/stats", p)
        if m:  # its requests as compact records (desk/stats.py): the group's stats on another machine's home page
            from orbit.desk import stats
            try:
                return self._json({"records": stats.records(self.desk, m.group(1), float(q.get("since") or 0))})
            except KeyError:
                return self._json({"error": "no such session"}, 404)
        m = re.fullmatch(r"/api/sessions/([\w-]+)/bgout", p)
        if m:  # a background command's output, its end (the agent bar): only the file its step names
            try:
                return self._json(self.desk.bg_output(m.group(1), q.get("step", "")))
            except KeyError:
                return self._json({"error": "no such session or command"}, 404)
        if p == "/api/requests":  # the export (orbit-agent stats): every request, every machine; local=1 this server's
            from orbit.desk import stats
            since, until = float(q.get("since") or 0), float(q.get("until") or 0)
            if q.get("local") == "1":
                return self._json({"requests": stats.local_requests(self.desk, since, until),
                                   "pushes": stats.pushes(self.desk, since, until)})
            return self._json(stats.requests(self.desk, since, until, q.get("machine") or "all", q.get("session") or "",
                                             q.get("group") or ""))
        m = re.fullmatch(r"/api/groups/([\w-]+(?:~[\w-]+)?)/page", p)
        if m:  # a group's own page (its Page tab): where it is, whether it is there, when it last changed, its title
            fed = federation.split(m.group(1))
            if fed and self.desk.federation:
                return self._json(*reversed(self.desk.federation.call(fed[0], "GET", f"/api/groups/{fed[1]}/page?" + urlencode({"folder": q.get("folder", "")}))))
            try:
                return self._json(self.desk.group_page_info(m.group(1), q.get("folder", "")))
            except KeyError:
                return self._json({"error": "no such group"}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        m = re.fullmatch(r"/api/groups/([\w-]+(?:~[\w-]+)?)/stats", p)
        if m:  # a group's home page: its sessions' requests (the Stats, Activity and Agent time widgets)
            from orbit.desk import stats
            try:
                return self._json(stats.group(self.desk, m.group(1), int(q.get("days") or 84), q.get("folder", "")))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        try:
            if p == "/api/tree":  # (kept by the server: files.tree_cached; etag: "same" if the page has it already)
                return self._json(files.tree_cached(q.get("root", ""), q.get("etag", ""), fresh=q.get("fresh") == "1"))
            if p == "/api/sharing":  # Settings → Machines: whether other machines reach this server, and its URLs
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                st = self.sharing.status()
                st["urls"] = [remote.url(self.desk.state_dir, h, st["port"]) for h in st["addresses"]] if st["on"] else []
                st["https"] = self._https_status(fresh=q.get("fresh") == "1")
                st["lan"] = self.sharing.lan_status()
                return self._json(st)
            if p == "/api/remotes":  # the servers on other machines this one reaches (and their sessions)
                return self._json({"remotes": self.desk.federation.status() if self.desk.federation
                                   else remote.status(self.desk.state_dir)})
            if p == "/api/usage":  # how much of each harness's plan is used (the status bar's "Used")
                return self._json(USAGE.get())
            if p == "/api/external-sessions":  # conversations to resume that are no session here (every machine's)
                # (?q=: the ones that match, best first, from the whole index; else the newest)
                n = max(1, min(500, int(q.get("limit", "40"))))
                text = q.get("q", "").strip()[:200]
                found = self.desk.external(n, text)
                if self.desk.federation and q.get("local") != "1":  # another server asking: this machine's only
                    theirs = self.desk.federation.external(n, text)
                    if text:
                        from orbit.desk.external_index import search
                        labels = {h: getattr(c, "label", h) for h, c in DRIVERS.items()}
                        found = search(found + theirs, text, labels, n)
                    else:
                        found = sorted(found + theirs, key=lambda x: -x["time"])
                return self._json({"sessions": found, "pending": self.desk.external_index.pending()})
            if p == "/api/file-root":  # the tree root for a file outside the session's folder: its git repo, else its folder
                fp = files._abs(q.get("path", ""))
                g = files.git_root(fp.parent if not fp.is_dir() else fp)
                return self._json({"root": str(g) if g else str(fp.parent)})
            if p == "/api/skills":  # `/` in the input: the skills and commands an agent in that folder can run
                return self._json({"skills": skills.list_skills(q.get("cwd", ""), q.get("harness", "claude"))})
            if p == "/api/file":
                return self._json(files.read(q.get("path", "")))
            if p == "/api/dirlist":
                return self._json(files.dirlist(q.get("path", "")))
            if p == "/api/findfiles":  # ⌘P → All Files: file names in every open session's folder and the Places, here
                # and (unless ?local=1: another server asking, with ?places= its Places here) on every machine this one
                # reaches, their paths /@NAME/…. ?warm=1: list those folders ahead, beside (⌘P opening), nothing found.
                text = q.get("q", "").strip()[:200]
                n = max(1, min(500, int(q.get("limit", str(findfiles.LIMIT)))))
                roots = [s.cwd for s in list(self.desk.sessions.values()) if not s.closed and not s.fleet]
                try:
                    asked = json.loads(q.get("places") or "[]")
                except ValueError:
                    asked = []
                places = self.desk.local_places() + [os.path.expanduser(x) for x in asked[:100] if isinstance(x, str) and x.startswith(("/", "~"))]
                remote_ok = self.desk.federation and q.get("local") != "1"
                if q.get("warm") == "1":
                    findfiles.warm(roots + places)
                    if remote_ok:
                        threading.Thread(target=self.desk.federation.find_files, args=("", n, self.desk.remote_places(), True), daemon=True).start()
                    return self._json({"files": [], "truncated": False, "unreachable": []})
                found = findfiles.find(text, roots, n, places)
                found["unreachable"] = []
                if remote_ok and text:
                    theirs, down = self.desk.federation.find_files(text, n, self.desk.remote_places())
                    found["files"] = findfiles.rank(found["files"] + theirs, text)[:n]
                    found["unreachable"] = down
                return self._json(found)
            if p == "/api/places":  # the folders added to the Files panel (desk/places.py)
                return self._json({"places": self.desk.places()})
            if p == "/api/webkind":  # what a web address serves (a site beside or as a tab: a PDF is shown through webpdf)
                try:
                    return self._json({"type": web_kind(q.get("url", ""))})
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/webpdf":  # a web PDF passed on, so the browser's own viewer shows it (no sandbox needed)
                return self._web_pdf(q.get("url", ""))
            if p == "/api/search":
                text = q.get("q", "")
                terms = [t.lower() for t in text.split()]
                limit = max(1, min(200, int(q.get("limit", "60"))))
                return self._json({"q": text, "cards": self.desk.search(text, limit),
                                   "notes": notes.search(terms, limit) if terms else []})
            if p == "/api/notes/info":
                kind = notes.journal_kind()  # ⌘⇧D: Obsidian's daily note, else this week's
                return self._json({"root": str(notes.root()), "journal": {"kind": kind, "label": "Today" if kind == "day" else "This week",
                                                                          "folder": notes.journal_folder()}})
            if p == "/api/notes/list":
                return self._json({"root": str(notes.root()), "notes": notes.all_notes()})
            if p == "/api/notes/resolve":
                hit = notes.resolve_file(q.get("name", ""), q.get("from") or None)  # (a note, or an attachment: ![[x.png]])
                return self._json({"path": hit, "exists": bool(hit)})
            if p == "/api/notes/backlinks":
                return self._json({"links": notes.backlinks(q.get("path", ""))})
            if p == "/api/review":
                return self._json(files.review(q.get("root", ""), summary=q.get("summary") == "1"))
            if p in ("/api/raw", "/api/embed"):
                if p == "/api/embed":  # ![[name]] in a note: resolved like Obsidian, then served like /api/raw
                    hit = notes.resolve_file(q.get("name", ""), q.get("from") or None)
                    if not hit:
                        return self._json({"error": "not found"}, 404)
                    target = files._abs(hit)
                else:
                    target = files._abs(q.get("path", ""))
                if not target.is_file():
                    return self._json({"error": "not found"}, 404)
                # A byte range (Range: bytes=a-b) when asked: a big PDF's first page needs only its start (PDF.js asks
                # so); else the whole file, in pieces as read
                size, part, a, z = target.stat().st_size, False, 0, target.stat().st_size - 1
                rng = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
                if rng and size > 0 and (rng[1] or rng[2]):
                    if rng[1]:  # bytes=a- or bytes=a-z
                        a, z = int(rng[1]), min(int(rng[2]), size - 1) if rng[2] else size - 1
                    else:  # bytes=-n: the last n
                        a, z = max(0, size - int(rng[2])), size - 1
                    part = a <= z  # (a range past the end: the whole file instead)
                self.send_response(206 if part else 200)
                self.send_header("Content-Type", files.mime(target))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(z - a + 1 if part else size))
                if part:
                    self.send_header("Content-Range", f"bytes {a}-{z}/{size}")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if files.mime(target) in ("image/svg+xml", "text/html"):
                    self.send_header("Content-Security-Policy", "sandbox")  # a served SVG / HTML cannot run script
                self.end_headers()
                with open(target, "rb") as f:
                    f.seek(a if part else 0)
                    left = z - a + 1 if part else size
                    while left > 0:
                        chunk = f.read(min(left, 1 << 18))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                return
        except FileNotFoundError as e:
            return self._json({"error": f"no such file: {e}"}, 404)
        except (ValueError, RuntimeError, OSError) as e:
            return self._json({"error": str(e)}, 400)
        if p == "/api/complete-dir":
            q = parse_qs(u.query).get("q", [""])[0]
            return self._json({"dirs": complete_dir(q)})
        if self.build and self.build.route(self, "GET", p, parse_qs(u.query), None):  # a build's (server/build.py)
            return
        self._json({"error": "not found"}, 404)

    # ------------------------------------------------------------------ PUT
    def do_PUT(self):
        if not self._guard(write=True):
            return
        self._json({"error": "not found"}, 404)

    # ------------------------------------------------------------------ PATCH
    def do_PATCH(self):
        if not self._guard(write=True):
            return
        self._json({"error": "not found"}, 404)

    # ------------------------------------------------------------------ HEAD
    def do_HEAD(self):
        if not self._guard(write=False):
            return
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ------------------------------------------------------------------ POST
    # POSTs that may write files: the kept trees are read again after them (files.tree_changed)
    TREE_WRITES = ("/api/file", "/api/attach", "/api/downloads", "/api/notes", "/api/note", "/api/pdfnotes", "/api/review",
                   "/api/git", "/api/places", "/api/week", "/api/calendar")

    def do_POST(self):
        p = urlparse(self.path).path
        writes = p.startswith(self.TREE_WRITES) or (p.startswith("/api/remote/") and "/api/file" in p)
        try:
            self._do_post()
        finally:
            if writes:
                files.tree_changed()

    def _do_post(self):
        if not self._guard(write=True):
            return
        u = urlparse(self.path)
        p = u.path
        m = re.fullmatch(r"/api/remote/([a-z0-9_-]+)(/.*)", p)
        if m:
            return self._proxy(m.group(1), m.group(2), u.query, method="POST")
        if self._watch_post(p):  # the watch's voice call (server/watch.py): its audio is a raw body, not JSON
            return
        if p == "/api/files/unpack":  # a tar (another server's file or folder) into a folder here: a raw body, not JSON
            return self._unpack(parse_qs(u.query))
        if p == "/api/files/place":  # orbit-agent cp: a tar (another server's file or folder) at a path here, as cp does
            return self._place(parse_qs(u.query))
        if p == "/api/files/put":  # one file dropped from Finder on the page, into a folder here or another machine's
            return self._unpack(parse_qs(u.query), one=True)
        if p == "/api/dictate":  # the input's 🎤: the recording is the body (services/dictate.py)
            return self._dictate(parse_qs(u.query))
        if p == "/api/upload/raw":  # a file as the body (the phone's video): streamed to disk, no base64 (support.upload_raw)
            from orbit.server.support import upload_raw
            try:
                return self._json(upload_raw(self.desk.state_dir, (parse_qs(u.query).get("name") or [""])[0],
                                             self.rfile, int(self.headers.get("Content-Length") or 0)))
            except ValueError as e:
                self.close_connection = True
                return self._json({"error": str(e)}, 400)
        b = self._body()
        if p in FILE_ROUTES and federation.machine_in(b):
            return self._remote_files(federation.machine_in(b), "POST", p, {}, b)
        m = re.fullmatch(r"/api/shell/(\w[\w-]*~\w+)/(\w+)", p)
        if m:
            return self._remote_shell(m.group(1), m.group(2), b)
        m = re.fullmatch(r"/api/shells/mux/(\w+)/(watch|unwatch)", p)
        if m:  # a shell added to a window's shell stream, or taken off (shellmux.py)
            from orbit.server import shellmux
            key = str(b.get("key") or "")
            r, code = (shellmux.watch(self.desk, m.group(1), key, str(b.get("id") or "")) if m.group(2) == "watch"
                       else shellmux.unwatch(m.group(1), key))
            return self._json(r, code)
        try:
            if p in ("/api/dictate/learn", "/api/dictate/dictionary"):  # a message sent: its words (and corrections of
                from orbit.services import dictate  # what was dictated); Settings: the words given, a learned one forgotten
                if p == "/api/dictate/learn":
                    return self._json(dictate.learn(self.desk.state_dir, str(b.get("sent") or "")[:20000],
                                                    str(b.get("dictated") or "")[:20000]))
                if isinstance(b.get("manual"), list):
                    dictate.set_manual(self.desk.state_dir, b["manual"])
                if b.get("forget"):
                    dictate.forget(self.desk.state_dir, str(b["forget"]))
                return self._json(dictate.overview(self.desk.state_dir))
            if p == "/api/files/copy":  # orbit-agent cp SRC DST [--force]: across machines, through their servers
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                from orbit.workspace import transfer
                try:
                    return self._json(transfer.copy_to(self.desk.state_dir, str(b.get("src") or ""), str(b.get("dst") or ""),
                                                       force=b.get("force") is True))
                except FileExistsError as e:
                    return self._json({"error": str(e)}, 409)
                except FileNotFoundError as e:
                    return self._json({"error": f"no such file or folder: {e}"}, 404)
                except (ValueError, OSError, tarfile.TarError) as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/harness-server/restart":  # Restart Harness Server: every agent process ends, a new one starts
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                try:
                    return self._json(self.desk.restart_harness_server())
                except ValueError as e:
                    return self._json({"error": str(e)}, 409)
            if p == "/api/shutdown":  # stop this server: its agents handed off to the next one (a restart), or with
                # {"agents": "stop"} closed with it, and the Harness Server too (Quit Orbit and Stop Agents)
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                if b.get("pid") is not None and b.get("pid") != os.getpid():  # (`orbit stop` asks its own server only)
                    return self._json({"error": f"this server's pid is {os.getpid()}, not {b.get('pid')}"}, 409)
                self.desk.stop_agents = b.get("agents") == "stop"
                self._json({"ok": True, "agents": "stop" if self.desk.stop_agents else "handoff", "pid": os.getpid(),
                            "mode": self.desk.hosting.get("mode"), "why": self.desk.hosting.get("why", "")})
                return self.stop_server()
            if p == "/api/ctx":
                self.desk.set_ctx(b)
                return self._json({"ok": True})
            if p == "/api/open":
                line = b.get("line")
                return self._json(self.desk.open_for_user(str(b.get("path", "")), int(line) if line else None,
                                                          bool(b.get("side")), str(b.get("by", ""))))
            if p == "/api/choose-folder":  # {"prompt", "start"}: the system's folder picker, on this Mac (a page here)
                try:
                    return self._json(choose_folder(str(b.get("prompt", ""))[:200], str(b.get("start", ""))[:1000]))
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/places":  # {"places": [...]}: the whole list, as a page has it now
                try:
                    return self._json({"places": self.desk.set_places(b.get("places"))})
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/layout":  # {"layout", "base"}: the tabs as a page arranged them; 409 + the current one if behind
                from orbit.desk.layout import Stale
                try:
                    return self._json(self.desk.set_layout(b.get("layout"), b.get("base")))
                except Stale as e:
                    return self._json({"error": str(e), **e.current}, 409)
            m = re.fullmatch(r"/api/sessions/([\w-]+(?:~[\w-]+)?)/side", p)
            if m:  # {"op": open|close|select|clear, "spec"?, "id"?}: its side panel, on every screen (desk/sides.py)
                fed = federation.split(m.group(1))
                if fed:
                    return self._json(*reversed(self.desk.federation.side(fed[0], fed[1], b)))
                try:
                    return self._json(self.desk.side_op(m.group(1), str(b.get("op", "")), b.get("spec"), str(b.get("id") or ""),
                                                        str(b.get("by") or "")))
                except KeyError:
                    return self._json({"error": "no such session"}, 404)
            if p == "/api/relay":  # the user's own words to another session (orbit-agent relay; orbit/desk/relay.py)
                return self._relay(b)
            if p == "/api/relay/forward":  # … from another machine's server (its token): delivered here
                return self._relay_forward(b)
            if p == "/api/show":
                if b.get("url"):  # a web address beside the conversation
                    return self._json(self.desk.show_url(str(b["url"]), str(b.get("title", "")), str(b.get("by", ""))))
                html, source = b.get("html"), ""
                if html is None and b.get("path"):
                    source = str(files._abs(str(b["path"])))  # (a page's notes are found by it: Ask Anywhere)
                    html = files._abs(str(b["path"])).read_text(encoding="utf-8", errors="replace")
                return self._json(self.desk.show(str(html or ""), str(b.get("title", "")), str(b.get("by", "")), source=source,
                                                 quiet=bool(b.get("quiet"))))
            if p == "/api/settings":
                return self._json(self.desk.set_settings(b))
            if p in ("/api/keys", "/api/keys/check"):  # {"name", "op": add|update|remove|move, "id", "value", "label",
                # "to"} edits the keys (tried in order); {"name", "value"} alone: that key first (null / "": forgets
                # them all); check (one "id", else the first) asks the provider
                # (the phone, in the desktop layout: the order, a key's name and a check; a key's value stays here)
                if self.from_remote and not (p == "/api/keys/check" or b.get("op") in ("move", "update") and b.get("value") is None):
                    return self._json({"error": "only on the server's own machine: adding, removing or giving a key"}, 403)
                from orbit.services import keys
                name = str(b.get("name", ""))
                if p == "/api/keys/check":
                    return self._json(keys.check(self.desk.state_dir, name, str(b.get("id") or "")))
                if b.get("op"):
                    to = b.get("to")
                    return self._json({"keys": keys.edit_keys(self.desk.state_dir, name, str(b["op"]), str(b.get("id") or ""),
                                                              b.get("value"), b.get("label"), to if isinstance(to, int) else None)})
                return self._json({"keys": keys.set_key(self.desk.state_dir, name, b.get("value"))})
            if p == "/api/live/video":  # the page shows the call its camera or screen, or stops (voice-core.js voiceCamera)
                try:
                    return self._json(self.desk.live.video(str(b.get("call") or ""), b.get("on") is True, str(b.get("kind") or "")))
                except KeyError:
                    return self._json({"error": "no such call"}, 404)
            if p == "/api/live/hangup":  # a session's agent asked to end the call with it (orbit-agent hangup)
                return self._json(self.desk.live.hang_up_for(str(b.get("sid") or "")))
            if p == "/api/live/switch":  # the call goes on with another session (hot), or a new call with it (cold)
                try:
                    return self._json(self.desk.live.switch(str(b.get("sid") or ""), str(b.get("mode") or "hot")))
                except KeyError as e:
                    return self._json({"error": f"no such {'call' if str(e) == repr('call') else 'session'}"}, 404)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            if p in ("/api/live/start", "/api/live/stop"):  # a voice call (GPT Live): this machine, or a client with the
                # token (the phone): the key stays here, the client gets only the call's SDP answer
                from orbit.services.live import Busy, NoKey
                if p == "/api/live/stop":
                    try:
                        return self._json(self.desk.live.stop(str(b.get("call") or "")))
                    except KeyError:
                        return self._json({"error": "no such call"}, 404)
                try:
                    return self._json(self.desk.live.start(str(b.get("sid", "")), b.get("sdp"), str(b.get("carry") or ""),
                                                           announce=b.get("announce") is True))
                except NoKey as e:
                    return self._json({"error": str(e), "need": "gemini-key" if "Gemini" in str(e) else "openai-key"}, 400)
                except Busy as e:
                    return self._json({"error": str(e), "busy": {"call": e.call.id, "sid": e.call.sid}}, 409)
                except ValueError as e:
                    return self._json({"error": str(e)}, 502 if str(e).startswith(("OpenAI", "could not reach")) else 400)
            if p.startswith("/api/push"):  # Web Push (orbit/services/push.py): behind the token, as every /api call
                from orbit.services import push
                pu = push.of(self.desk)
                if p == "/api/push":  # the status, and whether this device's subscription is one of them
                    return self._json(pu.status(str(b.get("endpoint") or "")))
                if p == "/api/push/subscribe":
                    return self._json({"subscription": pu.subscribe(b.get("subscription"), str(b.get("label") or "")),
                                       **pu.status(str((b.get("subscription") or {}).get("endpoint") or ""))})
                if p == "/api/push/unsubscribe":
                    gone = pu.unsubscribe(str(b.get("endpoint") or ""), str(b.get("id") or ""))
                    return self._json({"removed": gone, **pu.status()})
                if p == "/api/push/tap":  # sw.js: a notification was tapped (the device's record of how it went)
                    pu._log({"at": time.time(), "outcome": "tap", "sid": str(b.get("sid") or "")[:200],
                             "via": str(b.get("how") or "")[:40], "windows": int(b.get("windows") or 0),
                             "v": str(b.get("v") or "")[:20]})
                    return self._json({"ok": True})
                if p == "/api/push/relay":  # another machine's notification (its relay token): its session as we name it
                    name = getattr(self, "push_relay", "") or pu.relay_name(remote.presented(self.headers, u.query))
                    if not name:
                        return self._json({"error": "a relay token only (orbit push-relay add NAME)"}, 403)
                    sid = str(b.get("sid") or "")
                    return self._json(pu.notify(str(b.get("title") or ""), str(b.get("body") or ""), f"{name}~{sid}" if sid else "",
                                                key=f"{name}:{b['key']}" if b.get("key") else "", via=f"{name}: {str(b.get('via') or '')}"[:60]))
                if p == "/api/push/send":  # orbit-agent notify; the phone's "Send a test" (to itself: endpoint)
                    sid = str(b.get("sid") or "")
                    if sid and sid not in self.desk.sessions:
                        raise KeyError(sid)
                    only = pu.sub_id(str(b["endpoint"])) if b.get("endpoint") else str(b.get("sub") or "")
                    if b.get("endpoint") and not pu.status(str(b["endpoint"]))["subscribed"]:
                        return self._json({"error": "this device is not subscribed"}, 404)
                    return self._json(pu.notify(str(b.get("title") or ""), str(b.get("body") or ""), sid,
                                                key=str(b.get("key") or ""), sub=only, via=str(b.get("via") or "api")[:40]))
            if p == "/api/schedules":
                return self._json(self.desk.scheduler.create(b))
            if p == "/api/schedules/parse":
                spec = schedule.parse(str(b.get("when", "")))
                return self._json({"spec": spec, "describe": schedule.describe(spec),
                                   "next": schedule.next_run(spec, time.time())})
            m = re.fullmatch(r"/api/schedules/([\w-]+)/(update|delete|run|check)", p)
            if m:
                sid, action = m.groups()
                if action == "check":  # a watch's check command now: nothing sent
                    return self._json(self.desk.scheduler.check(sid))
                if action == "update":
                    return self._json(self.desk.scheduler.update(sid, b))
                if action == "run":
                    return self._json(self.desk.scheduler.run(sid))
                self.desk.scheduler.delete(sid)
                return self._json({"ok": True})
            if p == "/api/shell":  # the session's shell (started when missing or exited)
                key, cwd, env = str(b.get("key", "")), str(b.get("cwd", "")), {}
                if federation.split(key) or federation.machine_of(key):
                    return self._remote_shell(key, "", b)
                if b.get("terminal"):  # ⌘T: the agent's own terminal (protocol 1.1), attached on a pty here
                    sess = self.desk.get(key)
                    if not (sess.driver and sess.driver.terminal):
                        raise ValueError(f"{sess.name}'s agent has no terminal")
                    argv, title = list(sess.driver.terminal), sess.name
                    env = {"ORBIT_SESSION": key, **(getattr(sess.driver, "terminal_env", None) or {})}  # (a secret goes here, never in argv: ps shows argv)
                    return self._json(self.desk.shells.open("term:" + key, sess.cwd, title, env, argv).public())
                if key in self.desk.sessions:
                    sess = self.desk.get(key)
                    cwd = cwd or sess.cwd
                    env = {"ORBIT_SESSION": key}
                    title = sess.name
                else:
                    title = str(b.get("title", ""))
                if not key:
                    raise ValueError("key (a session id or folder) is required")
                return self._json(self.desk.shells.open(key, cwd, title, env).public())
            m = re.fullmatch(r"/api/shell/(\w+)/(input|resize|kill|restart|terminal)", p)
            if m:
                try:
                    sh = self.desk.shells.get(m.group(1))
                except KeyError:
                    return self._json({"error": "no such shell"}, 404)
                action = m.group(2)
                if action == "input":
                    sh.write(str(b.get("data", "")))
                elif action == "resize":
                    sh.resize(int(b.get("cols", 80)), int(b.get("rows", 24)))
                elif action == "kill":
                    sh.kill()
                elif action == "restart":
                    sh.restart()
                else:
                    return self._json({"ok": True, "app": open_terminal_app(sh.cwd)})
                return self._json({"ok": True, **sh.public()})
            if p == "/api/log":  # the page's errors and slow operations, one JSON line each
                append_log(self.desk.state_dir / "page.log", b)
                return self._json({"ok": True})
            if p == "/api/resolve-session":
                s = self.desk.find_session(str(b.get("ref", "")), closed=bool(b.get("closed")))
                return self._json(s.public())
            if p == "/api/file":
                if b.get("create_only") and files._abs(b.get("path", "")).exists():  # a new file only (Save mine as a copy)
                    return self._json({"error": "exists", "exists": True}, 409)
                try:
                    return self._json(files.save(b.get("path", ""), str(b.get("text", "")), b.get("base_hash"),
                                                 force=bool(b.get("force")), allow_empty=bool(b.get("allow_empty"))))
                except files.Conflict as c:
                    return self._json({"error": "changed on disk", "conflict": True, "current": c.current}, 409)
                except files.EmptyOverwrite as e:
                    return self._json({"error": str(e), "empty": True}, 409)
            if p == "/api/notes/create":
                return self._json(notes.create(str(b.get("name", ""))))
            if p == "/api/notes/week":
                return self._json(notes.week_note())
            if p == "/api/pdfnotes":  # {source, title, create, kind}: a PDF's notes, or a page's (kind "page"): Ask
                # Anywhere in it (desk/asidefile.py)
                from orbit.desk import asidefile
                return self._json(asidefile.pdf_notes(str(b.get("source") or ""), str(b.get("title") or ""), bool(b.get("create")),
                                                      str(b.get("kind") or "pdf")))
            if p == "/api/pdfnotes/append":  # {path, text}: a placeholder callout at the end of a PDF's notes
                from orbit.desk import asidefile
                return self._json(asidefile.pdf_notes_append(str(b.get("path") or ""), str(b.get("text") or "")))
            if p == "/api/downloads":  # {name, data (base64)}: a file into ~/Downloads (an image's Save, the documents' menu)
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                import base64
                data = base64.b64decode(str(b.get("data") or ""), validate=False)
                if not data or len(data) > 100 * 1024 * 1024:
                    return self._json({"error": "nothing to save, or more than 100 MB"}, 400)
                name = re.sub(r"[^\w.() -]+", "_", Path(str(b.get("name") or "image")).name).strip(" .") or "image"
                d = Path(os.environ.get("ORBIT_DOWNLOADS") or Path.home() / "Downloads")
                d.mkdir(parents=True, exist_ok=True)
                stem, suf, k = Path(name).stem, Path(name).suffix, 1
                target = d / name
                while target.exists():  # (never over a file there: "name (2).png")
                    k += 1
                    target = d / f"{stem} ({k}){suf}"
                target.write_bytes(data)
                return self._json({"path": str(target)})
            if p == "/api/pdfnotes/remove":  # {path, block}: a callout out of a PDF's or a page's notes (a Note deleted / asked)
                from orbit.desk import asidefile
                return self._json(asidefile.pdf_notes_remove(str(b.get("path") or ""), str(b.get("block") or "")))
            if p == "/api/android/built":  # android/install.sh built a new APK: the apps on Android update (the pages tell them)
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                try:
                    v = json.loads(APK.with_suffix(".json").read_text())
                except (OSError, ValueError):
                    v = {}
                self.desk.broadcast({"t": "android_build", "versionCode": int(v.get("versionCode") or 0)})
                return self._json({"ok": True, **v})
            if p == "/api/notes/today":
                return self._json(notes.append_today(str(b.get("text", "")), str(b.get("source", ""))))
            if p == "/api/stats":
                return self._json(files.stats([str(x) for x in b.get("paths", [])]))
            if p == "/api/files/create":
                return self._json(files.create(b.get("path", ""), folder=bool(b.get("folder"))))
            if p == "/api/files/transfer":  # into a folder, a move or a copy: on one machine or across two (workspace/transfer.py)
                from orbit.workspace import transfer
                return self._json(transfer.transfer(self.desk.state_dir, str(b.get("src") or ""), str(b.get("dir") or ""), bool(b.get("move"))))
            if p == "/api/clipboard/files":  # files onto this Mac's clipboard (Finder pastes them): this machine's page only
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                from orbit.workspace import transfer
                return self._json(transfer.write_clipboard(self.desk.state_dir, [str(x) for x in (b.get("paths") or [])][:200]))
            if p == "/api/files/rename":
                r = files.rename(b.get("path", ""), b.get("new", ""))
                old = str(files._abs(b.get("path", "")))
                if notes.in_vault(old):  # renaming a note (or an attachment) rewrites the links to it
                    r["links"] = notes.update_links(old, r["path"])
                    notes.journal_renamed(old, r["path"])  # (a week note: still its week's)
                return self._json(r)
            if p == "/api/https":  # HTTPS for other machines and the phone, by Tailscale: on / off
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                try:
                    st = https.enable(self.desk.state_dir, self.port, int(b.get("port") or https.DEFAULT_PORT)) if b.get("on") \
                        else https.disable(self.desk.state_dir, self.port)
                except RuntimeError as e:
                    return self._json({"error": str(e)}, 400)
                if st["on"] and self.sharing.status()["on"]:  # HTTPS replaces serving plain HTTP on the network
                    self.sharing.set(False)
                    self.desk.set_settings({"serve_remote": False})
                return self._json(self._https_status())
            if p == "/api/sharing/lan":  # plain HTTP on the home network too (a device without Tailscale)
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                try:
                    st = self.sharing.set_lan(bool(b.get("on")))
                except (OSError, ValueError) as e:
                    return self._json({"error": str(e)}, 400)
                self.desk.set_settings({"serve_lan": st["on"]})
                return self._json(st)
            if p in ("/api/sharing", "/api/sharing/rotate"):  # switch serving other machines; or a new token
                if self.from_remote:
                    return self._json({"error": "only on the server's own machine"}, 403)
                if p == "/api/sharing/rotate":
                    remote.rotate(self.desk.state_dir)
                else:
                    on = bool(b.get("on"))
                    self.sharing.set(on)
                    self.desk.set_settings({"serve_remote": on})
                st = self.sharing.status()
                st["urls"] = [remote.url(self.desk.state_dir, h, st["port"]) for h in st["addresses"]] if st["on"] else []
                return self._json(st)
            if p == "/api/remotes":
                try:
                    r = remote.add(self.desk.state_dir, str(b.get("name", "")), str(b.get("url", "")))
                    if self.desk.federation:
                        self.desk.federation.kick()
                    return self._json(r)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                except remote.RemoteError as e:  # the remote's own refusal (a wrong token) or no answer
                    return self._json({"error": str(e)}, 400)
            m = re.fullmatch(r"/api/remotes/([a-z0-9_-]+)/open", p)
            if m:  # that machine's page in this machine's browser, signed in (the page itself never sees the token)
                if self.from_remote:
                    return self._json({"error": "opens a browser on the server's machine: only from that machine"}, 403)
                info = remote.load(self.desk.state_dir).get(m.group(1))
                if not info:
                    return self._json({"error": f"no remote called {m.group(1)}"}, 404)
                q = [("token", info["token"])] + ([("session", str(b["session"]))] if b.get("session") else [])
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", f"{info['url']}/?{urlencode(q)}"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self._json({"ok": True})
            m = re.fullmatch(r"/api/remotes/([a-z0-9_-]+)/update", p)
            if m:  # {label?, enabled?}: rename it (what the page shows), turn it off / on (off: kept, not reached)
                try:
                    r = remote.update(self.desk.state_dir, m.group(1), label=b["label"] if "label" in b else None,
                                      enabled=bool(b["enabled"]) if "enabled" in b else None)
                except KeyError:
                    return self._json({"error": f"no remote called {m.group(1)}"}, 404)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                if self.desk.federation:
                    self.desk.federation.kick()
                    self.desk.broadcast({"t": "machines", "machines": self.desk.federation.machines()})
                    self.desk.federation.refresh()
                return self._json(r)
            m = re.fullmatch(r"/api/remotes/([a-z0-9_-]+)/delete", p)
            if m:
                try:
                    remote.remove(self.desk.state_dir, m.group(1))
                except KeyError:
                    return self._json({"error": f"no remote called {m.group(1)}"}, 404)
                if self.desk.federation:
                    self.desk.federation.kick()
                return self._json({"ok": True})
            if p == "/api/usage/refresh":
                USAGE.kick()
                return self._json({"ok": True})
            if p == "/api/calendar/open-app":  # ↗ in the Calendar: macOS Calendar
                if sys.platform != "darwin":
                    return self._json({"error": "Calendar.app is on macOS only"}, 400)
                subprocess.Popen(["open", "-a", "Calendar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self._json({"ok": True})
            if p == "/api/calendar/note":  # {event, create?}: a meeting's note (where the meeting_notes setting says)
                return self._json(self.desk.meeting_note(b.get("event") or {}, bool(b.get("create"))))
            if p == "/api/calendar/prep":  # a Fleet helper prepares the user for a meeting, into its note
                try:
                    return self._json(self.desk.meeting_prep(b.get("event") or {}, str(b.get("path", "")), str(b.get("session") or ""),
                                                                str(b.get("context") or "")))
                except KeyError:
                    return self._json({"error": "no such session"}, 404)
            if p == "/api/attach-session" and b.get("machine"):  # another machine's conversation: resumed there
                machine, fed = str(b["machine"]), self.desk.federation
                if not fed:
                    return self._json({"error": f"no remote called {machine}"}, 404)
                body = federation.local_paths(machine, {k: v for k, v in b.items() if k not in ("machine", "group")})
                body["group"] = fed.group_there(machine, str(b.get("group") or ""))
                code, r = fed.call(machine, "POST", "/api/attach-session", body)
                if code == 200 and isinstance(r, dict) and r.get("id"):
                    fed.remember(machine, r)
                return self._json(r, code)
            if p == "/api/attach-session":
                return self._json(self.desk.attach(str(b.get("harness", "claude")), str(b.get("id", "")), str(b.get("cwd", "")),
                                                   name=str(b.get("name", "")), group=str(b.get("group", "")),
                                                   mode=str(b.get("mode", "default"))))
            if p == "/api/open-terminal":  # a session's folder in the user's terminal app (iTerm, else Terminal)
                sid = str(b.get("sid", ""))
                if federation.split(sid):  # a session on another machine: its folder is not here (⌘J is its shell)
                    return self._json({"error": f"that session is on {federation.split(sid)[0]}: its shell runs in ⌘J"}, 400)
                return self._json({"ok": True, "app": open_terminal_app(self.desk.get(sid).cwd)})
            if p == "/api/attach":  # a file dropped / pasted into a Markdown document: copied beside it, linked
                data = None
                if b.get("data"):
                    import base64
                    data = base64.b64decode(str(b["data"]), validate=True)
                    if len(data) > UPLOAD_MAX:
                        raise ValueError(f"too large (more than {UPLOAD_MAX // 1024 // 1024} MB)")
                return self._json(notes.attach(str(files._abs(b.get("doc", ""))), str(b.get("name", "")), data=data,
                                               src=b.get("src") or None))
            if p == "/api/files/trash":
                if notes.in_vault(str(files._abs(b.get("path", "")))):
                    notes.trash(str(files._abs(b.get("path", ""))))  # the vault's own .trash, as Obsidian does
                else:
                    files.trash(b.get("path", ""))
                return self._json({"ok": True})
            if p == "/api/review/revert":
                files.revert_hunk(b.get("root", ""), b.get("path", ""), b.get("header", ""))
                return self._json({"ok": True})
            if p == "/api/open-external":
                target = files._abs(b.get("path", ""))
                if not target.exists():
                    raise ValueError(f"no such file: {target}")
                how = b.get("how", "editor")
                line = b.get("line")
                if how == "terminal":  # a folder in iTerm (else Terminal): the Files tree's folder menu
                    if not target.is_dir():
                        raise ValueError(f"not a folder: {target}")
                    return self._json({"ok": True, "app": open_terminal_app(str(target))})
                if how == "finder":
                    cmd = ["open", "-R", str(target)]
                elif how == "default":  # the file's default app, whatever the setting
                    cmd = files.editor_command(target, None, "default")
                else:  # the editor the "Open files in" setting names
                    cmd = files.editor_command(target, int(line) if line else None, self.desk.settings.get("open_in", "default"))
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return self._json({"ok": True})
            if p == "/api/open-url":
                url = str(b.get("url", ""))
                if not re.match(r"(?i)^(https?|mailto):", url):
                    raise ValueError("only http(s) and mailto links open outside")
                subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self._json({"ok": True})
            if p == "/api/badge":  # the unread count the page shows on its bell; the app shell puts it on the Dock icon
                self.desk.badge = max(0, int(b.get("count", 0)))
                return self._json({"ok": True})
            machine = str(b.get("machine", ""))
            if p == "/api/sessions" and str(b.get("group", "")).startswith(federation.GROUP):  # earlier pages
                machine, b = str(b["group"])[len(federation.GROUP):], {**b, "group": ""}
            if p == "/api/sessions" and not machine and federation.split(str(b.get("group") or "")):
                machine = federation.split(str(b["group"]))[0]  # (in one of another machine's groups: made there)
            if p == "/api/sessions" and machine:  # a new session on another machine: made there, in one of its groups
                fed = self.desk.federation
                body = federation.local_paths(machine, {k: v for k, v in b.items() if k not in ("machine", "group")})
                body["group"] = fed.group_there(machine, str(b.get("group") or ""))
                code, r = fed.call(machine, "POST", "/api/sessions", body)
                if code == 200 and isinstance(r, dict) and r.get("id"):
                    fed.remember(machine, r)
                return self._json(r, code)
            if p == "/api/sessions" and self.from_remote and getattr(DRIVERS.get(str(b.get("harness") or "")), "local_only", False):
                return self._json({"error": f"{b.get('harness')} runs on its own machine only"}, 403)
            if p == "/api/sessions":
                return self._json(self.desk.create(cwd=b.get("cwd", ""), model=b.get("model", ""),
                                                   mode=b.get("mode", "default"), name=b.get("name", ""),
                                                   harness=b.get("harness") or "claude", group=b.get("group", ""),
                                                   effort=b.get("effort", ""), bot=bool(b.get("bot"))))
            if p == "/api/upload":  # a pasted / dropped / attached file: saved, and the agent gets its path
                return self._json(save_upload(self.desk.state_dir, str(b.get("name", "")), str(b.get("data", ""))))
            if p == "/api/fleet/ask":
                return self._json(self.desk.fleet_ask(str(b.get("text", "")), str(b.get("cwd", ""))))
            if p == "/api/groups":  # {name, parent?, machine?}: a group (under parent: a subgroup; on that machine: there)
                parent = str(b.get("parent") or "")
                machine = str(b.get("machine") or "") or (federation.split(parent) or ("", ""))[0]
                if machine and self.desk.federation:
                    fed = self.desk.federation
                    try:
                        body = {"name": b.get("name", ""), "parent": fed.their_group(machine, parent), **({"root": b["root"]} if b.get("root") else {})}
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                    code, r = fed.call(machine, "POST", "/api/groups", body)
                    return self._json((fed.shape_group(machine, r) or r) if isinstance(r, dict) and r.get("id") else r, code)
                g = self.desk.group_create(b.get("name", ""), parent)
                if b.get("root"):  # {root}: linked to that folder as it is made (made too, when not there); refused: not made
                    try:
                        g = self.desk.group_link(g["id"], str(b["root"]), create=True)
                    except ValueError:
                        self.desk.group_delete(g["id"])
                        raise
                return self._json(g)
            m = re.fullmatch(r"/api/groups/([\w-]+~[\w-]+)/(style|home|pin|unpin|rename|move|delete|nest|link)", p)
            if m and self.desk.federation:  # one of another machine's groups: changed there
                return self._remote_group(m.group(1), m.group(2), b)
            m = re.fullmatch(r"/api/groups/([\w-]+)/(style|home|pin|unpin|link)", p)
            if m:  # a group's look, its home page's widgets, what is pinned to it, the folder it is linked to
                gid, action = m.groups()
                if action == "link":  # {root} ("": unlinked)
                    return self._json(self.desk.group_link(gid, str(b.get("root") or ""), bool(b.get("create"))))
                if action == "style":
                    return self._json(self.desk.group_style(gid, b, str(b.get("folder") or "")))
                if action == "home":
                    return self._json(self.desk.group_home(gid, b.get("widgets"), str(b.get("folder") or "")))
                if action == "pin":
                    return self._json(self.desk.group_pin(gid, str(b.get("text", "")), str(b.get("by", "")),
                                                          str(b.get("sid", "")), str(b.get("cid", "")), str(b.get("folder") or "")))
                return self._json(self.desk.group_unpin(gid, str(b.get("id", "")), str(b.get("folder") or "")))
            m = re.fullmatch(r"/api/groups/([\w-]+)/(rename|move|delete|nest)", p)
            if m:
                gid, action = m.groups()
                if action == "rename":
                    return self._json(self.desk.group_rename(gid, b.get("name", "")))
                if action == "nest":  # {parent ("" = the top), after?}: into another group, or out to the top
                    return self._json(self.desk.group_nest(gid, str(b.get("parent") or ""), str(b.get("after") or "")))
                if action == "move":
                    self.desk.group_move(gid, int(b.get("delta", 0)))
                else:
                    self.desk.group_delete(gid)
                return self._json({"ok": True})
            m = re.fullmatch(r"/api/sessions/(\w[\w-]*~[\w-]+)/(\w+)", p)
            if m:
                return self._remote_action(m.group(1), m.group(2), b)
            m = re.fullmatch(r"/api/sessions/([\w-]+)/(send|stop|close|rename|restart|end-agent|reopen|resume|update|move|clone|fork|continue|withdraw|edit|mention|mode|steer|model|note|voice|aside|answer|sidequestion|delnote)", p)
            if m:
                sid, action = m.groups()
                if action == "sidequestion":  # {question}: a side question, answered from its conversation and kept out of it
                    try:
                        return self._json(self.desk.side_question(sid, str(b.get("question") or "")))
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if action == "voice":  # its agent shapes and feeds the voice of a call with it (orbit-agent voice)
                    from orbit.services.live import agentvoice
                    if b.get("op") in ("mirror", "applied") and not self.from_remote:
                        return self._json({"error": "a transcript mirror comes from the machine holding the call"}, 403)
                    try:
                        return self._json(agentvoice.handle(self.desk, sid, b))
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if action == "steer":
                    return self._json(self.desk.steer(sid, str(b.get("text", "")), origin=self._origin(b.get("origin")),
                                                      client_id=b.get("client_id")))
                if action == "note":  # a note card (a voice call's transcript, from the server that held the call)
                    return self._json(self.desk.add_note(sid, str(b.get("title", ""))[:200], str(b.get("text", ""))[:200_000],
                                                         origin=self._origin(b.get("origin"))))
                if action == "delnote":  # {cid}: a note card deleted
                    try:
                        cid = float(b.get("cid"))
                    except (TypeError, ValueError):
                        return self._json({"error": "cid"}, 400)
                    return self._json({"ok": self.desk.delete_note(sid, cid)})
                if action == "model":
                    return self._json(self.desk.set_model(sid, b.get("model"), b.get("effort")))
                if action == "mode":
                    return self._json(self.desk.set_mode(sid, str(b.get("mode", ""))))
                if action == "continue":
                    return self._json(self.desk.continue_(sid, int(b.get("cid", 0))))
                if action == "reopen":
                    return self._json(self.desk.reopen(sid))
                if action == "resume":
                    return self._json(self.desk.resume(sid))
                if action in ("fork", "clone"):  # (clone: its earlier name)
                    from orbit.desk import forkto
                    if forkto.crosses("", self.desk.get(sid).cwd, b):  # another machine or folder: a hand-over across
                        return self._json(forkto.fork_across(self.desk, sid, b))
                    r = self.desk.fork(sid, str(b.get("name") or ""), harness=str(b.get("harness") or ""),
                                       model=str(b.get("model") or ""))
                    if b.get("group") and b["group"] != r.get("group"):  # (the Fork to dialog's group)
                        r = self.desk.update(r["id"], group=b["group"])
                    return self._json(r)
                if action == "update":  # {group?, bot?}: its group; bot true/false: Make it a bot / Stop being a bot
                    return self._json(self.desk.update(sid, group=b.get("group"),
                                                       bot=bool(b["bot"]) if "bot" in b else None))
                if action == "move":
                    self.desk.move(sid, b.get("before"))
                    return self._json({"ok": True})
                if action == "send":
                    return self._json(self.desk.send(sid, b.get("text", ""), origin=self._origin(b.get("origin")),
                                                     client_id=b.get("client_id"), first=bool(b.get("first")),
                                                     silent=bool(b.get("silent"))))
                if action == "withdraw":
                    self.desk.withdraw(sid, int(b.get("cid", 0)))
                    return self._json({"ok": True})
                if action == "answer":  # {id, option | text}: the user answers what the session's agent asks
                    try:
                        return self._json(self.desk.answer_ask(sid, str(b.get("id") or ""),
                                                               {"text": b["text"]} if "text" in b else {"option": b.get("option")}))
                    except LookupError as e:
                        return self._json({"error": str(e)}, 409)
                if action == "aside":  # {id, resolved}: a question asked in place, put away (greyed) or back; {id, delete}: gone
                    if b.get("delete"):
                        return self._json({"hidden": self.desk.aside_delete(sid, str(b.get("id") or ""), b.get("cid"))})
                    return self._json({"cards": self.desk.aside_resolve(sid, str(b.get("id") or ""), bool(b.get("resolved")))})
                if action == "edit":
                    return self._json(self.desk.edit(sid, int(b.get("cid", 0)), b.get("text", "")))
                if action == "mention":
                    src = self.desk.find_session(str(b.get("from", ""))).id
                    return self._json(self.desk.mention(sid, src, b.get("text", ""), agent=bool(b.get("agent"))))
                if action == "stop":
                    self.desk.stop(sid, keep_queue=bool(b.get("keep_queue")))
                    return self._json({"ok": True})
                if action == "close":  # (a bot: {"checkpoint": card}, it closes once that ended: desk/bots.py)
                    return self._json({"ok": True, **(self.desk.close(sid) or {})})
                if action == "rename":
                    return self._json(self.desk.rename(sid, b.get("name", "")))
                if action == "restart":
                    return self._json(self.desk.restart(sid))
                if action == "end-agent":  # its agent process alone ends; the session stays (the next request resumes it)
                    return self._json(self.desk.end_agent(sid))
        except Stopping as e:
            return self._json({"error": str(e)}, 503)
        except KeyError:
            what = "schedule" if p.startswith("/api/schedules/") else "session"
            return self._json({"error": f"no such {what}"}, 404)
        except FileNotFoundError as e:
            return self._json({"error": f"no such file: {e}"}, 404)
        except (ValueError, RuntimeError, OSError) as e:
            return self._json({"error": str(e)}, 400)
        if self.build and self.build.route(self, "POST", p, parse_qs(u.query), b):  # a build's (server/build.py)
            return
        self._json({"error": "not found"}, 404)


# Routes about files by path: when a path is another machine's (/@NAME/...), that server does them.
