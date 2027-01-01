"""Another machine's sessions, files and shells: requests done by that server (see orbit.machines.federation)."""

from __future__ import annotations

import json
import socket
from urllib.parse import urlencode

from orbit.machines import federation, remote


FILE_ROUTES = {"/api/tree", "/api/file-root", "/api/skills", "/api/file", "/api/dirlist", "/api/review", "/api/raw",
               "/api/embed", "/api/resolve", "/api/stats", "/api/files/create", "/api/files/rename", "/api/files/trash",
               "/api/review/revert", "/api/attach", "/api/open-external"}



class Forward:
    """Handler methods that hand a request to another server."""

    def _remote_action(self, sid: str, action: str, b: dict) -> None:
        """POST /api/sessions/NAME~ID/<action>: done by that server."""
        name, rsid = federation.split(sid) or ("", "")
        fed = self.desk.federation
        if action == "move":  # tab order is this server's (across machines), not that machine's
            try:
                self.desk.move(sid, b.get("before"))
            except KeyError:
                return self._json({"error": "no such session"}, 404)
            return self._json({"ok": True})
        if action == "update" and "group" in b:  # one of that machine's groups (NAME~GID → GID): moved there
            try:
                b = {**b, "group": fed.their_group(name, str(b.get("group") or ""))}
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        if action in ("fork", "clone"):  # to another machine or folder: a hand-over this server makes (orbit/desk/forkto.py)
            from orbit.desk import forkto
            src = next((s for s in (fed.list() if fed else []) if s.get("id") == sid), None)
            if src and forkto.crosses(name, src.get("cwd", ""), b):
                try:
                    return self._json(forkto.fork_across(self.desk, sid, b))
                except KeyError:
                    return self._json({"error": "no such session"}, 404)
                except (ValueError, OSError) as e:
                    return self._json({"error": str(e)}, 400)
            # Its own machine and folder: that server forks it, as one of its own. The machine the dialog names is that
            # server itself, which has no remote by its name ("no remote called …"): not sent; its folder, as there.
            # Its group too, as that server names it (NAME~GID → GID; one of this machine's: its default there).
            b = {k: v for k, v in b.items() if k not in ("machine", "cwd")}
            if b.get("group") and fed:
                b["group"] = fed.group_there(name, str(b["group"]))
        if action == "mention":  # the sender is not a session there: a note as a plain request
            src = self.desk.sessions.get(str(b.get("from", "")))
            who = f'session "{src.name}"' if src else "a session"
            action, b = "send", {"text": f"(from {who} on {socket.gethostname().split('.')[0]}) Note, not a task: "
                                         f"{str(b.get('text', '')).strip()}\n\nDo not reply unless it asks you to."}
        if isinstance(b.get("text"), str):  # paths of that machine written here as /@NAME/… are its own paths there
            b = {**b, "text": b["text"].replace(f"{federation.PFX}{name}/", "/")}
        code, r = fed.call(name, "POST", f"/api/sessions/{rsid}/{action}", b)
        if code == 200 and isinstance(r, dict) and str(r.get("id", "")).startswith(name + federation.SEP):
            fed.remember(name, r)  # reopen / clone / resume answer with a session
        self._json(r, code)

    def _remote_group(self, gid: str, action: str, b: dict) -> None:
        """POST /api/groups/NAME~GID/<action>: done by that machine (its groups are its own; the change comes back as
        its `groups` event). A parent or a neighbour named here (NAME~X) is its X there; one on another machine: 400."""
        name, rgid = federation.split(gid) or ("", "")
        fed = self.desk.federation
        try:
            for k in ("parent", "after"):
                if b.get(k):
                    b = {**b, k: fed.their_group(name, str(b[k]))}
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        if action == "link" and b.get("root"):  # (its folder there: /@NAME/x is its /x)
            b = {**b, "root": federation.local_paths(name, str(b["root"]))}
        if action == "home" and b.get("widgets"):
            b = {**b, "widgets": federation.local_paths(name, b["widgets"])}
        code, r = fed.call(name, "POST", f"/api/groups/{rgid}/{action}", b)
        self._json((fed.shape_group(name, r) or r) if isinstance(r, dict) and r.get("id") else r, code)

    def _remote_files(self, name: str, method: str, p: str, q: dict, b: dict | None) -> None:
        """A file request about another machine's path: done by that server, its paths written back as /@NAME/…"""
        import urllib.error
        import urllib.request
        info = remote.load(self.desk.state_dir).get(name)
        if not info:
            return self._json({"error": f"no remote called {name}"}, 404)
        if p == "/api/open-external":  # another machine's file opens only in Orbit's own editor (no outside editor)
            return self._json({"ok": False, "orbit": True, "why": f"that file is on {name}: it opens in Orbit's editor"})
        q, b = federation.local_paths(name, q), federation.local_paths(name, b)
        url = info["url"] + p + ("?" + urlencode(q) if q else "")
        if method == "GET" and p in ("/api/raw", "/api/embed"):  # a file as it is: streamed, a range passed on
            return self._remote_raw(name, info, url)
        req = urllib.request.Request(url, method=method, data=json.dumps(b).encode() if b is not None else None,
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {info['token']}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                code, ctype, data = r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            code, ctype, data = e.code, e.headers.get("Content-Type", ""), e.read()
        except OSError as e:
            return self._json({"error": f"{name} is unreachable ({info['url']}): {e}"}, 502)
        if "json" in ctype:
            try:
                return self._json(federation.our_paths(name, json.loads(data or b"{}")), code)
            except ValueError:
                pass
        self.send_response(code)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if any(t in ctype for t in ("svg", "html")):
            self.send_header("Content-Security-Policy", "sandbox")  # as for this machine's files
        self.end_headers()
        self.wfile.write(data)

    def _remote_raw(self, name: str, info: dict, url: str) -> None:
        """Another machine's file as it is (a PDF, an image): the bytes passed on as they come (a big PDF's first page
        shows before the rest is here), and a Range asked for passed on to that server (206 back when it serves one)."""
        import urllib.error
        import urllib.request
        h = {"Authorization": f"Bearer {info['token']}"}
        if self.headers.get("Range"):
            h["Range"] = self.headers["Range"]
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60)
        except urllib.error.HTTPError as e:
            r = e
        except OSError as e:
            return self._json({"error": f"{name} is unreachable ({info['url']}): {e}"}, 502)
        with r:
            ctype = r.headers.get("Content-Type", "") or "application/octet-stream"
            self.send_response(r.status if hasattr(r, "status") else r.code)
            self.send_header("Content-Type", ctype)
            for k in ("Content-Length", "Content-Range", "Accept-Ranges"):
                if r.headers.get(k):
                    self.send_header(k, r.headers[k])
            self.send_header("Cache-Control", "no-store")
            if any(t in ctype for t in ("svg", "html")):
                self.send_header("Content-Security-Policy", "sandbox")  # as for this machine's files
            self.end_headers()
            try:
                while True:
                    chunk = r.read(1 << 18)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # (the page stopped reading: PDF.js asks for ranges, and drops the whole one)

    def _remote_shell(self, ref: str, action: str, b: dict) -> None:
        """⌘J for another machine's session (or folder): its shell over there, as shell NAME~ID here.
        ref is NAME~SESSION (open) or NAME~SHELL (an action). Over the server's HTTP only: it stays in ⌘J."""
        fed = self.desk.federation
        if action == "":
            name, key = federation.split(ref) or federation.machine_of(ref)
            body = federation.local_paths(name, {**b, "key": key})
            code, r = fed.call(name, "POST", "/api/shell", body)
        else:
            name, shid = federation.split(ref)
            if action == "terminal":  # a terminal app here cannot reach a shell over there
                return self._json({"error": f"that shell is on {name}: it runs in ⌘J"}, 400)
            code, r = fed.call(name, "POST", f"/api/shell/{shid}/{action}", b)
        if code == 200 and isinstance(r, dict):
            r = dict(r)
            if r.get("id"):
                r["id"] = federation.join(name, str(r["id"]))
            if isinstance(r.get("key"), str):
                r["key"] = federation.join(name, r["key"]) if not r["key"].startswith("/") else federation.ours(name, r["key"])
            r["cwd"] = federation.ours(name, r.get("cwd", ""))
        self._json(r, code)

    def _proxy(self, name: str, path: str, query: str, method: str = "GET") -> None:
        """/api/remote/<name>/<path>: the same request to that server, with its token; events stream through."""
        import urllib.error
        import urllib.parse
        import urllib.request
        info = remote.load(self.desk.state_dir).get(name)
        if not info:
            return self._json({"error": f"no remote called {name} (orbit remote add {name} URL)"}, 404)
        if not path.startswith("/api/") and path not in ("/",):
            return self._json({"error": "only the API is forwarded"}, 404)
        data = None
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(n) if n else b"{}"
        q = urllib.parse.parse_qs(query)
        q.pop("token", None)
        target = info["url"] + path + ("?" + urllib.parse.urlencode(q, doseq=True) if q else "")
        req = urllib.request.Request(target, data=data, method=method, headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {info['token']}"})
        stream = path == "/api/events" or path.endswith("/stream")
        try:
            up = urllib.request.urlopen(req, timeout=None if stream else 600 if path == "/api/upload/raw" else 30)  # (a video: minutes)
        except urllib.error.HTTPError as e:
            body = e.read()
            self.send_response(e.code)
            self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        except OSError as e:
            return self._json({"error": f"cannot reach {name} ({info['url']}): {e}"}, 502)
        with up:
            self.send_response(up.status)
            ctype = up.headers.get("Content-Type", "application/octet-stream")
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            if stream or "event-stream" in ctype:
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    for line in up:  # line by line: each event goes out as it comes
                        self.wfile.write(line)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                return
            body = up.read()
            if "json" in ctype:  # (that machine's answer, gzipped on to a client that takes it)
                body = self._gzipped(body)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
